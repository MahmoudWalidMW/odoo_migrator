"""Atomic filesystem operations and postcondition validators."""

import os
from pathlib import Path
import tempfile
from typing import Any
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
