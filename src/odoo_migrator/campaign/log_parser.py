"""Odoo 19 installation log parser, traceback extractor, and sanitizer (`SAFE-013`)."""

from dataclasses import dataclass, field
import hashlib
from pathlib import Path
import re
from typing import Any


LOADING_MODULE_RE = re.compile(r"odoo\.modules\.loading:\s+Loading module\s+([a-zA-Z0-9_]+)")
FAILED_LOAD_MODULE_RE = re.compile(
    r"(?:Failed to load module|Module\s+([a-zA-Z0-9_]+)\s+failed|while parsing\s+.*/([a-zA-Z0-9_]+)/)"
)
ERROR_LOG_HEADER_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2},\d+\s+\d+\s+(ERROR|CRITICAL)\s+\S+\s+(\S+):\s+(.*)$"
)
LOG_LINE_HEADER_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2},\d+\s+\d+\s+(INFO|WARNING|ERROR|CRITICAL|DEBUG)\s+")
FILE_FRAME_RE = re.compile(r'File "([^"]+)", line (\d+)')
XML_PARSE_PATH_RE = re.compile(r"while parsing\s+([^\s:]+):(\d+)")
EXCEPTION_LINE_RE = re.compile(r"^([A-Za-z0-9_.]+(?:Error|Exception|Warning|Fault)):\s*(.*)$")


@dataclass
class RuntimeFailureEvent:
    """Structured representation of a runtime failure during `odoo-bin -i`."""

    module: str
    exception_type: str
    message: str
    relative_file: str = ""
    line_number: int = 0
    sanitized_traceback: str = ""
    failure_signature: str = ""
    logger_name: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "module": self.module,
            "exception_type": self.exception_type,
            "message": self.message,
            "relative_file": self.relative_file,
            "line_number": self.line_number,
            "sanitized_traceback": self.sanitized_traceback,
            "failure_signature": self.failure_signature,
            "logger_name": self.logger_name,
        }


def sanitize_traceback_text(
    text: str,
    working_addons_dir: str | Path | None = None,
    community_path: str | Path | None = None,
    enterprise_path: str | Path | None = None,
) -> str:
    """Scrub local machine paths, usernames, and disposable DB names per `SAFE-013`."""
    sanitized = text
    replacements: list[tuple[str, str]] = []
    if working_addons_dir:
        replacements.append((str(Path(working_addons_dir).resolve()), "<CUSTOM_ADDONS>"))
    if community_path:
        replacements.append((str(Path(community_path).resolve()), "<ODOO_COMMUNITY>"))
    if enterprise_path:
        replacements.append((str(Path(enterprise_path).resolve()), "<ODOO_ENTERPRISE>"))

    for raw, token in sorted(replacements, key=lambda x: -len(x[0])):
        if raw:
            sanitized = sanitized.replace(raw, token)

    sanitized = re.sub(r"odoorun_camp_[a-z0-9_]+", "<DISPOSABLE_DB>", sanitized)
    sanitized = re.sub(r"/home/[^/\s\"']+", "/home/<USER>", sanitized)
    return sanitized


def compute_failure_signature(
    module: str,
    exception_type: str,
    relative_file: str,
    message: str,
) -> str:
    norm_msg = re.sub(r"0x[0-9a-fA-F]+", "0xADDR", message.strip())
    norm_msg = re.sub(r"line\s+\d+", "line N", norm_msg)
    key = f"{module.strip()}|{exception_type.strip()}|{relative_file.strip()}|{norm_msg}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]


