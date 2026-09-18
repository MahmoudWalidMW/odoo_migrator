import re
from .models import Observation, ResolutionCertainty, SourceSpan, normalized

class JavaScriptScanner:
    patterns=(("ODOO_DEFINE",r"\bodoo\.define\s*\("),("REQUIRE",r"\brequire\s*\("),("WIDGET_EXTEND",r"\bWidget\.extend\s*\("),("PUBLIC_WIDGET",r"\bpublicWidget\b"),("IMPORT",r"^\s*import\s+"))
    @classmethod
    def scan_text(cls,text,module,file,scope="unknown",runtime_referenced=False):
        referenced=runtime_referenced; clean=cls._code_only(text)
        result=[]
        for kind,pattern in cls.patterns:
            for match in re.finditer(pattern,clean,re.M):
                result.append(Observation(kind,module,file,scope,{"runtime_referenced":referenced},SourceSpan(clean.count("\n",0,match.start())+1),{},ResolutionCertainty.KNOWN,"javascript_syntax"))
        return normalized(result)

    @staticmethod
    def _code_only(text):
        """Mask comments and quoted literals without changing line/column offsets."""
        out=[]; i=0; quote=None
        while i < len(text):
            if quote:
                c=text[i]; out.append("\n" if c=="\n" else " ")
                if c == "\\" and i + 1 < len(text): out.append("\n" if text[i+1]=="\n" else " "); i += 2; continue
                if c == quote: quote=None
                i += 1; continue
            if text[i] in "'\"`": quote=text[i]; out.append(" "); i += 1; continue
            if text.startswith("//", i):
                end=text.find("\n", i); end=len(text) if end<0 else end
                out.extend(" " for _ in text[i:end]); i=end; continue
            if text.startswith("/*", i):
                end=text.find("*/", i+2); end=len(text) if end<0 else end+2
                out.extend("\n" if c=="\n" else " " for c in text[i:end]); i=end; continue
            out.append(text[i]); i+=1
        return "".join(out)
