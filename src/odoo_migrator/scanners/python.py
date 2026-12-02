import ast
import re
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

WELL_KNOWN_RELATIONAL_COMODELS: dict[str, str] = {
    "account_id": "account.account",
    "partner_id": "res.partner",
    "company_id": "res.company",
    "currency_id": "res.currency",
    "journal_id": "account.journal",
    "product_id": "product.product",
    "product_tmpl_id": "product.template",
    "uom_id": "uom.uom",
    "product_uom_id": "uom.uom",
    "uom_po_id": "uom.uom",
    "order_id": "sale.order",
    "move_id": "account.move",
    "picking_id": "stock.picking",
}

WELL_KNOWN_MODEL_FIELD_COMODELS: dict[tuple[str | None, str], str] = {
    ("purchase.order", "order_line"): "purchase.order.line",
    ("sale.order", "order_line"): "sale.order.line",
    (None, "purchase_lines"): "purchase.order.line",
    (None, "move_line_ids"): "stock.move.line",
    (None, "move_line_ids_without_package"): "stock.move.line",
    (None, "move_ids"): "stock.move",
    (None, "move_ids_without_package"): "stock.move",
    (None, "move_lines"): "stock.move",
    ("account.move", "invoice_line_ids"): "account.move.line",
}


def _domain(value):
    """Recognize only literal Odoo-domain grammar, never dictionaries."""
    if not isinstance(value, list) or not value:
        return False
    index = 0
    while index < len(value) and isinstance(value[index], str) and value[index] in {"|", "&", "!"}:
        index += 1
    return index < len(value) and all(isinstance(item, tuple) and len(item) == 3 and isinstance(item[0], str) for item in value[index:])


def _domain_ast_has_product_type(domain_node: ast.AST, target_model: str | None) -> bool:
    """Return True if an AST List or string domain literal contains a proven product type=='product' leaf."""
    expr = domain_node
    if isinstance(domain_node, ast.Constant) and isinstance(domain_node.value, str):
        if "product" not in domain_node.value or "type" not in domain_node.value:
            return False
        try:
            expr = ast.parse(domain_node.value, mode="eval").body
        except SyntaxError:
            return False
    if not isinstance(expr, ast.List):
        return False
    for sub in ast.walk(expr):
        if isinstance(sub, ast.Tuple) and len(sub.elts) == 3:
            f_node, op_node, v_node = sub.elts
            if (
                isinstance(f_node, ast.Constant)
                and isinstance(f_node.value, str)
                and isinstance(op_node, ast.Constant)
                and op_node.value in {"=", "!="}
                and isinstance(v_node, ast.Constant)
                and v_node.value == "product"
            ):
                f_path = f_node.value
                if f_path == "type" and target_model in {"product.product", "product.template"}:
                    return True
                if f_path in {"product_id.type", "product_tmpl_id.type"}:
                    return True
    return False


def _is_super_create_call(expr: ast.AST | None, param_name: str) -> bool:
    if not isinstance(expr, ast.Call):
        return False
    if not isinstance(expr.func, ast.Attribute) or expr.func.attr != "create":
        return False
    if not isinstance(expr.func.value, ast.Call) or _name(expr.func.value.func) != "super":
        return False
    return (
        len(expr.args) == 1
        and isinstance(expr.args[0], ast.Name)
        and expr.args[0].id == param_name
        and not expr.keywords
    )


def _uses_param_as_dict(nodes: list[ast.AST], param_name: str) -> bool:
    for root in nodes:
        for child in ast.walk(root):
            if isinstance(child, ast.Subscript) and isinstance(child.value, ast.Name) and child.value.id == param_name:
                return True
            if (
                isinstance(child, ast.Call)
                and isinstance(child.func, ast.Attribute)
                and isinstance(child.func.value, ast.Name)
                and child.func.value.id == param_name
                and child.func.attr in {"get", "update", "pop", "setdefault", "keys", "values", "items", "copy"}
            ):
                return True
            if (
                isinstance(child, ast.Compare)
                and any(isinstance(op, (ast.In, ast.NotIn)) for op in child.ops)
                and any(isinstance(comp, ast.Name) and comp.id == param_name for comp in child.comparators)
            ):
                return True
    return False


