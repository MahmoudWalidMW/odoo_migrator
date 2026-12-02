"""Scanner for Odoo module description HTML compatibility issues."""

import re

from .models import Observation, ResolutionCertainty, SourceSpan


_XML_DECLARATION_RE = re.compile(
    r"(?im)^\s*<\?xml\b[^?]*encoding\s*=\s*(['\"]).*?\1\s*\?>[ \t]*(?:\r?\n|$)"
)


class DescriptionScanner:
    """Detect XML declarations that lxml rejects in Unicode HTML input."""

    @staticmethod
    def scan_text(text: str, module: str, file: str, scope: str = "description") -> list[Observation]:
        if "static/description/index.html" not in file.replace("\\", "/"):
            return []
        match = _XML_DECLARATION_RE.search(text)
        if not match:
            return []
        line = text.count("\n", 0, match.start()) + 1
        return [Observation(
            kind="DESCRIPTION_XML_DECLARATION",
            module=module,
            file=file,
            scope=scope,
            data={"declaration": match.group(0).strip()},
            span=SourceSpan(line=line),
            certainty=ResolutionCertainty.KNOWN,
            scanner="description_html",
        )]
