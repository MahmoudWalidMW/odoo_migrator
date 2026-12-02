"""Read-only syntax validators for Python, XML, and Manifest files."""

import ast
import hashlib
from pathlib import Path
import py_compile
import tempfile

import libcst
from lxml import etree

from odoo_migrator.discovery.addons import DiscoveredModule
from odoo_migrator.discovery.file_scope import classify_file
from odoo_migrator.discovery.manifests import parse_manifest
from odoo_migrator.domain.enums import Scope
from .models import (
    ProjectValidationReport,
    ValidationCategory,
    ValidationIssue,
    ValidationSeverity,
)


def validate_python_source(
    source_text: str,
    file_path: str,
    temp_dir: Path | str | None = None,
) -> list[ValidationIssue]:
    """
    Validate Python source text strictly in-memory and in an isolated external temp directory.
    Guarantees zero writes (__pycache__, *.pyc, or temp files) inside the source addon tree.
    """
    issues: list[ValidationIssue] = []

    # 1. AST parse (in-memory)
    try:
        ast.parse(source_text, filename=file_path)
    except SyntaxError as e:
        issues.append(
            ValidationIssue(
                file_path=file_path,
                line=e.lineno,
                column=e.offset,
                category=ValidationCategory.PYTHON,
                severity=ValidationSeverity.ERROR,
                code="PY_SYNTAX_ERROR",
                message=f"Python AST syntax error: {e.msg}",
                context={"details": str(e)},
            )
        )
        return issues

    # 2. LibCST parse (in-memory)
    try:
        libcst.parse_module(source_text)
    except libcst.ParserSyntaxError as e:
        issues.append(
            ValidationIssue(
                file_path=file_path,
                line=e.raw_line,
                column=e.raw_column,
                category=ValidationCategory.PYTHON,
                severity=ValidationSeverity.ERROR,
                code="LIBCST_SYNTAX_ERROR",
                message=f"LibCST syntax error: {e.message}",
                context={"details": str(e)},
            )
        )
        return issues

    # 3. In-memory bytecode compilation
    try:
        compile(source_text, file_path, "exec", dont_inherit=True)
    except SyntaxError as e:
        issues.append(
            ValidationIssue(
                file_path=file_path,
                line=e.lineno,
                column=e.offset,
                category=ValidationCategory.PYTHON,
                severity=ValidationSeverity.ERROR,
                code="PY_COMPILE_ERROR",
                message=f"Python compilation error: {e.msg}",
                context={"details": str(e)},
            )
        )
        return issues

    # 4. Conformance with py_compile using isolated external temporary directory
    if temp_dir is not None:
        td = Path(temp_dir)
    else:
        # If no external temp dir provided, create a localized one outside the project tree
        with tempfile.TemporaryDirectory() as scoped_tmp:
            return validate_python_source(source_text, file_path, temp_dir=Path(scoped_tmp))

    safe_name = hashlib.sha256(file_path.encode("utf-8")).hexdigest()
    temp_src = td / f"{safe_name}.py"
    temp_cfile = td / f"{safe_name}.pyc"

    try:
        temp_src.write_text(source_text, encoding="utf-8")
        py_compile.compile(str(temp_src), cfile=str(temp_cfile), doraise=True)
    except py_compile.PyCompileError as e:
        issues.append(
            ValidationIssue(
                file_path=file_path,
                line=getattr(e, "lineno", None),
                column=None,
                category=ValidationCategory.PYTHON,
                severity=ValidationSeverity.ERROR,
                code="PY_COMPILEALL_ERROR",
                message=f"py_compile error: {e.msg}",
                context={"details": str(e)},
            )
        )
    finally:
        if temp_src.exists():
            temp_src.unlink()
        if temp_cfile.exists():
            temp_cfile.unlink()

    return issues


def validate_xml_source(source_text: str, file_path: str) -> list[ValidationIssue]:
    """Validate XML source strictly without recovery using lxml."""
    issues: list[ValidationIssue] = []
    parser = etree.XMLParser(recover=False, resolve_entities=False)
    try:
        etree.fromstring(source_text.encode("utf-8"), parser=parser)
    except etree.XMLSyntaxError as e:
        issues.append(
            ValidationIssue(
                file_path=file_path,
                line=e.lineno,
                column=e.position[1] if e.position else None,
                category=ValidationCategory.XML,
                severity=ValidationSeverity.ERROR,
                code="XML_SYNTAX_ERROR",
                message=f"XML syntax error: {e.msg}",
                context={"error_log": [str(entry) for entry in e.error_log]},
            )
        )
    return issues


