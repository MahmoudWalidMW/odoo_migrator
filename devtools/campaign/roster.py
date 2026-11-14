"""Custom module discovery and topological dependency wave builder."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from odoo_migrator.discovery.addons import discover_addons
from odoo_migrator.discovery.manifests import parse_manifest
from odoo_migrator.migration_knowledge.remaps_v19 import KNOWN_MODULE_REMAPS


CORE_IMPLICIT_MODULES = frozenset({"base", "web"})


@dataclass
class RosterModule:
    """Metadata and dependency classification for a discovered custom module."""

    name: str
    path: str
    manifest_path: str
    version: str
    installable: bool
    depends: list[str] = field(default_factory=list)
    custom_deps: list[str] = field(default_factory=list)
    upstream_deps: list[str] = field(default_factory=list)
    missing_deps: list[str] = field(default_factory=list)
    external_python_deps: list[str] = field(default_factory=list)
    has_tests: bool = False
    test_files: list[str] = field(default_factory=list)
    manifest_valid: bool = True
    manifest_errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "path": self.path,
            "manifest_path": self.manifest_path,
            "version": self.version,
            "installable": self.installable,
            "depends": list(self.depends),
            "custom_deps": list(self.custom_deps),
            "upstream_deps": list(self.upstream_deps),
            "missing_deps": list(self.missing_deps),
            "external_python_deps": list(self.external_python_deps),
            "has_tests": self.has_tests,
            "test_files": list(self.test_files),
            "manifest_valid": self.manifest_valid,
            "manifest_errors": list(self.manifest_errors),
        }


@dataclass
class ModuleRoster:
    """Complete custom module roster and topological dependency waves."""

    modules: dict[str, RosterModule] = field(default_factory=dict)
    installable_waves: list[list[str]] = field(default_factory=list)
    skipped_not_installable: list[str] = field(default_factory=list)
    blocked_missing_deps: dict[str, list[str]] = field(default_factory=dict)
    dependency_cycles: list[list[str]] = field(default_factory=list)
    duplicate_conflicts: list[str] = field(default_factory=list)

    @property
    def installable_modules(self) -> list[str]:
        return sorted(m.name for m in self.modules.values() if m.installable and m.manifest_valid)

    def to_dict(self) -> dict[str, Any]:
        return {
            "modules": {k: v.to_dict() for k, v in sorted(self.modules.items())},
            "installable_waves": [list(w) for w in self.installable_waves],
            "skipped_not_installable": list(self.skipped_not_installable),
            "blocked_missing_deps": {k: list(v) for k, v in sorted(self.blocked_missing_deps.items())},
            "dependency_cycles": [list(c) for c in self.dependency_cycles],
            "duplicate_conflicts": list(self.duplicate_conflicts),
        }


def _discover_upstream_module_names(
    community_path: str | Path | None,
    enterprise_path: str | Path | None,
) -> set[str]:
    upstream: set[str] = set(CORE_IMPLICIT_MODULES)
    roots: list[Path] = []
    if community_path:
        c_root = Path(community_path).resolve()
        if (c_root / "addons").is_dir():
            roots.append(c_root / "addons")
        if (c_root / "odoo" / "addons").is_dir():
            roots.append(c_root / "odoo" / "addons")
        roots.append(c_root)
    if enterprise_path:
        e_root = Path(enterprise_path).resolve()
        if e_root.is_dir():
            roots.append(e_root)

    for root in roots:
        if not root.is_dir():
            continue
        try:
            for child in root.iterdir():
                if child.is_dir() and (child / "__manifest__.py").is_file():
                    upstream.add(child.name)
        except OSError:
            continue
    return upstream


def _discover_module_test_files(module_dir: Path) -> list[str]:
    """Return sorted relative POSIX paths of `tests/test_*.py` files inside `module_dir`."""
    found: set[str] = set()
    for pattern in ("tests/test_*.py", "migrations/**/tests/test_*.py", "upgrades/**/tests/test_*.py"):
        for path in module_dir.glob(pattern):
            if path.is_file():
                found.add(path.relative_to(module_dir).as_posix())
    return sorted(found)


def build_module_roster(
    addons_path: str | Path,
    community_path: str | Path | None = None,
    enterprise_path: str | Path | None = None,
    target_version: int = 19,
) -> ModuleRoster:
    """Discover custom modules and build topological installation waves."""
    discovery = discover_addons([addons_path])
    roster = ModuleRoster(duplicate_conflicts=sorted(discovery.conflicts.keys()))
    upstream_modules = _discover_upstream_module_names(community_path, enterprise_path)
    has_upstream_roots = bool(community_path and Path(community_path).is_dir())

    custom_names = set(discovery.modules.keys())

    for name in sorted(custom_names):
        disc_mod = discovery.modules[name]
        parsed = parse_manifest(disc_mod.manifest_path)
        ext_py = parsed.external_dependencies.get("python", []) if parsed.external_dependencies else []

        custom_deps: list[str] = []
        upstream_deps: list[str] = []
        missing_deps: list[str] = []

        for dep in parsed.depends:
            if dep in custom_names:
                custom_deps.append(dep)
            elif dep in upstream_modules or not has_upstream_roots:
                upstream_deps.append(dep)
            elif target_version >= 19 and dep in KNOWN_MODULE_REMAPS:
                # Remapped module will be handled by MAN19-DEP-MISSING-001 during static fix phase for Odoo 19
                upstream_deps.append(dep)
            else:
                missing_deps.append(dep)

        test_files = _discover_module_test_files(Path(disc_mod.path))
        rmod = RosterModule(
            name=name,
            path=str(disc_mod.path),
            manifest_path=str(disc_mod.manifest_path),
            version=parsed.version,
            installable=parsed.installable and parsed.is_valid,
            depends=list(parsed.depends),
            custom_deps=sorted(set(custom_deps)),
            upstream_deps=sorted(set(upstream_deps)),
            missing_deps=sorted(set(missing_deps)),
            external_python_deps=sorted(set(ext_py)),
            has_tests=len(test_files) > 0,
            test_files=test_files,
            manifest_valid=parsed.is_valid,
            manifest_errors=[d.message for d in parsed.diagnostics],
        )
        roster.modules[name] = rmod
        if not rmod.installable:
            roster.skipped_not_installable.append(name)
        elif rmod.missing_deps:
            roster.blocked_missing_deps[name] = list(rmod.missing_deps)

    # Propagate transitive missing dependencies or non-installable custom dependencies
    installable_set = {
        name
        for name, mod in roster.modules.items()
        if mod.installable and name not in roster.blocked_missing_deps
    }
    changed = True
    while changed:
        changed = False
        for name in sorted(list(installable_set)):
            mod = roster.modules[name]
            bad_custom = [d for d in mod.custom_deps if d not in installable_set]
            if bad_custom:
                roster.blocked_missing_deps[name] = sorted(set(mod.missing_deps + bad_custom))
                installable_set.remove(name)
                changed = True

    # Kahn's topological sort into waves
    in_degree: dict[str, int] = {}
    dependents: dict[str, set[str]] = {name: set() for name in installable_set}
    for name in installable_set:
        deps_in_graph = [d for d in roster.modules[name].custom_deps if d in installable_set and d != name]
        in_degree[name] = len(deps_in_graph)
        for dep in deps_in_graph:
            dependents[dep].add(name)

    remaining = set(installable_set)
    while remaining:
        ready = sorted(n for n in remaining if in_degree[n] == 0)
        if not ready:
            roster.dependency_cycles.append(sorted(remaining))
            break
        roster.installable_waves.append(ready)
        for n in ready:
            remaining.remove(n)
            for child in dependents[n]:
                if child in remaining:
                    in_degree[child] -= 1

    return roster
