"""Read-only SCSS / CSS asset scanner for Odoo frontend and theme stylesheets."""

import re

from .models import Observation, ResolutionCertainty, SourceSpan, normalized

_VAR_DECL_RE = re.compile(r"(\$[a-zA-Z_][a-zA-Z0-9_-]*)\s*:")
_VAR_USE_RE = re.compile(r"(\$o-[a-zA-Z0-9_-]+)(?!\s*:)")
_MIXIN_DECL_RE = re.compile(r"@mixin\s+([a-zA-Z_][a-zA-Z0-9_-]*)")
_MIXIN_INCLUDE_RE = re.compile(r"@include\s+([a-zA-Z_][a-zA-Z0-9_-]*)")


class ScssScanner:
    """Scan .scss and .css stylesheets while masking comments and string literals."""

    @classmethod
    def scan_text(
        cls,
        text: str,
        module: str,
        file: str,
        scope: str = "runtime",
        runtime_referenced: bool = False,
    ) -> list[Observation]:
        clean = cls._mask_comments_and_strings(text)
        result: list[Observation] = []

        local_vars: set[str] = set()
        for m_decl in _VAR_DECL_RE.finditer(clean):
            vname = m_decl.group(1)
            local_vars.add(vname)
            line = clean.count("\n", 0, m_decl.start()) + 1
            result.append(
                Observation(
                    "SCSS_VAR_DECL",
                    module,
                    file,
                    scope,
                    {"name": vname, "runtime_referenced": runtime_referenced},
                    SourceSpan(line),
                    {},
                    ResolutionCertainty.KNOWN,
                    "scss_syntax",
                )
            )

        local_mixins: set[str] = set()
        for m_mix in _MIXIN_DECL_RE.finditer(clean):
            mname = m_mix.group(1)
            local_mixins.add(mname)
            line = clean.count("\n", 0, m_mix.start()) + 1
            result.append(
                Observation(
                    "SCSS_MIXIN_DECL",
                    module,
                    file,
                    scope,
                    {"name": mname, "runtime_referenced": runtime_referenced},
                    SourceSpan(line),
                    {},
                    ResolutionCertainty.KNOWN,
                    "scss_syntax",
                )
            )

        for m_use in _VAR_USE_RE.finditer(clean):
            vname = m_use.group(1)
            if vname in local_vars:
                continue
            line = clean.count("\n", 0, m_use.start()) + 1
            result.append(
                Observation(
                    "SCSS_VAR_REF",
                    module,
                    file,
                    scope,
                    {"name": vname, "runtime_referenced": runtime_referenced},
                    SourceSpan(line),
                    {},
                    ResolutionCertainty.KNOWN,
                    "scss_syntax",
                )
            )

        for m_inc in _MIXIN_INCLUDE_RE.finditer(clean):
            mname = m_inc.group(1)
            if mname in local_mixins:
                continue
            line = clean.count("\n", 0, m_inc.start()) + 1
            result.append(
                Observation(
                    "SCSS_MIXIN_INCLUDE",
                    module,
                    file,
                    scope,
                    {"name": mname, "runtime_referenced": runtime_referenced},
                    SourceSpan(line),
                    {},
                    ResolutionCertainty.KNOWN,
                    "scss_syntax",
                )
            )

        return normalized(result)

    @staticmethod
    def _mask_comments_and_strings(text: str) -> str:
        """Mask //, /*...*/, and quoted strings while preserving exact line offsets."""
        out: list[str] = []
        i = 0
        n = len(text)
        quote: str | None = None
        while i < n:
            c = text[i]
            if quote is not None:
                out.append("\n" if c == "\n" else " ")
                if c == "\\" and i + 1 < n:
                    out.append("\n" if text[i + 1] == "\n" else " ")
                    i += 2
                    continue
                if c == quote:
                    quote = None
                i += 1
                continue
            if c in ("'", '"'):
                quote = c
                out.append(" ")
                i += 1
                continue
            if text.startswith("//", i):
                end = text.find("\n", i)
                if end < 0:
                    end = n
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