def validate_manifest_path(manifest_path: Path, canonical_path: str) -> list[ValidationIssue]:
    """Validate an Odoo addon manifest safely without code execution."""
    issues: list[ValidationIssue] = []
    if not manifest_path.exists() or not manifest_path.is_file():
        issues.append(
            ValidationIssue(
                file_path=canonical_path,
                line=None,
                column=None,
                category=ValidationCategory.MANIFEST,
                severity=ValidationSeverity.ERROR,
                code="MANIFEST_NOT_FOUND",
                message=f"Manifest file not found: {canonical_path}",
            )
        )
        return issues

    try:
        parsed = parse_manifest(manifest_path)
    except Exception as e:
        issues.append(
            ValidationIssue(
                file_path=canonical_path,
                line=None,
                column=None,
                category=ValidationCategory.MANIFEST,
                severity=ValidationSeverity.ERROR,
                code="MANIFEST_PARSE_ERROR",
                message=f"Manifest parse failure: {e}",
            )
        )
        return issues

    for diag in parsed.diagnostics:
        diag_code = getattr(diag, "code", "DIAGNOSTIC")
        issue_code = diag_code if diag_code.startswith("MANIFEST_") else f"MANIFEST_{diag_code}"
        issues.append(
            ValidationIssue(
                file_path=canonical_path,
                line=getattr(diag, "line", None),
                column=None,
                category=ValidationCategory.MANIFEST,
                severity=ValidationSeverity.ERROR if getattr(diag, "level", "error") == "error" else ValidationSeverity.WARNING,
                code=issue_code,
                message=getattr(diag, "message", "Manifest diagnostic"),
            )
        )

    # Required structure verification
    if not isinstance(parsed.raw_data, dict):
        issues.append(
            ValidationIssue(
                file_path=canonical_path,
                line=None,
                column=None,
                category=ValidationCategory.MANIFEST,
                severity=ValidationSeverity.ERROR,
                code="MANIFEST_NOT_A_DICT",
                message="Manifest did not evaluate to a dictionary.",
            )
        )

    return issues


def validate_javascript_source(source_text: str, file_path: str) -> list[ValidationIssue]:
    """Validate structural integrity of JavaScript/ES-module source (unclosed comments or quotes)."""
    issues: list[ValidationIssue] = []
    n = len(source_text)
    i = 0
    line = 1
    quote: str | None = None
    quote_start_line = 1
    in_block_comment = False
    block_start_line = 1
    prev_non_ws = ""
    prev_word = ""

    while i < n:
        ch = source_text[i]
        if ch == "\n":
            if quote in ("'", '"') and not (i > 0 and source_text[i - 1] == "\\"):
                issues.append(
                    ValidationIssue(
                        file_path=file_path,
                        line=quote_start_line,
                        column=None,
                        category=ValidationCategory.JAVASCRIPT,
                        severity=ValidationSeverity.ERROR,
                        code="JS_UNCLOSED_STRING",
                        message=f"Unterminated string literal starting on line {quote_start_line}.",
                    )
                )
                return issues
            line += 1
            i += 1
            continue

        if in_block_comment:
            if ch == "*" and i + 1 < n and source_text[i + 1] == "/":
                in_block_comment = False
                i += 2
                continue
            i += 1
            continue

        if quote is not None:
            if ch == "\\" and i + 1 < n:
                if source_text[i + 1] == "\n":
                    line += 1
                i += 2
                continue
            if ch == quote:
                quote = None
                prev_non_ws = ch
                prev_word = ""
            i += 1
            continue

        if ch in (" ", "\t", "\r"):
            i += 1
            continue

        if source_text.startswith("//", i):
            end = source_text.find("\n", i)
            i = n if end < 0 else end
            continue

        if source_text.startswith("/*", i):
            in_block_comment = True
            block_start_line = line
            i += 2
            continue

        if ch in ("'", '"', "`"):
            quote = ch
            quote_start_line = line
            i += 1
            continue

        if ch == "/" and (
            prev_non_ws in ("", "(", "[", "{", ",", ";", "=", ":", "!", "&", "|", "?", "+", "-", "*", "%", "<", ">")
            or prev_word in ("return", "case", "throw", "typeof", "void", "delete", "in", "of", "yield", "await")
        ):
            j = i + 1
            in_class = False
            closed = False
            while j < n and source_text[j] != "\n":
                rc = source_text[j]
                if rc == "\\" and j + 1 < n:
                    j += 2
                    continue
                if rc == "[" and not in_class:
                    in_class = True
                elif rc == "]" and in_class:
                    in_class = False
                elif rc == "/" and not in_class:
                    closed = True
                    j += 1
                    break
                j += 1
            if closed:
                i = j
                prev_non_ws = "/"
                prev_word = ""
                continue

        if ch.isalnum() or ch in ("_", "$"):
            start = i
            while i < n and (source_text[i].isalnum() or source_text[i] in ("_", "$")):
                i += 1
            prev_word = source_text[start:i]
            prev_non_ws = source_text[i - 1]
            continue

        prev_non_ws = ch
        prev_word = ""
        i += 1

    if in_block_comment:
        issues.append(
            ValidationIssue(
                file_path=file_path,
                line=block_start_line,
                column=None,
                category=ValidationCategory.JAVASCRIPT,
                severity=ValidationSeverity.ERROR,
                code="JS_UNCLOSED_COMMENT",
                message=f"Unterminated block comment starting on line {block_start_line}.",
            )
        )
    elif quote is not None:
        issues.append(
            ValidationIssue(
                file_path=file_path,
                line=quote_start_line,
                column=None,
                category=ValidationCategory.JAVASCRIPT,
                severity=ValidationSeverity.ERROR,
                code="JS_UNCLOSED_STRING",
                message=f"Unterminated literal starting on line {quote_start_line}.",
            )
        )
    return issues


