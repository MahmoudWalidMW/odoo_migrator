"""Target source Python AST indexer for models, fields, and methods."""

import ast
from pathlib import Path
from typing import Any

from odoo_migrator.target_index.models import (
    InheritanceCertainty,
    SourceOrigin,
    TargetFieldInfo,
    TargetLocation,
    TargetMethodInfo,
    TargetModelInfo,
)


def _extract_literal_str(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _extract_literal_bool(node: ast.AST | None) -> bool | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, bool):
        return node.value
    return None


def _extract_inherit_list(node: ast.AST | None) -> list[str]:
    """Extract string or list/tuple of strings from _inherit assignment."""
    if node is None:
        return []
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, (ast.List, ast.Tuple)):
        result = []
        for elt in node.elts:
            s = _extract_literal_str(elt)
            if s:
                result.append(s)
            else:
                result.append("<unknown>")
        return result
    return ["<unknown>"]


def _extract_inherits_dict(node: ast.AST | None) -> dict[str, str]:
    """Extract dict literal from _inherits assignment."""
    if not isinstance(node, ast.Dict):
        return {}
    res = {}
    for k_node, v_node in zip(node.keys, node.values):
        k = _extract_literal_str(k_node)
        v = _extract_literal_str(v_node)
        if k and v:
            res[k] = v
    return res


def _extract_decorator_str(node: ast.AST) -> str:
    """Format decorator node into string representation."""
    if isinstance(node, ast.Name):
        return f"@{node.id}"
    if isinstance(node, ast.Attribute):
        parts = []
        curr = node
        while isinstance(curr, ast.Attribute):
            parts.append(curr.attr)
            curr = curr.value
        if isinstance(curr, ast.Name):
            parts.append(curr.id)
        return "@" + ".".join(reversed(parts))
    if isinstance(node, ast.Call):
        func_str = _extract_decorator_str(node.func)
        args_strs = []
        for a in node.args:
            if isinstance(a, ast.Constant):
                args_strs.append(repr(a.value))
            elif isinstance(a, ast.Name):
                args_strs.append(a.id)
            else:
                args_strs.append("...")
        for kw in node.keywords:
            if kw.arg:
                args_strs.append(f"{kw.arg}=...")
        return f"{func_str}({', '.join(args_strs)})"
    return "@<unknown>"


def _extract_field_call_info(call_node: ast.Call) -> tuple[str, dict[str, Any]] | None:
    """Check if a Call node is an Odoo fields.* assignment and extract metadata."""
    func = call_node.func
    field_type = None

    if isinstance(func, ast.Attribute):
        # fields.Char, fields.Many2one, etc.
        if isinstance(func.value, ast.Name) and func.value.id == "fields":
            field_type = func.attr
    elif isinstance(func, ast.Name):
        # Char(...), Many2one(...) directly imported
        known_field_types = {
            "Boolean", "Integer", "Float", "Monetary", "Char", "Text", "Html",
            "Date", "Datetime", "Binary", "Selection", "Many2one", "One2many",
            "Many2many", "Many2oneReference", "Reference", "Json", "Properties",
            "Command",
        }
        if func.id in known_field_types:
            field_type = func.id

    if not field_type:
        return None

    kwargs: dict[str, Any] = {}
    comodel = None
    related = None
    string_val = None
    required = None
    readonly = None

    # Inspect positional args
    if call_node.args:
        first_arg = call_node.args[0]
        if field_type in ("Many2one", "One2many", "Many2many"):
            comodel = _extract_literal_str(first_arg)
        elif field_type in ("Char", "Text", "Html", "Integer", "Float", "Boolean", "Date", "Datetime", "Binary"):
            string_val = _extract_literal_str(first_arg)

    # Inspect keyword args
    for kw in call_node.keywords:
        if not kw.arg:
            continue
        val_str = _extract_literal_str(kw.value)
        val_bool = _extract_literal_bool(kw.value)

        if kw.arg == "comodel_name" and val_str:
            comodel = val_str
        elif kw.arg == "related" and val_str:
            related = val_str
        elif kw.arg == "string" and val_str:
            string_val = val_str
        elif kw.arg == "required" and val_bool is not None:
            required = val_bool
        elif kw.arg == "readonly" and val_bool is not None:
            readonly = val_bool

        # Store simple literal kwargs
        if val_str is not None:
            kwargs[kw.arg] = val_str
        elif val_bool is not None:
            kwargs[kw.arg] = val_bool
        elif isinstance(kw.value, ast.Constant):
            kwargs[kw.arg] = kw.value.value

    return field_type, {
        "comodel": comodel,
        "related": related,
        "string": string_val,
        "required": required,
        "readonly": readonly,
        "kwargs": kwargs,
    }


