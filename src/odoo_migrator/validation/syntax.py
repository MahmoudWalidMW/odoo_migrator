"""Read-only syntax validators for Python, XML, and Manifest files."""

import ast
import hashlib
from pathlib import Path
import py_compile
import tempfile

import libcst
from lxml import etree

from odoo_migrator.discovery.addons import DiscoveredModule
from odoo_migrator.discovery.manifests import parse_manifest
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


def validate_module_syntax(
    module: DiscoveredModule,
    temp_dir: Path | str | None = None,
) -> list[ValidationIssue]:
    """Validate all Python, XML, and Manifest files within a discovered module."""
    issues: list[ValidationIssue] = []

    # 1. Manifest
    manifest_rel = f"{module.name}/__manifest__.py"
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
    manifest_files = len(modules)

    for mod in sorted(modules, key=lambda m: m.name):
        for f in mod.path.rglob("*"):
            if f.is_file():
                total_files += 1
                if f.suffix == ".py":
                    py_files += 1
                elif f.suffix == ".xml":
                    xml_files += 1

        mod_issues = validate_module_syntax(mod, temp_dir=temp_dir)
        for issue in mod_issues:
            report.add_issue(issue)

    report.summary = {
        "modules_checked": len(modules),
        "total_files_checked": total_files,
        "python_files": py_files,
        "xml_files": xml_files,
        "manifest_files": manifest_files,
    }
    report.sort_issues()
    report.compute_summary()
    return report