def _count_name_refs(nodes: list[ast.AST], var_name: str) -> int:
    count = 0
    for root in nodes:
        for child in ast.walk(root):
            if isinstance(child, ast.Name) and child.id == var_name:
                count += 1
    return count


def _has_return_or_yield(nodes: list[ast.AST]) -> bool:
    for root in nodes:
        for child in ast.walk(root):
            if isinstance(child, (ast.Return, ast.Yield, ast.YieldFrom)):
                return True
    return False


def _classify_model_create_method(node: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[str, str] | None:
    if node.name != "create":
        return None
    decos = [_name(x) for x in node.decorator_list]
    if "api.model_create_multi" in decos or "model_create_multi" in decos:
        return None
    if len(node.args.args) != 2 or node.args.args[0].arg != "self" or node.args.posonlyargs or node.args.kwonlyargs:
        return None
    param_name = node.args.args[1].arg
    has_api_model = ("api.model" in decos or "model" in decos)
    has_super_create = any(_is_super_create_call(child, param_name) for child in ast.walk(node))
    if not has_api_model and not has_super_create:
        return None

    stmts = list(node.body)
    if (
        stmts
        and isinstance(stmts[0], ast.Expr)
        and isinstance(stmts[0].value, ast.Constant)
        and isinstance(stmts[0].value.value, str)
    ):
        stmts = stmts[1:]
    if not stmts:
        return None

    tail_pre_stmts: list[ast.stmt] | None = None
    if isinstance(stmts[-1], ast.Return) and _is_super_create_call(stmts[-1].value, param_name):
        tail_pre_stmts = stmts[:-1]
    elif (
        len(stmts) >= 2
        and isinstance(stmts[-2], ast.Assign)
        and len(stmts[-2].targets) == 1
        and isinstance(stmts[-2].targets[0], ast.Name)
        and _is_super_create_call(stmts[-2].value, param_name)
        and isinstance(stmts[-1], ast.Return)
        and isinstance(stmts[-1].value, ast.Name)
        and stmts[-1].value.id == stmts[-2].targets[0].id
    ):
        tail_pre_stmts = stmts[:-2]

    if tail_pre_stmts is not None and not _has_return_or_yield(tail_pre_stmts):
        if _count_name_refs(tail_pre_stmts, param_name) == 0:
            return ("decorator_only", param_name)
        if _uses_param_as_dict(tail_pre_stmts, param_name):
            return ("pre_super_dict", param_name)

    if (
        isinstance(stmts[-1], ast.If)
        and stmts[-1].body
        and isinstance(stmts[-1].body[-1], ast.Raise)
        and stmts[-1].orelse
        and not _has_return_or_yield(stmts[:-1])
        and not _has_return_or_yield(stmts[-1].body)
    ):
        orelse = stmts[-1].orelse
        orelse_pre: list[ast.stmt] | None = None
        if isinstance(orelse[-1], ast.Return) and _is_super_create_call(orelse[-1].value, param_name):
            orelse_pre = orelse[:-1]
        elif (
            len(orelse) >= 2
            and isinstance(orelse[-2], ast.Assign)
            and len(orelse[-2].targets) == 1
            and isinstance(orelse[-2].targets[0], ast.Name)
            and _is_super_create_call(orelse[-2].value, param_name)
            and isinstance(orelse[-1], ast.Return)
            and isinstance(orelse[-1].value, ast.Name)
            and orelse[-1].value.id == orelse[-2].targets[0].id
        ):
            orelse_pre = orelse[:-2]
        if orelse_pre is not None and not _has_return_or_yield(orelse_pre):
            return ("pre_super_dict_if_else", param_name)

    if (
        len(stmts) >= 2
        and isinstance(stmts[0], ast.Assign)
        and len(stmts[0].targets) == 1
        and isinstance(stmts[0].targets[0], ast.Name)
        and _is_super_create_call(stmts[0].value, param_name)
        and isinstance(stmts[-1], ast.Return)
        and isinstance(stmts[-1].value, ast.Name)
        and stmts[-1].value.id == stmts[0].targets[0].id
    ):
        res_var = stmts[0].targets[0].id
        post_stmts = stmts[1:-1]
        if _count_name_refs(post_stmts, param_name) == 0 and not _has_return_or_yield(post_stmts):
            if (
                len(post_stmts) == 1
                and isinstance(post_stmts[0], ast.For)
                and isinstance(post_stmts[0].iter, ast.Name)
                and post_stmts[0].iter.id == res_var
                and _count_name_refs(post_stmts[0].body, res_var) == 0
            ):
                return ("decorator_only", param_name)
            return ("post_super_record", param_name)

    return ("complex", param_name)


def _extract_sql_text(node: ast.AST) -> tuple[str | None, bool]:
    """Extract static SQL string fragments from literals, f-strings, %, +, or .format()."""
    lit = _literal(node)
    if isinstance(lit, str):
        return lit, False
    if isinstance(node, ast.JoinedStr):
        parts = [
            p.value for p in node.values
            if isinstance(p, ast.Constant) and isinstance(p.value, str)
        ]
        return (" ".join(parts), True) if parts else (None, True)
    if isinstance(node, ast.BinOp):
        if isinstance(node.op, ast.Mod):
            left_text, _ = _extract_sql_text(node.left)
            return (left_text, True) if left_text is not None else (None, True)
        if isinstance(node.op, ast.Add):
            left_text, left_dyn = _extract_sql_text(node.left)
            right_text, right_dyn = _extract_sql_text(node.right)
            if left_text is not None and right_text is not None:
                return f"{left_text} {right_text}", left_dyn or right_dyn
            if left_text is not None or right_text is not None:
                return (left_text or right_text), True
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "format"
    ):
        base_text, _ = _extract_sql_text(node.func.value)
        if base_text is not None:
            return base_text, True
    return None, False