def index_python_file(
    file_path: Path,
    rel_path: str,
    module_name: str,
    origin: SourceOrigin,
    models: dict[str, list[TargetModelInfo]],
    fields: dict[str, dict[str, list[TargetFieldInfo]]],
    methods: dict[str, dict[str, list[TargetMethodInfo]]],
    diagnostics: list[dict[str, Any]],
) -> None:
    """Parse a single Python file with AST and record model, field, and method definitions."""
    try:
        content = file_path.read_text(encoding="utf-8")
        tree = ast.parse(content, filename=str(file_path))
    except (SyntaxError, UnicodeDecodeError) as e:
        diagnostics.append({
            "code": "TARGET_PYTHON_SYNTAX_ERROR",
            "module": module_name,
            "origin": str(origin.value),
            "file": rel_path,
            "message": f"Failed to parse Python AST in {rel_path}: {e}",
        })
        return

    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue

        class_name = node.name
        raw_name: str | None = None
        raw_inherit: list[str] = []
        raw_inherits: dict[str, str] = {}
        description = ""

        # Scan class body for _name, _inherit, _inherits, _description
        for stmt in node.body:
            targets = []
            value = None
            if isinstance(stmt, ast.Assign):
                targets = [target for target in stmt.targets if isinstance(target, ast.Name)]
                value = stmt.value
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                targets = [stmt.target]
                value = stmt.value
            for target in targets:
                if target.id == "_name":
                    raw_name = _extract_literal_str(value)
                elif target.id == "_inherit":
                    raw_inherit.extend(_extract_inherit_list(value))
                elif target.id == "_inherits":
                    raw_inherits = _extract_inherits_dict(value)
                elif target.id == "_description":
                    description = _extract_literal_str(value) or ""

        # Determine effective model names
        effective_models: list[str] = []
        if raw_name:
            effective_models.append(raw_name)
        elif raw_inherit:
            # When _inherit is a string or list without _name, it extends those models
            for inh in raw_inherit:
                if inh and inh != "<unknown>":
                    effective_models.append(inh)

        if not effective_models:
            # Not an identifiable Odoo model declaration
            continue

        loc = TargetLocation(
            origin=origin,
            module=module_name,
            file_path=rel_path,
            line=node.lineno,
        )

        for m_name in effective_models:
            model_info = TargetModelInfo(
                name=m_name,
                class_name=class_name,
                inherits_raw=raw_inherit,
                delegates=raw_inherits,
                location=loc,
                description=description,
            )
            models.setdefault(m_name, []).append(model_info)
            fields.setdefault(m_name, {})
            methods.setdefault(m_name, {})

        # Scan class body for fields and methods
        for stmt in node.body:
            # Field assignments
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                call_info = None
                if isinstance(stmt.value, ast.Call):
                    call_info = _extract_field_call_info(stmt.value)

                if call_info:
                    f_type, f_meta = call_info
                    targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                    for target in targets:
                        if isinstance(target, ast.Name):
                            field_name = target.id
                            f_loc = TargetLocation(
                                origin=origin,
                                module=module_name,
                                file_path=rel_path,
                                line=stmt.lineno,
                            )
                            for m_name in effective_models:
                                f_info = TargetFieldInfo(
                                    name=field_name,
                                    field_type=f_type,
                                    model_name=m_name,
                                    class_name=class_name,
                                    location=f_loc,
                                    comodel=f_meta["comodel"],
                                    related=f_meta["related"],
                                    string=f_meta["string"],
                                    required=f_meta["required"],
                                    readonly=f_meta["readonly"],
                                    kwargs=f_meta["kwargs"],
                                    certainty=InheritanceCertainty.DIRECTLY_DECLARED,
                                )
                                fields[m_name].setdefault(field_name, []).append(f_info)

            # Methods
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                method_name = stmt.name
                param_names = [a.arg for a in stmt.args.posonlyargs + stmt.args.args]
                if stmt.args.posonlyargs:
                    param_names.insert(len(stmt.args.posonlyargs), "/")
                if stmt.args.args and stmt.args.kwonlyargs:
                    param_names.append("*")
                param_names.extend(a.arg for a in stmt.args.kwonlyargs)
                if stmt.args.vararg:
                    param_names.append(f"*{stmt.args.vararg.arg}")
                if stmt.args.kwarg:
                    param_names.append(f"**{stmt.args.kwarg.arg}")

                decorators = [_extract_decorator_str(d) for d in stmt.decorator_list]
                m_loc = TargetLocation(
                    origin=origin,
                    module=module_name,
                    file_path=rel_path,
                    line=stmt.lineno,
                )

                for m_name in effective_models:
                    meth_info = TargetMethodInfo(
                        name=method_name,
                        model_name=m_name,
                        class_name=class_name,
                        location=m_loc,
                        parameters=param_names,
                        decorators=decorators,
                        is_async=isinstance(stmt, ast.AsyncFunctionDef),
                        certainty=InheritanceCertainty.DIRECTLY_DECLARED,
                    )
                    methods[m_name].setdefault(method_name, []).append(meth_info)
