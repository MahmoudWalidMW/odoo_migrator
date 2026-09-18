"""Safe static manifest parser using AST analysis."""

import ast
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from odoo_migrator.discovery.addons import DiscoveryDiagnostic


@dataclass
class ParsedManifest:
    """Represents a safely parsed Odoo module manifest."""
    path: Path
    name: str = ""
    version: str = ""
    depends: list[str] = field(default_factory=list)
    data: list[str] = field(default_factory=list)
    demo: list[str] = field(default_factory=list)
    assets: dict[str, list[Any]] = field(default_factory=dict)
    raw_data: dict[str, Any] = field(default_factory=dict)
    installable: bool = True
    application: bool = False
    license: str = ""
    author: str = ""
    external_dependencies: dict[str, list[str]] = field(default_factory=dict)
    raw_dict: dict[str, Any] = field(default_factory=dict)
    diagnostics: list[DiscoveryDiagnostic] = field(default_factory=list)
    is_valid: bool = True

    def get_runtime_assets(self) -> set[str]:
        """Extract all asset file paths declared across asset bundles."""
        res: set[str] = set()
        for bundle, files in self.assets.items():
            if isinstance(files, list):
                for f in files:
                    if isinstance(f, str):
                        res.add(f)
        return res

    def get_demo_files(self) -> set[str]:
        """Return declared demo files as a set."""
        return set(self.demo)

    def get_data_files(self) -> set[str]:
        """Return declared data files as a set."""
        return set(self.data)


def safe_eval_node(node: ast.AST) -> Any:
    """
    Safely evaluate an AST node into Python primitives without code execution.
    Supports Constant, List, Tuple, Dict, Set, UnaryOp, and BinOp (e.g. string concatenation).
    Raises ValueError on any disallowed node (e.g. Call, Name, Import, Attribute).
    """
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.List):
        return [safe_eval_node(elt) for elt in node.elts]
    if isinstance(node, ast.Tuple):
        return tuple(safe_eval_node(elt) for elt in node.elts)
    if isinstance(node, ast.Set):
        return {safe_eval_node(elt) for elt in node.elts}
    if isinstance(node, ast.Dict):
        evaluated_dict = {}
        for k_node, v_node in zip(node.keys, node.values):
            if k_node is None:
                raise ValueError("Dict unpacking is not supported in static manifest eval.")
            key = safe_eval_node(k_node)
            evaluated_dict[key] = safe_eval_node(v_node)
        return evaluated_dict
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub, ast.Not)):
        val = safe_eval_node(node.operand)
        if isinstance(node.op, ast.UAdd):
            return +val
        if isinstance(node.op, ast.USub):
            return -val
        if isinstance(node.op, ast.Not):
            return not val
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = safe_eval_node(node.left)
        right = safe_eval_node(node.right)
        if isinstance(left, str) and isinstance(right, str):
            return left + right
        if isinstance(left, list) and isinstance(right, list):
            return left + right
        if isinstance(left, (int, float)) and isinstance(right, (int, float)):
            return left + right

    raise ValueError(f"Disallowed or non-static AST node: {type(node).__name__}")


def extract_manifest_dict(content: str, manifest_path: Path) -> dict[str, Any]:
    """Extract manifest dictionary safely using AST evaluation."""
    # First attempt: standard literal_eval
    try:
        val = ast.literal_eval(content.strip())
        if isinstance(val, dict):
            return val
    except (ValueError, SyntaxError):
        pass

    # Second attempt: AST parse
    tree = ast.parse(content, filename=str(manifest_path))

    dict_node: ast.Dict | None = None
    for stmt in tree.body:
        # Allow docstrings
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
            continue
        # Allow standalone dict expression
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Dict):
            if dict_node is not None:
                raise ValueError("Multiple manifest dictionaries declared in a single file.")
            dict_node = stmt.value
            continue
        # Allow assignment to dict (e.g. manifest = {...})
        if isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Dict):
            if dict_node is not None:
                raise ValueError("Multiple manifest dictionaries declared in a single file.")
            dict_node = stmt.value
            continue

        # Any other statement (import, call, if, loop, funcdef) is disallowed
        raise ValueError(
            f"Manifest contains non-declarative or executable statement '{type(stmt).__name__}'. "
            "Execution of arbitrary manifest code is prohibited."
        )

    if dict_node is None:
        raise ValueError("Could not find a dictionary literal in manifest AST.")

    result = safe_eval_node(dict_node)
    if not isinstance(result, dict):
        raise ValueError("Evaluated manifest node is not a dictionary.")
    return result


def parse_manifest(manifest_path: str | Path) -> ParsedManifest:
    """
    Parse an Odoo __manifest__.py file safely and statically.
    
    Never executes manifest code.
    Returns ParsedManifest with diagnostics if static evaluation fails.
    """
    path = Path(manifest_path)
    result = ParsedManifest(path=path)

    if not path.exists():
        result.is_valid = False
        result.diagnostics.append(
            DiscoveryDiagnostic(
                level="error",
                code="MANIFEST_NOT_FOUND",
                message=f"Manifest file not found: {path}",
                context={"path": str(path)},
            )
        )
        return result

    try:
        content = path.read_text(encoding="utf-8")
    except OSError as e:
        result.is_valid = False
        result.diagnostics.append(
            DiscoveryDiagnostic(
                level="error",
                code="MANIFEST_READ_ERROR",
                message=f"Could not read manifest {path}: {e}",
                context={"path": str(path), "error": str(e)},
            )
        )
        return result

    try:
        raw = extract_manifest_dict(content, path)
        result.raw_data = raw
    except Exception as e:
        result.is_valid = False
        result.diagnostics.append(
            DiscoveryDiagnostic(
                level="error",
                code="MANIFEST_STATIC_EVAL_FAILED",
                message=f"Manifest cannot be statically evaluated: {e}. Execution of arbitrary manifest code is prohibited.",
                context={"path": str(path), "error": str(e)},
            )
        )
        return result

    result.raw_dict = raw
    result.name = str(raw.get("name", ""))
    result.version = str(raw.get("version", ""))
    result.license = str(raw.get("license", ""))
    result.author = str(raw.get("author", ""))
    result.installable = bool(raw.get("installable", True))
    result.application = bool(raw.get("application", False))

    if "depends" in raw and isinstance(raw["depends"], (list, tuple)):
        result.depends = [str(x) for x in raw["depends"]]
    if "data" in raw and isinstance(raw["data"], (list, tuple)):
        result.data = [str(x) for x in raw["data"]]
    if "demo" in raw and isinstance(raw["demo"], (list, tuple)):
        result.demo = [str(x) for x in raw["demo"]]

    if "assets" in raw and isinstance(raw["assets"], dict):
        assets_clean: dict[str, list[Any]] = {}
        for bundle, files in raw["assets"].items():
            if isinstance(files, (list, tuple)):
                assets_clean[str(bundle)] = list(files)
        result.assets = assets_clean

    if "external_dependencies" in raw and isinstance(raw["external_dependencies"], dict):
        ext_clean: dict[str, list[str]] = {}
        for k, v in raw["external_dependencies"].items():
            if isinstance(v, (list, tuple)):
                ext_clean[str(k)] = [str(item) for item in v]
        result.external_dependencies = ext_clean

    return result