def _extract_relative_addon_location(
    block_text: str,
    working_addons_dir: Path | None,
    custom_modules: set[str],
) -> tuple[str, str, int]:
    """Return `(module, relative_file, line_number)` from traceback frames or XML parse paths."""
    w_resolved = working_addons_dir.resolve() if working_addons_dir and working_addons_dir.exists() else None

    xml_match = XML_PARSE_PATH_RE.search(block_text)
    if xml_match:
        raw_path, line_str = xml_match.group(1), xml_match.group(2)
        p = Path(raw_path)
        if w_resolved and p.is_absolute():
            try:
                rel = p.resolve().relative_to(w_resolved).as_posix()
                mod = rel.split("/")[0]
                return mod, rel, int(line_str)
            except ValueError:
                pass
        parts = Path(raw_path).as_posix().split("/")
        for idx, part in enumerate(parts):
            if part in custom_modules:
                return part, "/".join(parts[idx:]), int(line_str)

    frames = FILE_FRAME_RE.findall(block_text)
    for raw_file, line_str in reversed(frames):
        p = Path(raw_file)
        if w_resolved and p.is_absolute():
            try:
                rel = p.resolve().relative_to(w_resolved).as_posix()
                mod = rel.split("/")[0]
                return mod, rel, int(line_str)
            except ValueError:
                pass
        parts = Path(raw_file).as_posix().split("/")
        for idx, part in enumerate(parts):
            if part in custom_modules:
                return part, "/".join(parts[idx:]), int(line_str)

    return "", "", 0


def parse_odoo_install_log(
    log_path: str | Path,
    custom_modules: set[str] | list[str],
    working_addons_dir: str | Path | None = None,
    community_path: str | Path | None = None,
    enterprise_path: str | Path | None = None,
) -> list[RuntimeFailureEvent]:
    """Parse an Odoo log file into deduplicated `RuntimeFailureEvent` records."""
    path = Path(log_path)
    if not path.is_file():
        return []

    custom_set = set(custom_modules)
    w_dir = Path(working_addons_dir) if working_addons_dir else None
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()

    current_loading_module = ""
    events: list[RuntimeFailureEvent] = []
    seen_signatures: set[str] = set()

    idx = 0
    total = len(lines)
    while idx < total:
        line = lines[idx]
        load_match = LOADING_MODULE_RE.search(line)
        if load_match:
            mod_candidate = load_match.group(1)
            if mod_candidate in custom_set:
                current_loading_module = mod_candidate

        err_match = ERROR_LOG_HEADER_RE.match(line)
        if err_match:
            _, logger_name, first_msg = err_match.groups()
            block_lines = [line]
            idx += 1
            while idx < total:
                next_line = lines[idx]
                if LOG_LINE_HEADER_RE.match(next_line) and not ERROR_LOG_HEADER_RE.match(next_line):
                    break
                if ERROR_LOG_HEADER_RE.match(next_line) and "Traceback (most recent call last)" not in next_line:
                    # Separate error entry unless it's immediately attaching the traceback
                    if any("Traceback" in b for b in block_lines):
                        break
                block_lines.append(next_line)
                idx += 1

            block_text = "\n".join(block_lines)
            frame_mod, rel_file, line_no = _extract_relative_addon_location(block_text, w_dir, custom_set)
            module = frame_mod or current_loading_module
            if not module and len(custom_set) == 1:
                module = next(iter(custom_set))

            exc_type = "OdooRuntimeError"
            exc_msg = first_msg.strip()
            for b_line in reversed(block_lines):
                stripped = b_line.strip()
                m_exc = EXCEPTION_LINE_RE.match(stripped)
                if m_exc:
                    exc_type = m_exc.group(1)
                    exc_msg = m_exc.group(2).strip() or exc_msg
                    break

            sanitized_tb = sanitize_traceback_text(
                block_text,
                working_addons_dir=working_addons_dir,
                community_path=community_path,
                enterprise_path=enterprise_path,
            )
            sig = compute_failure_signature(module or "unknown", exc_type, rel_file, exc_msg)
            if sig not in seen_signatures:
                seen_signatures.add(sig)
                events.append(
                    RuntimeFailureEvent(
                        module=module or "unknown",
                        exception_type=exc_type,
                        message=exc_msg,
                        relative_file=rel_file,
                        line_number=line_no,
                        sanitized_traceback=sanitized_tb,
                        failure_signature=sig,
                        logger_name=logger_name,
                    )
                )
            continue

        idx += 1

    return events


def log_has_module_errors(log_path: str | Path, module_name: str) -> bool:
    """Return True if the log contains any ERROR/CRITICAL event attributed to `module_name`."""
    events = parse_odoo_install_log(log_path, custom_modules={module_name})
    return any(e.module == module_name or e.module == "unknown" for e in events)
