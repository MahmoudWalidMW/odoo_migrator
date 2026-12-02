"""Read-only JavaScript / OWL / POS frontend syntax scanner."""

import re

from .models import Observation, ResolutionCertainty, SourceSpan, normalized

_ODOO_MODULE_PRAGMA_RE = re.compile(r"(?:/\*[\s\S]*?@odoo-module\b|//[^\n]*@odoo-module\b)")
_ES_MODULE_SYNTAX_RE = re.compile(r"^\s*(?:import\s+(?:[\w*{]|['\"])|export\s+(?:default|class|function|const|let|var|\{))", re.M)
_PATCH_3ARG_RE = re.compile(
    r"\bpatch\s*\(\s*([^,()]+?)\s*,\s*(['\"][^'\"\n]+['\"])\s*,\s*(\{)",
)
_THIS_SUPER_RE = re.compile(r"\bthis\._super\s*\(")
_LEGACY_RPC_RE = re.compile(r"\b(?:rpc\.query|ajax\.jsonRpc|ajax\.rpc|this\._rpc)\s*\(")
_USE_SERVICE_RPC_STR_RE = re.compile(r"""\buseService\s*\(\s*(['"])rpc\1\s*\)""")
_IMPORT_RPC_SERVICE_STR_RE = re.compile(r"""from\s+(['"])@web/core/network/rpc_service\1""")
_POS_REGISTRIES_RE = re.compile(
    r"\b(?:Registries\.(?:Component|Model)\.(?:extend|add|addByExtending)|point_of_sale\.Registries)\b"
)
_OWL1_REMOVED_RE = re.compile(
    r"\b(?:owl\.hooks|owl\.tags|QWeb\.registerComponent)\b"
)
_WEB_EDITOR_IMPORT_RE = re.compile(
    r"""(?:from\s+(['"])(@web_editor/[^'"]+)\1|\brequire\s*\(\s*(['"])(web_editor\.[^'"]+)\3\s*\))"""
)
_CLASS_DECL_RE = re.compile(r"\bclass\s+([A-Z][\w$]*)\s+extends\b")
_REGISTRY_ADD_RE = re.compile(
    r"""\bregistry\s*\.\s*category\s*\(\s*(['"])(fields|views|view_widgets)\1\s*\)\s*\.\s*add\s*\(\s*(['"])([^'"]+)\3\s*,\s*([A-Za-z_$][\w$]*)\s*[,)]"""
)
_ARCH_PARSE_BOOL_RE = re.compile(r"\barchParseBoolean\s*\(")


