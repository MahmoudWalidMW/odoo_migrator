"""Phase-1-backed, read-only scanner orchestration."""
from dataclasses import dataclass
from enum import StrEnum
import fnmatch
from pathlib import Path

from odoo_migrator.discovery.addons import DiscoveredModule, discover_addons
from odoo_migrator.discovery.file_scope import classify_file
from odoo_migrator.discovery.manifests import parse_manifest

from typing import Any

from .csv import CsvScanner
from .javascript import JavaScriptScanner
from .manifest import ManifestScanner
from .description import DescriptionScanner
from .models import Observation, ResolutionCertainty, SourceSpan, normalized
from .python import PythonScanner
from .scss import ScssScanner
from .xml import XmlScanner

class AssetKind(StrEnum):
    EXACT_FILE = "exact_file"
    GLOB_PATTERN = "glob_pattern"
    DIRECTIVE = "directive"
    UNRESOLVED = "unresolved"

@dataclass(frozen=True)
class AssetDeclaration:
    kind: AssetKind
    value: object


@dataclass(frozen=True)
class ScanContext:
    module: str
    root: Path
    manifest: object
    demo_files: frozenset[str]
    asset_files: frozenset[str]
    asset_declarations: tuple[AssetDeclaration, ...]

    @classmethod
    def from_module(cls, module: DiscoveredModule, counters=None):
        manifest = parse_manifest(module.manifest_path)
        declarations, exact = [], set()
        def local_path(value):
            if not isinstance(value, str):
                return None
            prefix = f"{module.name}/"
            if value.startswith(prefix):
                return value[len(prefix):]
            if "/" not in value or value.startswith(("static/", "views/", "models/", "demo/", "data/")):
                return value
            return None
        for values in manifest.assets.values():
            for value in values:
                if isinstance(value, str) and any(x in value for x in ("*", "?", "[")):
                    declarations.append(AssetDeclaration(AssetKind.GLOB_PATTERN, value))
                elif isinstance(value, str):
                    declarations.append(AssetDeclaration(AssetKind.EXACT_FILE, value))
                    if (path := local_path(value)) is not None: exact.add(path)
                elif isinstance(value, (tuple, list)) and value and value[0] in {"prepend", "include", "remove", "before", "after", "replace"}:
                    declarations.append(AssetDeclaration(AssetKind.DIRECTIVE, tuple(value)))
                    # Odoo 19: prepend adds arg 1; before/after/replace add arg 2.
                    if value[0] == "prepend" and len(value) == 2 and (path := local_path(value[1])) is not None: exact.add(path)
                    if value[0] in {"before", "after", "replace"} and len(value) == 3 and (path := local_path(value[2])) is not None: exact.add(path)
                else:
                    declarations.append(AssetDeclaration(AssetKind.UNRESOLVED, value))
        assets = frozenset(exact)
        if counters is not None:
            counters["manifest_parses"] = counters.get("manifest_parses", 0) + 1
            counters["asset_maps"] = counters.get("asset_maps", 0) + 1
        return cls(module.name, module.path, manifest, frozenset(manifest.demo), assets, tuple(declarations))

    def manifest_data(self):
        return dict(getattr(self.manifest, "raw_data", {}))


def _extract_sql_file_observation(text: str, module: str, file_id: str, scope: str) -> Observation:
    import re as _re

    uncommented = _re.sub(r"/\*[\s\S]*?\*/|--[^\n]*", " ", text)
    raw_tables = _re.findall(
        r"\b(?:from|join|update|into)\s+(?:[a-zA-Z_]\w*\.)?\"?([a-zA-Z_]\w*)\"?",
        uncommented,
        _re.IGNORECASE,
    )
    tables = sorted({t.lower() for t in raw_tables})
    return Observation(
        "SQL_EXECUTE",
        module,
        file_id,
        scope,
        {"query": uncommented, "dynamic": False, "expression": None, "tables": tables},
        SourceSpan(1),
        {},
        ResolutionCertainty.KNOWN,
        "sql_file",
    )


def _should_scan_scope(scope: str, scan_config: Any) -> bool:
    """Return True if files in `scope` should be scanned under `scan_config`."""
    if scan_config is None:
        return True
    if scope == "test":
        return bool(getattr(scan_config, "include_tests", True))
    if scope == "demo":
        return bool(getattr(scan_config, "include_demo", True))
    if scope == "vendor":
        return bool(getattr(scan_config, "include_vendor", False))
    if scope == "description":
        return bool(getattr(scan_config, "include_description_assets", False))
    return True