class PythonScanner(ast.NodeVisitor):
    def __init__(self, module: str, file: str, scope: str = "runtime"):
        self.module, self.file, self.scope, self.observations = module, file.replace("\\", "/"), scope, []
        self.class_context_stack: list[dict[str, Any]] = []
        self.recordset_alias_stack: list[dict[str, str]] = []
        self.widget_var_stack: list[dict[str, str]] = []
        self.sql_var_stack: list[dict[str, tuple[str, bool]]] = []
        self._guarded_json_loads_ids: set[int] = set()

    @property
    def current_context(self) -> dict[str, Any]:
        return dict(self.class_context_stack[-1]) if self.class_context_stack else {}

    @property
    def current_recordset_aliases(self) -> dict[str, str]:
        return self.recordset_alias_stack[-1] if self.recordset_alias_stack else {}

    def _infer_recordset_model(self, node, aliases: dict[str, str] | None = None) -> str | None:
        """Infer only explicit env/model recordsets; never infer from variable names."""
        active_aliases = aliases if aliases is not None else self.current_recordset_aliases
        if isinstance(node, ast.Name):
            return active_aliases.get(node.id)
        if isinstance(node, ast.Subscript) and (
            (isinstance(node.value, ast.Attribute) and node.value.attr == "env")
            or (isinstance(node.value, ast.Name) and node.value.id == "env")
        ):
            key = _literal(node.slice)
            return key if isinstance(key, str) else None
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in {"browse", "search", "search_count", "sudo", "with_context", "with_company", "with_user", "filtered", "sorted", "mapped"}:
                return self._infer_recordset_model(node.func.value, active_aliases)
        if isinstance(node, ast.Attribute):
            if node.attr in {"user", "company"} and (
                (isinstance(node.value, ast.Attribute) and node.value.attr == "env")
                or (isinstance(node.value, ast.Name) and node.value.id == "env")
            ):
                return "res.users" if node.attr == "user" else "res.company"
            parent_model = self._infer_recordset_model(node.value, active_aliases)
            if (parent_model, node.attr) in WELL_KNOWN_MODEL_FIELD_COMODELS:
                return WELL_KNOWN_MODEL_FIELD_COMODELS[(parent_model, node.attr)]
            if (None, node.attr) in WELL_KNOWN_MODEL_FIELD_COMODELS:
                return WELL_KNOWN_MODEL_FIELD_COMODELS[(None, node.attr)]
            if node.attr in WELL_KNOWN_RELATIONAL_COMODELS:
                return WELL_KNOWN_RELATIONAL_COMODELS[node.attr]
            return parent_model
        return None

    def _collect_recordset_aliases(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, str]:
        aliases: dict[str, str] = {}
        model_name = self.current_context.get("model_name")
        if model_name:
            aliases["self"] = model_name
        for _ in range(2):
            for item in ast.walk(node):
                if isinstance(item, ast.Assign):
                    model = self._infer_recordset_model(item.value, aliases)
                    if model:
                        for target in item.targets:
                            if isinstance(target, ast.Name):
                                aliases[target.id] = model
                elif isinstance(item, (ast.For, ast.AsyncFor, ast.comprehension)):
                    model = self._infer_recordset_model(item.iter, aliases)
                    if model and isinstance(item.target, ast.Name):
                        aliases[item.target.id] = model
                elif (
                    isinstance(item, ast.Call)
                    and isinstance(item.func, ast.Attribute)
                    and item.func.attr in {"filtered", "mapped", "sorted"}
                    and item.args
                    and isinstance(item.args[0], ast.Lambda)
                    and len(item.args[0].args.args) == 1
                ):
                    model = self._infer_recordset_model(item.func.value, aliases)
                    if model:
                        aliases[item.args[0].args.args[0].arg] = model
        return aliases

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
        has_inherit = any(
            (isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id in {"_inherit", "_inherits"} for t in stmt.targets))
            or (isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.target.id in {"_inherit", "_inherits"})
            for stmt in node.body
        )
        class_ctx = {
            "class": node.name,
            "model_name": model_name,
            "model_certainty": model_certainty.value,
            "has_inherit": has_inherit,
        }
        self.class_context_stack.append(class_ctx)
        self.add("CLASS", node, {"name": node.name, "bases": [_name(x) for x in node.bases], "decorators": [_name(x) for x in node.decorator_list]}, context=class_ctx)
        self.generic_visit(node)
        self.class_context_stack.pop()

    def visit_FunctionDef(self, node):
        args = [arg.arg for arg in node.args.posonlyargs + node.args.args]
        if node.args.posonlyargs:
            args.insert(len(node.args.posonlyargs), "/")
        if node.args.args and node.args.kwonlyargs:
            args.append("*")
        args.extend(arg.arg for arg in node.args.kwonlyargs)
        if node.args.vararg:
            args.append(f"*{node.args.vararg.arg}")
        if node.args.kwarg:
            args.append(f"**{node.args.kwarg.arg}")
        depends_fields: list[str] = []
        decorator_paths: list[dict[str, str]] = []
        for deco in node.decorator_list:
            if isinstance(deco, ast.Call) and _name(deco.func) in ("api.depends", "depends", "api.onchange", "onchange", "api.constrains", "constrains"):
                decorator_name = _name(deco.func) or ""
                for a in deco.args:
                    val = _literal(a)
                    if isinstance(val, str) and val.strip():
                        if decorator_name in ("api.depends", "depends"):
                            depends_fields.append(val.strip())
                        else:
                            decorator_paths.append({"decorator": decorator_name, "path": val.strip()})
        self.recordset_alias_stack.append(self._collect_recordset_aliases(node))
        self.sql_var_stack.append({})
        widget_vars: dict[str, str] = {}
        for item in ast.walk(node):
            if (
                isinstance(item, ast.Assign)
                and isinstance(item.value, ast.Attribute)
                and item.value.attr in {"invoice_payments_widget", "invoice_outstanding_credits_debits_widget"}
            ):
                for target in item.targets:
                    if isinstance(target, ast.Name):
                        widget_vars[target.id] = item.value.attr
        self.widget_var_stack.append(widget_vars)
        for deco in node.decorator_list:
            if isinstance(deco, ast.Call):
                decorator_name = _name(deco.func) or ""
                if decorator_name in {"ormcache", "tools.ormcache", "ormcache_context", "tools.ormcache_context"} or decorator_name.endswith((".ormcache", ".ormcache_context")):
                    for a in deco.args:
                        val = _literal(a)
                        if isinstance(val, str) and "groups_id" in val:
                            try:
                                expr_tree = ast.parse(val, mode="eval")
                            except SyntaxError:
                                continue
                            for sub in ast.walk(expr_tree):
                                if isinstance(sub, ast.Attribute) and sub.attr == "groups_id":
                                    sub_model = self._infer_recordset_model(sub.value)
                                    if sub_model == "res.users":
                                        self.add(
                                            "ORMCACHE_EXPR",
                                            a,
                                            {
                                                "decorator": decorator_name,
                                                "expression": val,
                                                "attribute": "groups_id",
                                                "base": _name(sub.value),
                                                "resolved_model": "res.users",
                                            },
                                            context=self.current_context,
                                        )
                                        break
        fn_data: dict[str, Any] = {
            "name": node.name,
            "parameters": args,
            "vararg": node.args.vararg.arg if node.args.vararg else None,
            "kwarg": node.args.kwarg.arg if node.args.kwarg else None,
            "decorators": [_name(x) for x in node.decorator_list],
            "depends": depends_fields,
            "decorator_paths": decorator_paths,
        }
        if self.class_context_stack and self.current_context.get("model_name"):
            create_info = _classify_model_create_method(node)
            if create_info is not None:
                fn_data["create_pattern"] = create_info[0]
                fn_data["create_param"] = create_info[1]
        self.add(
            "FUNCTION",
            node,
            fn_data,
            context=self.current_context,
        )
        if self.class_context_stack and (
            node.name in {"create", "write", "unlink", "copy", "_action_done", "_action_confirm", "_action_assign", "_action_cancel"}
            or node.name.startswith("_compute_")
        ):
            has_ensure_one = any(
                isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute)
                and n.func.attr == "ensure_one"
                and isinstance(n.func.value, ast.Name)
                and n.func.value.id == "self"
                for n in ast.walk(node)
            )
            if not has_ensure_one:
                _safe_self_attrs = {"env", "id", "ids", "pool", "display_name", "create_date", "write_date"}
                def _walk_non_loop_stmts(stmts):
                    for st in stmts:
                        if isinstance(st, ast.For) and isinstance(st.iter, ast.Name) and st.iter.id == "self":
                            continue
                        if isinstance(st, ast.Assign):
                            has_self_target = any(
                                isinstance(t, ast.Attribute)
                                and isinstance(t.value, ast.Name)
                                and t.value.id == "self"
                                and not t.attr.startswith("_")
                                and t.attr not in _safe_self_attrs
                                for t in st.targets
                            )
                            if has_self_target:
                                call_funcs = {id(n.func) for n in ast.walk(st.value) if isinstance(n, ast.Call)}
                                self_reads = [
                                    n.attr
                                    for n in ast.walk(st.value)
                                    if isinstance(n, ast.Attribute)
                                    and isinstance(n.value, ast.Name)
                                    and n.value.id == "self"
                                    and id(n) not in call_funcs
                                    and not n.attr.startswith("_")
                                    and n.attr not in _safe_self_attrs
                                ]
                                if self_reads:
                                    self.add(
                                        "BATCH_SINGLETON_ASSUMPTION",
                                        st,
                                        {"method": node.name, "read_attr": self_reads[0]},
                                        context=self.current_context,
                                    )
                        for child_list_name in ("body", "orelse", "finalbody"):
                            child_list = getattr(st, child_list_name, None)
                            if isinstance(child_list, list):
                                _walk_non_loop_stmts(child_list)
                _walk_non_loop_stmts(node.body)
        self.generic_visit(node)
        self.recordset_alias_stack.pop()
        self.widget_var_stack.pop()
        self.sql_var_stack.pop()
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
                for k in node.value.keywords:
                    if k.arg in {"required", "readonly", "store", "index", "copy", "tracking", "company_dependent", "manual"} and isinstance(k.value, ast.Constant):
                        if isinstance(k.value.value, str):
                            val_str = k.value.value.strip()
                            if val_str in ("True", "False", "1", "0"):
                                self.add("FIELD_PARAM_BOOL_STRING", k, {"field_name": target.id, "param": k.arg, "value": val_str}, context=self.current_context)
                        elif type(k.value.value) is int and k.value.value in (0, 1):
                            self.add("FIELD_PARAM_BOOL_STRING", k, {"field_name": target.id, "param": k.arg, "value": str(k.value.value)}, context=self.current_context)
                has_comodel_arg = bool(node.value.args) or any(k.arg in {"comodel_name", "related"} for k in node.value.keywords)
                for k in node.value.keywords:
                    if k.arg == "domain" and _domain_ast_has_product_type(k.value, comodel):
                        self.add("PRODUCT_TYPE_DOMAIN", k.value, {"target_model": comodel or "product.product", "source_kind": "field_domain"}, context=self.current_context)
                self.add("FIELD", node, {"name": target.id, "type": field_type, "arguments": positional, "keywords": kwargs, "comodel": comodel, "related": kwargs.get("related"), "has_comodel_arg": has_comodel_arg}, context=self.current_context, certainty=certainty)
            if isinstance(target, ast.Attribute) and target.attr == "context":
                if isinstance(target.value, ast.Attribute) and target.value.attr == "env":
                    self.add(
                        "ENV_CONTEXT_ASSIGN",
                        node,
                        {
                            "base": _name(target.value.value) or "",
                            "target_count": len(node.targets),
                            "in_model_class": bool(self.class_context_stack),
                        },
                        context=self.current_context,
                    )
                elif isinstance(target.value, ast.Name) and target.value.id == "env":
                    self.add(
                        "ENV_CONTEXT_ASSIGN",
                        node,
                        {
                            "base": "env",
                            "is_env_var": True,
                            "target_count": len(node.targets),
                            "in_model_class": bool(self.class_context_stack),
                        },
                        context=self.current_context,
                    )
        if self.sql_var_stack:
            sql_text, sql_dyn = _extract_sql_text(node.value)
            if sql_text is not None:
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        self.sql_var_stack[-1][target.id] = (sql_text, sql_dyn)
        self.generic_visit(node)

    def visit_AugAssign(self, node):
        if self.sql_var_stack and isinstance(node.op, ast.Add) and isinstance(node.target, ast.Name):
            sql_text, sql_dyn = _extract_sql_text(node.value)
            if sql_text is not None and node.target.id in self.sql_var_stack[-1]:
                prev_text, prev_dyn = self.sql_var_stack[-1][node.target.id]
                self.sql_var_stack[-1][node.target.id] = (f"{prev_text} {sql_text}", prev_dyn or sql_dyn)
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
            for k in node.value.keywords:
                if k.arg in {"required", "readonly", "store", "index", "copy", "tracking", "company_dependent", "manual"} and isinstance(k.value, ast.Constant):
                    if isinstance(k.value.value, str):
                        val_str = k.value.value.strip()
                        if val_str in ("True", "False", "1", "0"):
                            self.add("FIELD_PARAM_BOOL_STRING", k, {"field_name": target.id, "param": k.arg, "value": val_str}, context=self.current_context)
                    elif type(k.value.value) is int and k.value.value in (0, 1):
                        self.add("FIELD_PARAM_BOOL_STRING", k, {"field_name": target.id, "param": k.arg, "value": str(k.value.value)}, context=self.current_context)
            has_comodel_arg = bool(node.value.args) or any(k.arg in {"comodel_name", "related"} for k in node.value.keywords)
            for k in node.value.keywords:
                if k.arg == "domain" and _domain_ast_has_product_type(k.value, comodel):
                    self.add("PRODUCT_TYPE_DOMAIN", k.value, {"target_model": comodel or "product.product", "source_kind": "field_domain"}, context=self.current_context)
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
                    "has_comodel_arg": has_comodel_arg,
                },
                context=self.current_context,
                certainty=certainty,
            )
        self.generic_visit(node)
    def visit_Call(self, node):
        name = _name(node.func)
        method = node.func.attr if isinstance(node.func, ast.Attribute) else (name.split(".")[-1] if name else None)
        resolved_receiver_model = (
            self._infer_recordset_model(node.func.value)
            if isinstance(node.func, ast.Attribute)
            else None
        )
        data = {
            "callee": name,
            "method": method,
            "arguments": [_literal(x) for x in node.args],
            "keywords": {x.arg: _literal(x.value) for x in node.keywords if x.arg},
            "resolved_model": resolved_receiver_model,
        }
        self.add("CALL", node, data, context=self.current_context)
        if name == "json.loads" and len(node.args) == 1 and not node.keywords and id(node) not in self._guarded_json_loads_ids:
            arg0 = node.args[0]
            widget_field: str | None = None
            arg_name: str | None = None
            if (
                isinstance(arg0, ast.Attribute)
                and arg0.attr in {"invoice_payments_widget", "invoice_outstanding_credits_debits_widget"}
                and _name(arg0.value) is not None
            ):
                widget_field = arg0.attr
                arg_name = f"{_name(arg0.value)}.{arg0.attr}"
            elif isinstance(arg0, ast.Name) and self.widget_var_stack and arg0.id in self.widget_var_stack[-1]:
                widget_field = self.widget_var_stack[-1][arg0.id]
                arg_name = arg0.id
            if widget_field is not None and arg_name is not None:
                self.add(
                    "INVOICE_WIDGET_JSON_LOADS",
                    node,
                    {"arg_name": arg_name, "widget_field": widget_field},
                    context=self.current_context,
                )
        if method in {"search", "search_count", "search_read", "search_fetch"} and node.args:
            dom_node = node.args[0]
            if _domain_ast_has_product_type(dom_node, resolved_receiver_model):
                self.add(
                    "PRODUCT_TYPE_DOMAIN",
                    dom_node,
                    {"target_model": resolved_receiver_model or "product.product", "source_kind": "search_domain"},
                    context=self.current_context,
                )
        if method in {"write", "create", "copy"} and resolved_receiver_model and node.args:
            arg0 = node.args[0]
            dict_nodes = (
                [arg0]
                if isinstance(arg0, ast.Dict)
                else ([el for el in arg0.elts if isinstance(el, ast.Dict)] if isinstance(arg0, ast.List) else [])
            )
            for d_node in dict_nodes:
                for k_node in d_node.keys:
                    if k_node is None:
                        continue
                    key = _literal(k_node)
                    if isinstance(key, str):
                        self.add(
                            "ORM_WRITE_FIELD",
                            k_node,
                            {"key": key, "method": method, "resolved_model": resolved_receiver_model},
                            context=self.current_context,
                        )
        if method == "execute" and node.args:
            query_node = node.args[0]
            query, extracted_dynamic = _extract_sql_text(query_node)
            if query is None and isinstance(query_node, ast.Name) and self.sql_var_stack:
                resolved = self.sql_var_stack[-1].get(query_node.id)
                if resolved is not None:
                    query, extracted_dynamic = resolved
            dynamic = extracted_dynamic or (
                query is None and isinstance(query_node, (ast.JoinedStr, ast.BinOp, ast.Call, ast.Name))
            )
            self.add(
                "SQL_EXECUTE",
                node,
                {
                    "query": query if isinstance(query, str) else None,
                    "dynamic": dynamic,
                    "expression": ast.unparse(query_node) if dynamic else None,
                    "tables": sorted(set(re.findall(r"\b(?:from|join|update|into)\s+([a-zA-Z_][\w.]*)", (query or ""), re.IGNORECASE))),
                },
                context=self.current_context,
                certainty=ResolutionCertainty.KNOWN if (isinstance(query, str) and not dynamic) else ResolutionCertainty.UNKNOWN,
            )
        if (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            self.add(
                "DICT_ACCESS",
                node,
                {
                    "key": node.args[0].value,
                    "base": _name(node.func.value),
                    "access": "get",
                    "resolved_model": resolved_receiver_model,
                },
                context=self.current_context,
            )
        if (
            isinstance(node.func, ast.Attribute)
            and node.func.attr in {"mapped", "filtered"}
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            self.add(
                "FIELD_PATH_ACCESS",
                node,
                {
                    "path": node.args[0].value,
                    "base": _name(node.func.value),
                    "method": node.func.attr,
                    "resolved_model": self._infer_recordset_model(node.func.value),
                },
                context=self.current_context,
            )
        self.generic_visit(node)
    def visit_Attribute(self, node):
        if isinstance(node.ctx, ast.Load):
            resolved_model = self._infer_recordset_model(node.value)
            self.add(
                "ATTRIBUTE_ACCESS",
                node,
                {"attribute": node.attr, "base": _name(node.value), "resolved_model": resolved_model},
                context=self.current_context,
                certainty=ResolutionCertainty.UNKNOWN,
            )
        self.generic_visit(node)
    def visit_Subscript(self, node):
        key = _literal(node.slice)
        if isinstance(key, str):
            self.add(
                "DICT_ACCESS",
                node,
                {"key": key, "base": _name(node.value), "access": "subscript", "resolved_model": self._infer_recordset_model(node.value)},
                context=self.current_context,
            )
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
        if _domain(value): self.add("DOMAIN", node, {"value": value}, context=self.current_context)
        self.generic_visit(node)
    def visit_Compare(self, node):
        if len(node.ops) == 1 and len(node.comparators) == 1 and isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
            left, right = node.left, node.comparators[0]
            attr_node = None
            const_node = None
            if isinstance(left, ast.Attribute) and left.attr == "type" and isinstance(right, ast.Constant) and right.value == "product":
                attr_node, const_node = left, right
            elif isinstance(right, ast.Attribute) and right.attr == "type" and isinstance(left, ast.Constant) and left.value == "product":
                attr_node, const_node = right, left
            if attr_node is not None and const_node is not None:
                resolved_model = self._infer_recordset_model(attr_node.value)
                if resolved_model in {"product.product", "product.template"}:
                    self.add(
                        "PRODUCT_TYPE_COMPARE",
                        node,
                        {
                            "op": "eq" if isinstance(node.ops[0], ast.Eq) else "neq",
                            "base": _name(attr_node.value),
                            "resolved_model": resolved_model,
                        },
                        context=self.current_context,
                    )
        if (
            len(node.ops) == 1
            and len(node.comparators) == 1
            and isinstance(node.ops[0], (ast.Eq, ast.NotEq))
            and isinstance(node.left, ast.Attribute)
            and node.left.attr == "category_id"
            and isinstance(node.comparators[0], ast.Attribute)
            and node.comparators[0].attr == "category_id"
        ):
            left_base, right_base = node.left.value, node.comparators[0].value
            if (
                _name(left_base) is not None
                and _name(right_base) is not None
                and self._infer_recordset_model(left_base) == "uom.uom"
                and self._infer_recordset_model(right_base) == "uom.uom"
            ):
                self.add(
                    "UOM_CATEGORY_COMPARE",
                    node,
                    {
                        "op": "eq" if isinstance(node.ops[0], ast.Eq) else "neq",
                        "left_base": _name(left_base),
                        "right_base": _name(right_base),
                    },
                    context=self.current_context,
                )
        self.generic_visit(node)

    def visit_IfExp(self, node):
        if any(isinstance(sub, ast.Call) and _name(sub.func) == "isinstance" for sub in ast.walk(node.test)):
            for branch in (node.body, node.orelse):
                for sub in ast.walk(branch):
                    if isinstance(sub, ast.Call) and _name(sub.func) == "json.loads":
                        self._guarded_json_loads_ids.add(id(sub))
        self.generic_visit(node)

    def visit_If(self, node):
        if any(isinstance(sub, ast.Call) and _name(sub.func) == "isinstance" for sub in ast.walk(node.test)):
            for stmt in node.body:
                for sub in ast.walk(stmt):
                    if isinstance(sub, ast.Call) and _name(sub.func) == "json.loads":
                        self._guarded_json_loads_ids.add(id(sub))
        self.generic_visit(node)
