import ast
from pathlib import Path
from typing import Any
from .models import Observation, ResolutionCertainty, SourceSpan, normalized


def _literal(node):
    try: return ast.literal_eval(node)
    except (ValueError, TypeError): return None


def _name(node):
    if isinstance(node, ast.Name): return node.id
    if isinstance(node, ast.Attribute): return f"{_name(node.value)}.{node.attr}"
    if isinstance(node, ast.Call): return _name(node.func)
    return None


RELATIONAL_FIELDS = {"Many2one", "One2many", "Many2many"}


def _domain(value):
    """Recognize only literal Odoo-domain grammar, never dictionaries."""
    if not isinstance(value, list) or not value:
        return False
    index = 0
    while index < len(value) and isinstance(value[index], str) and value[index] in {"|", "&", "!"}:
        index += 1
    return index < len(value) and all(isinstance(item, tuple) and len(item) == 3 and isinstance(item[0], str) for item in value[index:])


class PythonScanner(ast.NodeVisitor):
    def __init__(self, module: str, file: str, scope: str = "runtime"):
        self.module, self.file, self.scope, self.observations = module, file.replace("\\", "/"), scope, []
        self.class_context_stack: list[dict[str, Any]] = []

    @property
    def current_context(self) -> dict[str, Any]:
        return dict(self.class_context_stack[-1]) if self.class_context_stack else {}

    def _inspect_class_model(self, node: ast.ClassDef) -> tuple[str | None, ResolutionCertainty]:
        """
        Pre-inspect class body statements to statically determine owning Odoo model identity.
        Deterministic and independent of assignment order inside the class.
        """
        raw_name: str | None = None
        raw_inherit: Any = None
        has_dynamic_name = False
        has_dynamic_inherit = False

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
                    val = _literal(value)
                    if isinstance(val, str) and val.strip():
                        raw_name = val.strip()
                    else:
                        has_dynamic_name = True
                elif target.id == "_inherit":
                    val = _literal(value)
                    if isinstance(val, str) and val.strip():
                        raw_inherit = val.strip()
                    elif isinstance(val, list):
                        raw_inherit = val
                    else:
                        has_dynamic_inherit = True

        if raw_name:
            return raw_name, ResolutionCertainty.KNOWN
        if has_dynamic_name:
            return None, ResolutionCertainty.UNKNOWN
        if isinstance(raw_inherit, str):
            return raw_inherit, ResolutionCertainty.KNOWN
        if isinstance(raw_inherit, list):
            if len(raw_inherit) == 1 and isinstance(raw_inherit[0], str) and raw_inherit[0].strip():
                return raw_inherit[0].strip(), ResolutionCertainty.KNOWN
            return None, ResolutionCertainty.UNKNOWN
        if has_dynamic_inherit:
            return None, ResolutionCertainty.UNKNOWN
        return None, ResolutionCertainty.UNKNOWN

    def add(self, kind, node, data=None, context=None, certainty=ResolutionCertainty.KNOWN):
        self.observations.append(Observation(kind, self.module, self.file, self.scope, data or {}, SourceSpan(node.lineno, node.col_offset, getattr(node, "end_lineno", None), getattr(node, "end_col_offset", None)), context or {}, certainty, "python_ast"))

    @classmethod
    def scan_text(cls, text: str, module: str, file: str, scope="runtime"):
        scanner = cls(module, file, scope)
        try: scanner.visit(ast.parse(text, filename=file))
        except SyntaxError as error:
            scanner.observations.append(Observation("SOURCE_PARSE_ERROR", module, file.replace("\\", "/"), scope, {"message": error.msg}, SourceSpan(error.lineno or 1, error.offset or 0), {}, ResolutionCertainty.UNKNOWN, "python_ast"))
        for idx, line in enumerate(text.splitlines(), start=1):
            if "stock.valuation.layer" in line and (line.strip().startswith("#") or "Neutralized" in line or "[Odoo 19 Migration]" in line):
                scanner.observations.append(Observation(
                    "NEUTRALIZED_CODE",
                    module,
                    file.replace("\\", "/"),
                    scope,
                    {"marker": "stock.valuation.layer", "line_text": line.strip()},
                    SourceSpan(idx, 0),
                    {"model": "stock.valuation.layer"},
                    ResolutionCertainty.KNOWN,
                    "python_comment",
                ))
                break
        return normalized(scanner.observations)

    @classmethod
    def scan_file(cls, path: Path, module: str, scope="runtime", root: Path | None = None):
        file = path.relative_to(root).as_posix() if root else path.name
        return cls.scan_text(path.read_text(encoding="utf-8"), module, file, scope)

    def visit_Import(self, node):
        for alias in node.names: self.add("IMPORT", node, {"module": alias.name, "asname": alias.asname})
    def visit_ImportFrom(self, node):
        for alias in node.names: self.add("FROM_IMPORT", node, {"module": node.module, "name": alias.name, "asname": alias.asname, "level": node.level})
    def visit_ClassDef(self, node):
        model_name, model_certainty = self._inspect_class_model(node)
        class_ctx = {
            "class": node.name,
            "model_name": model_name,
            "model_certainty": model_certainty.value,
        }
        self.class_context_stack.append(class_ctx)
        self.add("CLASS", node, {"name": node.name, "bases": [_name(x) for x in node.bases], "decorators": [_name(x) for x in node.decorator_list]}, context=class_ctx)
        self.generic_visit(node)
        self.class_context_stack.pop()

    def visit_FunctionDef(self, node):
        args = [arg.arg for arg in node.args.posonlyargs + node.args.args + node.args.kwonlyargs]
        depends_fields: list[str] = []
        for deco in node.decorator_list:
            if isinstance(deco, ast.Call) and _name(deco.func) in ("api.depends", "depends"):
                for a in deco.args:
                    val = _literal(a)
                    if isinstance(val, str) and val.strip():
                        depends_fields.append(val.strip())
        self.add(
            "FUNCTION",
            node,
            {
                "name": node.name,
                "parameters": args,
                "vararg": node.args.vararg.arg if node.args.vararg else None,
                "kwarg": node.args.kwarg.arg if node.args.kwarg else None,
                "decorators": [_name(x) for x in node.decorator_list],
                "depends": depends_fields,
            },
            context=self.current_context,
        )
        self.generic_visit(node)
    visit_AsyncFunctionDef = visit_FunctionDef
    def visit_Assign(self, node):
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id in {"_name", "_inherit", "_inherits"}:
                value = _literal(node.value); self.add("MODEL_DECLARATION", node, {"attribute": target.id, "value": value}, context=self.current_context, certainty=ResolutionCertainty.KNOWN if value is not None else ResolutionCertainty.UNKNOWN)
            if isinstance(target, ast.Name) and target.id == "_sql_constraints" and self.class_context_stack:
                self.add("MODEL_SQL_CONSTRAINTS", node, {"attribute": "_sql_constraints"}, context=self.current_context)
            if isinstance(target, ast.Name) and isinstance(node.value, ast.Call) and (_name(node.value.func) or "").startswith("fields."):
                kwargs = {k.arg: _literal(k.value) for k in node.value.keywords if k.arg}
                positional = [_literal(x) for x in node.value.args]
                field_type = _name(node.value.func).split(".")[-1]
                comodel = None
                certainty = ResolutionCertainty.KNOWN
                if field_type in RELATIONAL_FIELDS:
                    comodel = kwargs.get("comodel_name")
                    if comodel is None and node.value.args:
                        comodel = positional[0]
                    if comodel is None or not isinstance(comodel, str):
                        certainty = ResolutionCertainty.UNKNOWN
                self.add("FIELD", node, {"name": target.id, "type": field_type, "arguments": positional, "keywords": kwargs, "comodel": comodel, "related": kwargs.get("related")}, context=self.current_context, certainty=certainty)
        self.generic_visit(node)

    def visit_AnnAssign(self, node):
        """Scan annotated assignments used by newer Odoo code and type-aware addons."""
        target = node.target
        if isinstance(target, ast.Name) and isinstance(node.value, ast.Call) and (_name(node.value.func) or "").startswith("fields."):
            kwargs = {k.arg: _literal(k.value) for k in node.value.keywords if k.arg}
            positional = [_literal(x) for x in node.value.args]
            field_type = _name(node.value.func).split(".")[-1]
            comodel = kwargs.get("comodel_name")
            certainty = ResolutionCertainty.KNOWN
            if field_type in RELATIONAL_FIELDS:
                comodel = comodel or (positional[0] if positional else None)
                if not isinstance(comodel, str):
                    certainty = ResolutionCertainty.UNKNOWN
            self.add(
                "FIELD",
                node,
                {
                    "name": target.id,
                    "type": field_type,
                    "arguments": positional,
                    "keywords": kwargs,
                    "comodel": comodel,
                    "related": kwargs.get("related"),
                },
                context=self.current_context,
                certainty=certainty,
            )
        self.generic_visit(node)
    def visit_Call(self, node):
        name = _name(node.func)
        method = node.func.attr if isinstance(node.func, ast.Attribute) else (name.split(".")[-1] if name else None)
        data = {
            "callee": name,
            "method": method,
            "arguments": [_literal(x) for x in node.args],
            "keywords": {x.arg: _literal(x.value) for x in node.keywords if x.arg},
        }
        self.add("CALL", node, data)
        self.generic_visit(node)
    def visit_Attribute(self, node):
        if isinstance(node.ctx, ast.Load):
            self.add(
                "ATTRIBUTE_ACCESS",
                node,
                {"attribute": node.attr, "base": _name(node.value)},
                context=self.current_context,
                certainty=ResolutionCertainty.UNKNOWN,
            )
        self.generic_visit(node)
    def visit_Subscript(self, node):
        key = _literal(node.slice)
        if isinstance(node.value, ast.Attribute) and node.value.attr == "env" and isinstance(key, str): self.add("ENV_MODEL_LOOKUP", node, {"model": key})
        elif isinstance(node.value, ast.Name) and node.value.id == "env" and isinstance(key, str): self.add("ENV_MODEL_LOOKUP", node, {"model": key})
        self.generic_visit(node)
    def visit_Dict(self, node):
        keys = [_literal(key) for key in node.keys]; self.add("DICTIONARY", node, {"keys": keys})
        for k_node, v_node in zip(node.keys, node.values):
            if k_node is not None and _literal(k_node) == "view_mode" and v_node is not None:
                v_lit = _literal(v_node)
                if isinstance(v_lit, str):
                    self.add("DICT_VIEW_MODE", v_node, {"value": v_lit}, context=self.current_context)
        self.generic_visit(node)
    def visit_List(self, node):
        value = _literal(node)
        if _domain(value): self.add("DOMAIN", node, {"value": value})
        self.generic_visit(node)