class ScannerOrchestrator:
    """Consumes discovery objects; Phase 4 consumes observations and index separately."""
    def scan_addons(self, addons_paths, scan_config: Any = None, skipped_scopes: set[str] | None = None):
        discovered = discover_addons([Path(path) for path in addons_paths])
        observations, diagnostics = [], list(discovered.diagnostics)
        for module in sorted(discovered.modules.values(), key=lambda item: item.name):
            result, parse_diagnostics = self.scan_discovered_module(
                module, scan_config=scan_config, skipped_scopes=skipped_scopes,
            )
            observations.extend(result)
            diagnostics.extend(parse_diagnostics)
        return normalized(observations), diagnostics

    def scan_discovered_module(
        self,
        module: DiscoveredModule,
        absolute_paths: bool = False,
        scan_config: Any = None,
        skipped_scopes: set[str] | None = None,
        only_files: set[Path] | None = None,
    ):
        context = ScanContext.from_module(module, self.counters)
        self.counters["modules"] += 1
        if getattr(context.manifest, "installable", True) is False and not bool(getattr(scan_config, "include_uninstallable", False)):
            return [], list(context.manifest.diagnostics)
        resolved_only = {p.resolve() for p in only_files} if only_files is not None else None
        manifest_file_id = str(module.manifest_path.resolve()) if absolute_paths else module.manifest_path.name
        if resolved_only is None or module.manifest_path.resolve() in resolved_only:
            result = ManifestScanner.scan(context.manifest_data(), context.module, file=manifest_file_id)
        else:
            result = []
        for path in sorted(context.root.rglob("*")):
            if not path.is_file() or path == module.manifest_path:
                continue
            if resolved_only is not None and path.resolve() not in resolved_only:
                continue
            relative = path.relative_to(context.root).as_posix()
            file_id = str(path.resolve()) if absolute_paths else relative
            runtime_assets = set(context.asset_files)
            for item in context.asset_declarations:
                if item.kind != AssetKind.GLOB_PATTERN:
                    continue
                pattern = str(item.value)
                prefix = f"{context.module}/"
                if pattern.startswith(prefix): pattern = pattern[len(prefix):]
                elif "/" in pattern and not pattern.startswith(("static/", "views/", "models/", "demo/", "data/")):
                    continue
                if fnmatch.fnmatch(relative, pattern): runtime_assets.add(relative)
            classification = classify_file(relative, set(context.demo_files), runtime_assets)
            scope = classification.scope.value
            if not _should_scan_scope(scope, scan_config):
                if skipped_scopes is not None:
                    skipped_scopes.add(scope)
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if path.suffix == ".py":
                result.extend(PythonScanner.scan_text(text, context.module, file_id, scope))
            elif path.suffix == ".xml":
                result.extend(XmlScanner.scan_text(text, context.module, file_id, scope))
            elif path.suffix == ".csv":
                result.extend(CsvScanner.scan_text(text, context.module, file_id, scope))
            elif path.suffix in {".js", ".ts"}:
                result.extend(JavaScriptScanner.scan_text(text, context.module, file_id, scope, classification.is_runtime_referenced_vendor or relative in runtime_assets))
            elif path.suffix in {".scss", ".css"}:
                result.extend(ScssScanner.scan_text(text, context.module, file_id, scope, classification.is_runtime_referenced_vendor or relative in runtime_assets))
            elif path.suffix == ".sql":
                result.append(_extract_sql_file_observation(text, context.module, file_id, scope))
            elif relative == "static/description/index.html":
                result.extend(DescriptionScanner.scan_text(text, context.module, file_id, scope))
        return normalized(result), list(context.manifest.diagnostics)

    def scan_path(
        self,
        target_path: Path | str,
        absolute_paths: bool = True,
        scan_config: Any = None,
        skipped_scopes: set[str] | None = None,
    ) -> tuple[list[Observation], list[Any]]:
        path = Path(target_path).resolve()
        if not path.exists():
            return [], []

        if path.is_file():
            manifest_path = None
            for parent in [path.parent, *path.parents]:
                for mname in ("__manifest__.py", "__openerp__.py"):
                    candidate = parent / mname
                    if candidate.exists():
                        manifest_path = candidate
                        break
                if manifest_path is not None:
                    break

            if manifest_path is not None:
                mod = DiscoveredModule(
                    name=manifest_path.parent.name,
                    path=manifest_path.parent,
                    manifest_path=manifest_path,
                    addons_path=manifest_path.parent.parent,
                )
                context = ScanContext.from_module(mod, self.counters)
                runtime_assets = set(context.asset_files)
                for item in context.asset_declarations:
                    if item.kind == AssetKind.GLOB_PATTERN:
                        pattern = str(item.value)
                        prefix = f"{context.module}/"
                        if pattern.startswith(prefix):
                            pattern = pattern[len(prefix):]
                        elif "/" in pattern and not pattern.startswith(("static/", "views/", "models/", "demo/", "data/")):
                            continue
                        rel_file = path.relative_to(context.root).as_posix()
                        if fnmatch.fnmatch(rel_file, pattern):
                            runtime_assets.add(rel_file)
                rel_posix = path.relative_to(context.root).as_posix()
                classification = classify_file(rel_posix, set(context.demo_files), runtime_assets)
                scope = classification.scope.value
                module_name = context.module
                diag = list(context.manifest.diagnostics)
            else:
                rel_posix = path.name
                classification = classify_file(path.name, set(), set())
                scope = classification.scope.value
                module_name = path.parent.name
                diag = []

            if not _should_scan_scope(scope, scan_config):
                if skipped_scopes is not None:
                    skipped_scopes.add(scope)
                return [], diag

            file_id = str(path) if absolute_paths else path.name
            text = path.read_text(encoding="utf-8", errors="replace")
            ext = path.suffix.lower()
            obs = []
            if ext == ".py" and path.name in ("__manifest__.py", "__openerp__.py"):
                parsed = parse_manifest(path)
                obs = ManifestScanner.scan(parsed.raw_dict or parsed.raw_data, module_name, file_id, scope)
            elif ext == ".py":
                obs = PythonScanner.scan_text(text, module_name, file_id, scope)
            elif ext == ".xml":
                obs = XmlScanner.scan_text(text, module_name, file_id, scope)
            elif ext == ".csv":
                obs = CsvScanner.scan_text(text, module_name, file_id, scope)
            elif ext in {".js", ".ts"}:
                obs = JavaScriptScanner.scan_text(text, module_name, file_id, scope)
            elif ext in {".scss", ".css"}:
                obs = ScssScanner.scan_text(text, module_name, file_id, scope)
            elif ext == ".sql":
                obs = [_extract_sql_file_observation(text, module_name, file_id, scope)]
            elif rel_posix == "static/description/index.html":
                obs = DescriptionScanner.scan_text(text, module_name, file_id, scope)
            return normalized(obs), diag

        single_manifest = (
            path / "__manifest__.py"
            if (path / "__manifest__.py").exists()
            else (path / "__openerp__.py" if (path / "__openerp__.py").exists() else None)
        )
        if single_manifest is not None:
            mod = DiscoveredModule(
                name=path.name,
                path=path,
                manifest_path=single_manifest,
                addons_path=path.parent,
            )
            return self.scan_discovered_module(
                mod, absolute_paths=absolute_paths, scan_config=scan_config, skipped_scopes=skipped_scopes,
            )

        discovered = discover_addons([path])
        if discovered.modules:
            observations, diagnostics = [], list(discovered.diagnostics)
            for module in sorted(discovered.modules.values(), key=lambda m: m.name):
                result, parse_diagnostics = self.scan_discovered_module(
                    module, absolute_paths=absolute_paths, scan_config=scan_config, skipped_scopes=skipped_scopes,
                )
                observations.extend(result)
                diagnostics.extend(parse_diagnostics)
            return normalized(observations), diagnostics

        obs, diag = [], []
        for file in sorted(path.rglob("*")):
            if not file.is_file():
                continue
            f_obs, f_diag = self.scan_path(
                file, absolute_paths=absolute_paths, scan_config=scan_config, skipped_scopes=skipped_scopes,
            )
            obs.extend(f_obs)
            diag.extend(f_diag)
        return normalized(obs), diag
    def __init__(self):
        self.counters = {"manifest_parses": 0, "asset_maps": 0, "modules": 0}