class JavaScriptScanner:
    patterns = (
        ("ODOO_DEFINE", r"\bodoo\.define\s*\("),
        ("REQUIRE", r"\brequire\s*\("),
        ("WIDGET_EXTEND", r"\bWidget\.extend\s*\("),
        ("PUBLIC_WIDGET", r"\bpublicWidget\b"),
        ("IMPORT", r"^\s*import\s+"),
    )

    @classmethod
    def scan_text(
        cls,
        text: str,
        module: str,
        file: str,
        scope: str = "unknown",
        runtime_referenced: bool = False,
    ) -> list[Observation]:
        referenced = runtime_referenced
        clean = cls._code_only(text)
        result: list[Observation] = []

        for kind, pattern in cls.patterns:
            for match in re.finditer(pattern, clean, re.M):
                result.append(
                    Observation(
                        kind,
                        module,
                        file,
                        scope,
                        {"runtime_referenced": referenced},
                        SourceSpan(clean.count("\n", 0, match.start()) + 1),
                        {},
                        ResolutionCertainty.KNOWN,
                        "javascript_syntax",
                    )
                )

        has_es_syntax = bool(_ES_MODULE_SYNTAX_RE.search(clean))
        has_odoo_module_pragma = bool(_ODOO_MODULE_PRAGMA_RE.search(text))
        if has_es_syntax and not has_odoo_module_pragma and not file.endswith(".ts"):
            result.append(
                Observation(
                    "JS_MISSING_ODOO_MODULE",
                    module,
                    file,
                    scope,
                    {"runtime_referenced": referenced},
                    SourceSpan(1),
                    {},
                    ResolutionCertainty.KNOWN,
                    "javascript_syntax",
                )
            )

        has_this_super = bool(_THIS_SUPER_RE.search(clean))
        # Match 3-arg patch(target, "patch_name", { ... }) on original text outside comments
        uncommented = cls._comments_masked(text)
        for m_patch in _PATCH_3ARG_RE.finditer(uncommented):
            line = uncommented.count("\n", 0, m_patch.start()) + 1
            result.append(
                Observation(
                    "JS_PATCH_LEGACY_3ARG",
                    module,
                    file,
                    scope,
                    {
                        "target": m_patch.group(1).strip(),
                        "patch_name": m_patch.group(2),
                        "has_this_super": has_this_super,
                        "runtime_referenced": referenced,
                    },
                    SourceSpan(line),
                    {},
                    ResolutionCertainty.KNOWN,
                    "javascript_syntax",
                )
            )

        if has_es_syntax or has_odoo_module_pragma:
            for m_sup in _THIS_SUPER_RE.finditer(clean):
                line = clean.count("\n", 0, m_sup.start()) + 1
                result.append(
                    Observation(
                        "JS_ES_THIS_SUPER",
                        module,
                        file,
                        scope,
                        {"runtime_referenced": referenced},
                        SourceSpan(line),
                        {},
                        ResolutionCertainty.KNOWN,
                        "javascript_syntax",
                    )
                )

        for m_rpc in _LEGACY_RPC_RE.finditer(clean):
            line = clean.count("\n", 0, m_rpc.start()) + 1
            call_tok = text[m_rpc.start() : m_rpc.end()].rstrip("(").strip()
            result.append(
                Observation(
                    "JS_LEGACY_RPC",
                    module,
                    file,
                    scope,
                    {"call": call_tok, "runtime_referenced": referenced},
                    SourceSpan(line),
                    {},
                    ResolutionCertainty.KNOWN,
                    "javascript_syntax",
                )
            )

        for m_svc in _USE_SERVICE_RPC_STR_RE.finditer(uncommented):
            line = uncommented.count("\n", 0, m_svc.start()) + 1
            result.append(
                Observation(
                    "JS_REMOVED_RPC_SERVICE",
                    module,
                    file,
                    scope,
                    {"kind": "useService", "runtime_referenced": referenced},
                    SourceSpan(line),
                    {},
                    ResolutionCertainty.KNOWN,
                    "javascript_syntax",
                )
            )
        for m_imp in _IMPORT_RPC_SERVICE_STR_RE.finditer(uncommented):
            line = uncommented.count("\n", 0, m_imp.start()) + 1
            result.append(
                Observation(
                    "JS_REMOVED_RPC_SERVICE",
                    module,
                    file,
                    scope,
                    {"kind": "import_rpc_service", "runtime_referenced": referenced},
                    SourceSpan(line),
                    {},
                    ResolutionCertainty.KNOWN,
                    "javascript_syntax",
                )
            )

        for m_pos in _POS_REGISTRIES_RE.finditer(clean):
            line = clean.count("\n", 0, m_pos.start()) + 1
            result.append(
                Observation(
                    "JS_POS_REGISTRIES",
                    module,
                    file,
                    scope,
                    {"symbol": text[m_pos.start() : m_pos.end()], "runtime_referenced": referenced},
                    SourceSpan(line),
                    {},
                    ResolutionCertainty.KNOWN,
                    "javascript_syntax",
                )
            )

        for m_owl1 in _OWL1_REMOVED_RE.finditer(clean):
            line = clean.count("\n", 0, m_owl1.start()) + 1
            result.append(
                Observation(
                    "JS_OWL1_REMOVED_API",
                    module,
                    file,
                    scope,
                    {"symbol": text[m_owl1.start() : m_owl1.end()], "runtime_referenced": referenced},
                    SourceSpan(line),
                    {},
                    ResolutionCertainty.KNOWN,
                    "javascript_syntax",
                )
            )

        for m_we in _WEB_EDITOR_IMPORT_RE.finditer(uncommented):
            line = uncommented.count("\n", 0, m_we.start()) + 1
            spec = m_we.group(2) or m_we.group(4) or "@web_editor"
            result.append(
                Observation(
                    "JS_WEB_EDITOR_IMPORT",
                    module,
                    file,
                    scope,
                    {"module_spec": spec, "runtime_referenced": referenced},
                    SourceSpan(line),
                    {},
                    ResolutionCertainty.KNOWN,
                    "javascript_syntax",
                )
            )

        declared_classes = {m_cls.group(1) for m_cls in _CLASS_DECL_RE.finditer(clean)}
        if declared_classes:
            for m_reg in _REGISTRY_ADD_RE.finditer(uncommented):
                cls_ident = m_reg.group(5)
                if cls_ident in declared_classes:
                    line = uncommented.count("\n", 0, m_reg.start()) + 1
                    result.append(
                        Observation(
                            "JS_REGISTRY_DIRECT_CLASS",
                            module,
                            file,
                            scope,
                            {
                                "category": m_reg.group(2),
                                "key": m_reg.group(4),
                                "class_name": cls_ident,
                                "runtime_referenced": referenced,
                            },
                            SourceSpan(line),
                            {},
                            ResolutionCertainty.KNOWN,
                            "javascript_syntax",
                        )
                    )

        for m_apb in _ARCH_PARSE_BOOL_RE.finditer(clean):
            line = clean.count("\n", 0, m_apb.start()) + 1
            result.append(
                Observation(
                    "JS_ARCH_PARSE_BOOLEAN",
                    module,
                    file,
                    scope,
                    {"runtime_referenced": referenced},
                    SourceSpan(line),
                    {},
                    ResolutionCertainty.KNOWN,
                    "javascript_syntax",
                )
            )

        return normalized(result)

    @staticmethod
    def _comments_masked(text: str) -> str:
        """Mask // and /*...*/ comments while preserving string literals and line offsets."""
        out: list[str] = []
        i = 0
        n = len(text)
        quote: str | None = None
        while i < n:
            c = text[i]
            if quote is not None:
                out.append(c)
                if c == "\\" and i + 1 < n:
                    out.append(text[i + 1])
                    i += 2
                    continue
                if c == quote:
                    quote = None
                i += 1
                continue
            if c in ("'", '"', "`"):
                quote = c
                out.append(c)
                i += 1
                continue
            if text.startswith("//", i):
                end = text.find("\n", i)
                end = n if end < 0 else end
                out.extend(" " for _ in range(end - i))
                i = end
                continue
            if text.startswith("/*", i):
                end = text.find("*/", i + 2)
                end = n if end < 0 else end + 2
                out.extend("\n" if ch == "\n" else " " for ch in text[i:end])
                i = end
                continue
            out.append(c)
            i += 1
        return "".join(out)

    @staticmethod
    def _code_only(text: str) -> str:
        """Mask comments and quoted literals without changing line/column offsets."""
        out = []
        i = 0
        quote = None
        while i < len(text):
            if quote:
                c = text[i]
                out.append("\n" if c == "\n" else " ")
                if c == "\\" and i + 1 < len(text):
                    out.append("\n" if text[i + 1] == "\n" else " ")
                    i += 2
                    continue
                if c == quote:
                    quote = None
                i += 1
                continue
            if text[i] in "'\"`":
                quote = text[i]
                out.append(" ")
                i += 1
                continue
            if text.startswith("//", i):
                end = text.find("\n", i)
                end = len(text) if end < 0 else end
                out.extend(" " for _ in text[i:end])
                i = end
                continue
            if text.startswith("/*", i):
                end = text.find("*/", i + 2)
                end = len(text) if end < 0 else end + 2
                out.extend("\n" if c == "\n" else " " for c in text[i:end])
                i = end
                continue
            out.append(text[i])
            i += 1
        return "".join(out)
