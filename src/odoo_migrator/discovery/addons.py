"""Addon module discovery across configured addons paths."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class DiscoveredModule:
    """Represents a discovered Odoo addon module directory."""
    name: str
    path: Path
    manifest_path: Path
    addons_path: Path

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "path": str(self.path),
            "manifest_path": str(self.manifest_path),
            "addons_path": str(self.addons_path),
        }


@dataclass
class DiscoveryDiagnostic:
    """Tool diagnostic reported during discovery."""
    level: str  # "error", "warning", "info"
    code: str
    message: str
    context: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "code": self.code,
            "message": self.message,
            "context": self.context,
        }


@dataclass
class DiscoveryResult:
    """Result of discovering addons across all configured paths."""
    modules: dict[str, DiscoveredModule] = field(default_factory=dict)
    conflicts: dict[str, list[DiscoveredModule]] = field(default_factory=dict)
    diagnostics: list[DiscoveryDiagnostic] = field(default_factory=list)


def discover_addons(addons_paths: list[str | Path]) -> DiscoveryResult:
    """
    Discover Odoo addon modules from the provided list of addons paths.
    
    A directory is identified as an Odoo module if it contains '__manifest__.py'.
    Detects duplicate module names across paths and reports diagnostics.
    """
    result = DiscoveryResult()
    seen_candidates: dict[str, list[DiscoveredModule]] = {}

    for raw_path in addons_paths:
        addons_dir = Path(raw_path).resolve()
        if not addons_dir.exists():
            result.diagnostics.append(
                DiscoveryDiagnostic(
                    level="error",
                    code="ADDONS_PATH_NOT_FOUND",
                    message=f"Addons path does not exist: {raw_path}",
                    context={"path": str(raw_path)},
                )
            )
            continue
        if not addons_dir.is_dir():
            result.diagnostics.append(
                DiscoveryDiagnostic(
                    level="error",
                    code="ADDONS_PATH_NOT_A_DIRECTORY",
                    message=f"Addons path is not a directory: {raw_path}",
                    context={"path": str(raw_path)},
                )
            )
            continue

        # Case 1: The directory itself is an addon (contains __manifest__.py or legacy __openerp__.py)
        self_manifest = (
            addons_dir / "__manifest__.py"
            if (addons_dir / "__manifest__.py").is_file()
            else addons_dir / "__openerp__.py"
        )
        if self_manifest.is_file():
            mod_name = addons_dir.name
            mod = DiscoveredModule(
                name=mod_name,
                path=addons_dir,
                manifest_path=self_manifest,
                addons_path=addons_dir.parent,
            )
            seen_candidates.setdefault(mod_name, []).append(mod)
            continue

        # Case 2: Standard addons container directory: inspect immediate subdirectories
        try:
            subdirs = sorted([p for p in addons_dir.iterdir() if p.is_dir()])
        except OSError as e:
            result.diagnostics.append(
                DiscoveryDiagnostic(
                    level="error",
                    code="ADDONS_PATH_ACCESS_ERROR",
                    message=f"Cannot read addons path {raw_path}: {e}",
                    context={"path": str(raw_path), "error": str(e)},
                )
            )
            continue

        for subdir in subdirs:
            # Ignore hidden directories like .git
            if subdir.name.startswith("."):
                continue
            manifest = (
                subdir / "__manifest__.py"
                if (subdir / "__manifest__.py").is_file()
                else subdir / "__openerp__.py"
            )
            if manifest.is_file():
                mod_name = subdir.name
                mod = DiscoveredModule(
                    name=mod_name,
                    path=subdir,
                    manifest_path=manifest,
                    addons_path=addons_dir,
                )
                seen_candidates.setdefault(mod_name, []).append(mod)

    # Process candidates and detect duplicates
    for mod_name in sorted(seen_candidates.keys()):
        candidates = seen_candidates[mod_name]
        if len(candidates) == 1:
            result.modules[mod_name] = candidates[0]
        else:
            result.conflicts[mod_name] = candidates
            paths = [str(c.path) for c in candidates]
            result.diagnostics.append(
                DiscoveryDiagnostic(
                    level="error",
                    code="DUPLICATE_MODULE_NAME",
                    message=f"Duplicate module '{mod_name}' discovered in multiple locations: {', '.join(paths)}. Cannot silently choose one.",
                    context={"module": mod_name, "paths": paths},
                )
            )

    return result
