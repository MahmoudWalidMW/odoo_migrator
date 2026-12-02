"""Atomic filesystem operations and postcondition validators."""

import ast
import os
from pathlib import Path
import tempfile
from typing import Any
import libcst as cst
from lxml import etree


def atomic_write_text(file_path: str | Path, content: str, encoding: str = "utf-8") -> None:
    """
    Write content to a temporary file in the same directory and atomically replace destination.
    Preserves original file permissions where possible.
    Never leaves the target file partially written or corrupt on failure.
    """
    path = Path(file_path).resolve()
    dir_path = path.parent
    dir_path.mkdir(parents=True, exist_ok=True)

    # Preserve file permissions if existing
    original_mode = None
    if path.exists():
        try:
            original_mode = path.stat().st_mode
        except OSError:
            pass

    prefix = f".tmp_{path.name}_"
    tmp_file = tempfile.NamedTemporaryFile(
        mode="w",
        encoding=encoding,
        dir=dir_path,
        prefix=prefix,
        delete=False,
    )
    tmp_path = Path(tmp_file.name)

    try:
        tmp_file.write(content)
        tmp_file.flush()
        os.fsync(tmp_file.fileno())
        tmp_file.close()

        if original_mode is not None:
            try:
                os.chmod(tmp_path, original_mode)
            except OSError:
                pass

        # Atomic replacement on POSIX
        os.replace(tmp_path, path)
    except Exception as e:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise OSError(f"Atomic write to '{path}' failed: {e}") from e


def validate_xml_postconditions(
    candidate_content: str,
    original_content: str,
    file_path: str,
) -> tuple[bool, str]:
    """
    Validate that:
    1. Candidate content is valid strict XML (recover=False).
    2. Rescanning candidate content produces no new XML parsing diagnostics.
    """
    try:
        parser = etree.XMLParser(recover=False, remove_blank_text=False)
        etree.fromstring(candidate_content.encode("utf-8"), parser=parser)
    except Exception as e:
        return False, f"Postvalidation failed: transformed content is not valid XML ({e})"

    return True, ""


def validate_python_postconditions(
    candidate_content: str,
    original_content: str,
    file_path: str,
) -> tuple[bool, str]:
    """
    Validate that candidate Python content parses cleanly with both standard ast and LibCST.
    """
    try:
        ast.parse(candidate_content, filename=file_path)
    except Exception as e:
        return False, f"Postvalidation failed: transformed content is not valid Python AST ({e})"

    try:
        cst.parse_module(candidate_content)
    except Exception as e:
        return False, f"Postvalidation failed: transformed content failed LibCST parse ({e})"

    return True, ""


def validate_manifest_postconditions(
    candidate_content: str,
    original_content: str,
    file_path: str,
) -> tuple[bool, str]:
    """
    Validate that candidate __manifest__.py content is valid Python and evaluates to a dictionary.
    """
    try:
        tree = ast.parse(candidate_content, filename=file_path)
        val = ast.literal_eval(candidate_content)
        if not isinstance(val, dict):
            return False, "Postvalidation failed: manifest does not evaluate to a dict"
        _ = tree
    except Exception as e:
        return False, f"Postvalidation failed: transformed manifest is invalid ({e})"

    return True, ""


def validate_javascript_postconditions(
    candidate_content: str,
    original_content: str,
    file_path: str,
) -> tuple[bool, str]:
    """Validate candidate JavaScript content is non-empty and basic invariants hold."""
    if not candidate_content.strip():
        return False, "Postvalidation failed: transformed JavaScript content is empty"
    return True, ""


def validate_postconditions_for_file(
    candidate_content: str,
    original_content: str,
    file_path: str,
) -> tuple[bool, str]:
    """Dispatch postcondition validation based on target file type."""
    name = Path(file_path).name
    if name in ("__manifest__.py", "__openerp__.py"):
        return validate_manifest_postconditions(candidate_content, original_content, file_path)
    if file_path.endswith(".py"):
        return validate_python_postconditions(candidate_content, original_content, file_path)
    if file_path.endswith((".js", ".ts", ".scss", ".css")):
        return validate_javascript_postconditions(candidate_content, original_content, file_path)
    if file_path.endswith(".csv"):
        import csv

        rows = list(csv.reader(candidate_content.splitlines()))
        if not rows or not rows[0]:
            return False, "Postvalidation failed: transformed CSV is empty or has no header."
        return True, "Postvalidation succeeded (CSV parsed)."
    return validate_xml_postconditions(candidate_content, original_content, file_path)
