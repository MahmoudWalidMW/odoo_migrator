"""Phase-1-backed, read-only scanner orchestration."""
from dataclasses import dataclass
from enum import StrEnum
import fnmatch
from pathlib import Path

from odoo_migrator.discovery.addons import DiscoveredModule, discover_addons
from odoo_migrator.discovery.file_scope import classify_file
from odoo_migrator.discovery.manifests import parse_manifest

from .javascript import JavaScriptScanner
from .manifest import ManifestScanner
from .models import normalized
from .python import PythonScanner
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


class ScannerOrchestrator:
    """Consumes discovery objects; Phase 4 consumes observations and index separately."""
    def scan_addons(self, addons_paths):
        discovered = discover_addons([Path(path) for path in addons_paths])
        observations, diagnostics = [], list(discovered.diagnostics)
        for module in sorted(discovered.modules.values(), key=lambda item: item.name):
            result, parse_diagnostics = self.scan_discovered_module(module)
            observations.extend(result)
            diagnostics.extend(parse_diagnostics)
        return normalized(observations), diagnostics

    def scan_discovered_module(self, module: DiscoveredModule):
        context = ScanContext.from_module(module, self.counters)
        self.counters["modules"] += 1
        result = ManifestScanner.scan(context.manifest_data(), context.module)
        for path in sorted(context.root.rglob("*")):
            if not path.is_file() or path == module.manifest_path:
                continue
            relative = path.relative_to(context.root).as_posix()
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
            text = path.read_text(encoding="utf-8", errors="replace")
            if path.suffix == ".py":
                result.extend(PythonScanner.scan_text(text, context.module, relative, scope))
            elif path.suffix == ".xml":
                result.extend(XmlScanner.scan_text(text, context.module, relative, scope))
            elif path.suffix in {".js", ".ts"}:
                result.extend(JavaScriptScanner.scan_text(text, context.module, relative, scope, classification.is_runtime_referenced_vendor or relative in runtime_assets))
        return normalized(result), list(context.manifest.diagnostics)
    def __init__(self):
        self.counters = {"manifest_parses": 0, "asset_maps": 0, "modules": 0}