def validate_module_syntax(
    module: DiscoveredModule,
    temp_dir: Path | str | None = None,
) -> list[ValidationIssue]:
    """Validate all Python, XML, JavaScript, and Manifest files within a discovered module."""
    issues: list[ValidationIssue] = []

    # 1. Manifest
    manifest_rel = f"{module.name}/{module.manifest_path.name}"
    issues.extend(validate_manifest_path(module.manifest_path, manifest_rel))

    # 2. Walk directory
    for file_path in sorted(module.path.rglob("*")):
        if not file_path.is_file() or file_path == module.manifest_path:
            continue
        rel_inside_module = file_path.relative_to(module.path).as_posix()
        canonical_path = f"{module.name}/{rel_inside_module}"

        if file_path.suffix == ".py":
            text = file_path.read_text(encoding="utf-8", errors="replace")
            issues.extend(validate_python_source(text, canonical_path, temp_dir=temp_dir))
        elif file_path.suffix == ".xml":
            text = file_path.read_text(encoding="utf-8", errors="replace")
            issues.extend(validate_xml_source(text, canonical_path))
        elif file_path.suffix == ".js":
            scope = classify_file(rel_inside_module).scope
            if scope not in (Scope.VENDOR, Scope.GENERATED, Scope.DESCRIPTION):
                text = file_path.read_text(encoding="utf-8", errors="replace")
                issues.extend(validate_javascript_source(text, canonical_path))

    return issues


def validate_project_syntax(
    modules: list[DiscoveredModule],
    temp_dir: Path | str | None = None,
) -> ProjectValidationReport:
    """Validate all files across all discovered project modules."""
    report = ProjectValidationReport()
    total_files = 0
    py_files = 0
    xml_files = 0
    js_files = 0
    manifest_files = len(modules)

    for mod in sorted(modules, key=lambda m: m.name):
        for f in mod.path.rglob("*"):
            if f.is_file():
                total_files += 1
                if f.suffix == ".py":
                    py_files += 1
                elif f.suffix == ".xml":
                    xml_files += 1
                elif f.suffix == ".js":
                    js_files += 1

        mod_issues = validate_module_syntax(mod, temp_dir=temp_dir)
        for issue in mod_issues:
            report.add_issue(issue)

    report.summary = {
        "modules_checked": len(modules),
        "total_files_checked": total_files,
        "python_files": py_files,
        "xml_files": xml_files,
        "javascript_files": js_files,
        "manifest_files": manifest_files,
    }
    report.sort_issues()
    report.compute_summary()
    return report
