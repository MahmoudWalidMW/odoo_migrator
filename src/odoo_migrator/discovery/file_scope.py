"""File scope classifier for Odoo addon files."""

from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from odoo_migrator.domain.enums import Scope


@dataclass
class FileClassification:
    """Detailed result of classifying a file's scope."""
    file_path: str
    scope: Scope
    is_runtime_referenced_vendor: bool = False
    detail: str = ""


def normalize_parts(path: str | Path) -> tuple[str, ...]:
    """Convert path to lowercase PurePosixPath parts."""
    posix_str = str(path).replace("\\", "/")
    p = PurePosixPath(posix_str)
    return tuple(part.lower() for part in p.parts if part not in ("", "."))


def _has_subpath(parts: tuple[str, ...], sub: tuple[str, ...]) -> bool:
    """Return True if `sub` appears contiguously inside `parts`."""
    n = len(sub)
    if n == 0 or len(parts) < n:
        return False
    return any(parts[i : i + n] == sub for i in range(len(parts) - n + 1))


def classify_file(
    file_path: str | Path,
    manifest_demo_files: set[str] | None = None,
    runtime_asset_files: set[str] | None = None,
) -> FileClassification:
    """
    Classify a file into one of the Odoo file scopes.
    
    Scopes:
    - GENERATED: __pycache__, *.pyc, coverage, etc.
    - TEST: tests/ directory, test_*.py, *_test.py
    - DEMO: listed in manifest demo list or demo/ directory
    - DESCRIPTION: static/description/
    - VENDOR: static/lib/, vendor/, node_modules/, dist/, build/, *.min.js, *.min.css
    - RUNTIME: models/, controllers/, wizard/, report/, views/, security/, data/, static/src/
    - UNKNOWN: anything else
    """
    parts = normalize_parts(file_path)
    file_name = parts[-1] if parts else ""
    norm_path_str = "/".join(parts)

    demo_set = {
        "/".join(normalize_parts(f)) for f in (manifest_demo_files or set())
    }
    runtime_assets_set = {
        "/".join(normalize_parts(f)) for f in (runtime_asset_files or set())
    }

    # 1. Generated files
    if any(p in ("__pycache__", "coverage", ".pytest_cache", ".tox") for p in parts):
        return FileClassification(str(file_path), Scope.GENERATED, detail="In generated directory")
    if file_name.endswith((".pyc", ".pyo", ".pyd")):
        return FileClassification(str(file_path), Scope.GENERATED, detail="Compiled python artifact")

    # 2. Test files
    if "tests" in parts or "test" in parts:
        return FileClassification(str(file_path), Scope.TEST, detail="Inside test directory")
    if file_name.startswith("test_") or file_name.endswith("_test.py"):
        return FileClassification(str(file_path), Scope.TEST, detail="Test filename pattern")

    # 3. Demo files
    # Check if explicitly declared in manifest demo list or part of demo directory
    if any(norm_path_str.endswith(d) for d in demo_set) or "demo" in parts:
        return FileClassification(str(file_path), Scope.DEMO, detail="Manifest demo file or demo directory")

    # 4. Description assets
    # static/description/
    if _has_subpath(parts, ("static", "description")):
        return FileClassification(str(file_path), Scope.DESCRIPTION, detail="Module description asset")

    # 5. Vendor files
    is_vendor_dir = any(
        p in (
            "vendor",
            "node_modules",
            "dist",
            "build",
            "jquery-validation",
            "jquery",
            "bootstrap",
            "select2",
            "fontawesome",
        )
        or p.startswith(("jquery-", "bootstrap-", "select2-"))
        for p in parts
    ) or _has_subpath(parts, ("static", "lib"))

    is_minified = file_name.endswith((".min.js", ".min.css"))

    is_runtime_asset = any(norm_path_str.endswith(a) for a in runtime_assets_set)

    if is_vendor_dir:
        return FileClassification(
            str(file_path),
            Scope.VENDOR,
            is_runtime_referenced_vendor=is_runtime_asset,
            detail="Vendor library directory",
        )

    if is_minified:
        return FileClassification(
            str(file_path),
            Scope.VENDOR,
            is_runtime_referenced_vendor=is_runtime_asset,
            detail="Minified third-party asset",
        )

    # 6. Runtime files
    runtime_dirs = {
        "models",
        "controllers",
        "wizard",
        "wizards",
        "report",
        "reports",
        "views",
        "security",
        "data",
        "lib",
        "services",
        "service",
        "tools",
        "utils",
        "helpers",
        "mixins",
        "populate",
    }
    if any(p in runtime_dirs for p in parts):
        return FileClassification(str(file_path), Scope.RUNTIME, detail="Standard runtime directory")

    if _has_subpath(parts, ("static", "src")):
        return FileClassification(str(file_path), Scope.RUNTIME, detail="Static custom source asset")

    if file_name in ("__init__.py", "__manifest__.py", "__openerp__.py", "hooks.py"):
        return FileClassification(str(file_path), Scope.RUNTIME, detail="Module root definition file")

    return FileClassification(str(file_path), Scope.UNKNOWN, detail="Unclassified scope")
