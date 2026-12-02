"""Target source manifest and asset indexer."""

from pathlib import Path
from typing import Any

from odoo_migrator.discovery.manifests import parse_manifest
from odoo_migrator.target_index.models import (
    SourceOrigin,
    TargetAssetInfo,
    TargetLocation,
    TargetModuleInfo,
)


def find_target_modules(root_path: Path | str) -> dict[str, Path]:
    """
    Locate all Odoo addon module directories under a target source root.
    Supports standard layouts:
    - root/<module>/__manifest__.py (e.g. Enterprise)
    - root/addons/<module>/__manifest__.py (e.g. Community standard addons)
    - root/odoo/addons/<module>/__manifest__.py (e.g. Community core addons)
    - root itself if it's a single module
    Returns a dict mapping module_name -> manifest Path.
    """
    root = Path(root_path).resolve()
    if not root.exists() or not root.is_dir():
        return {}

    # If root itself is a module
    if (root / "__manifest__.py").is_file():
        return {root.name: root / "__manifest__.py"}

    modules: dict[str, Path] = {}

    candidate_subdirs = [
        root,
        root / "addons",
        root / "odoo" / "addons",
    ]

    for candidate_dir in candidate_subdirs:
        if not candidate_dir.exists() or not candidate_dir.is_dir():
            continue
        try:
            for item in candidate_dir.iterdir():
                if item.is_dir() and not item.name.startswith((".", "__")):
                    manifest = item / "__manifest__.py"
                    if manifest.is_file() and item.name not in modules:
                        modules[item.name] = manifest
        except OSError:
            continue

    return dict(sorted(modules.items()))


def index_target_modules(
    community_root: Path | str | None,
    enterprise_root: Path | str | None = None,
    source_priority: list[SourceOrigin] | None = None,
) -> tuple[
    dict[str, TargetModuleInfo],
    dict[str, list[TargetModuleInfo]],
    list[TargetAssetInfo],
    dict[str, list[str]],
    list[dict[str, Any]],
]:
    """
    Index modules, dependencies, and declared assets from target sources.

    Preserves all duplicate providers in all_module_providers.
    Resolves canonical module entries using configured source_priority.

    Returns:
    (canonical_modules, all_module_providers, assets_list, dependencies_dict, diagnostics_list)
    """
    canonical_modules: dict[str, TargetModuleInfo] = {}
    all_module_providers: dict[str, list[TargetModuleInfo]] = {}
    assets: list[TargetAssetInfo] = []
    module_dependencies: dict[str, list[str]] = {}
    diagnostics: list[dict[str, Any]] = []

    # Configured source roots in order
    roots: list[tuple[Path, SourceOrigin]] = []
    if community_root:
        c_path = Path(community_root).resolve()
        if c_path.exists():
            roots.append((c_path, SourceOrigin.COMMUNITY))
        else:
            diagnostics.append({
                "code": "TARGET_COMMUNITY_ROOT_MISSING",
                "message": f"Community root does not exist: {community_root}",
            })

    if enterprise_root:
        e_path = Path(enterprise_root).resolve()
        if e_path.exists():
            roots.append((e_path, SourceOrigin.ENTERPRISE))
        else:
            diagnostics.append({
                "code": "TARGET_ENTERPRISE_ROOT_MISSING",
                "message": f"Enterprise root does not exist: {enterprise_root}",
            })

    # Default priority: configured root ordering
    priority_order = source_priority or [r[1] for r in roots]

    def origin_priority(origin: SourceOrigin) -> int:
        try:
            return priority_order.index(origin)
        except ValueError:
            return 999

    for root_dir, origin in roots:
        found = find_target_modules(root_dir)
        for mod_name, manifest_path in found.items():
            rel_manifest = str(manifest_path.relative_to(root_dir)).replace("\\", "/")
            parsed = parse_manifest(manifest_path)

            for diag in parsed.diagnostics:
                diagnostics.append({
                    "code": "TARGET_MANIFEST_DIAGNOSTIC",
                    "module": mod_name,
                    "origin": str(origin.value),
                    "message": diag.message,
                })

            raw = parsed.raw_dict
            auto_install = bool(raw.get("auto_install", False))

            mod_info = TargetModuleInfo(
                name=mod_name,
                origin=origin,
                manifest_path=rel_manifest,
                depends=parsed.depends,
                installable=parsed.installable,
                auto_install=auto_install,
            )

            # Preserve every provider
            all_module_providers.setdefault(mod_name, []).append(mod_info)

            # Canonical resolution using configured source priority
            if mod_name not in canonical_modules:
                canonical_modules[mod_name] = mod_info
                module_dependencies[mod_name] = parsed.depends
            else:
                existing_prio = origin_priority(canonical_modules[mod_name].origin)
                current_prio = origin_priority(origin)
                if current_prio < existing_prio:
                    canonical_modules[mod_name] = mod_info
                    module_dependencies[mod_name] = parsed.depends

            # Index assets from this provider
            loc = TargetLocation(
                origin=origin,
                module=mod_name,
                file_path=rel_manifest,
                line=0,
            )
            for bundle, bundle_files in parsed.assets.items():
                for f_pattern in bundle_files:
                    assets.append(
                        TargetAssetInfo(
                            bundle=bundle,
                            module=mod_name,
                            path_or_pattern=f_pattern,
                            location=loc,
                        )
                    )

    # Report diagnostics for any module provided by multiple locations
    for mod_name, providers in all_module_providers.items():
        if len(providers) > 1:
            locs = ", ".join(f"{p.origin.value}:{p.manifest_path}" for p in providers)
            canonical = canonical_modules[mod_name]
            diagnostics.append({
                "code": "DUPLICATE_TARGET_MODULE",
                "message": (
                    f"Module '{mod_name}' discovered in multiple target locations: {locs}. "
                    f"Canonical selection: {canonical.origin.value} (based on configured source priority)."
                ),
                "module": mod_name,
            })

    return canonical_modules, all_module_providers, assets, module_dependencies, diagnostics
