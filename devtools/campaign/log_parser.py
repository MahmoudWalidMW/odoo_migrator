"""Odoo installation & test runner log parser, traceback extractor, and sanitizer (`SAFE-013`)."""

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

# Odoo test runner log patterns (v17, v18, v19)
ADDON_TEST_LOGGER_RE = re.compile(r"^odoo\.(?:addons|upgrade)\.([a-zA-Z0-9_]+)\.")
STARTING_TEST_RE = re.compile(
    r"odoo\.(?:addons|upgrade)\.([a-zA-Z0-9_]+)\.[^\s:]+:\s+Starting\s+([^\s]+(?:\s+\[.*?\])?)\s+\.\.\."
)
SKIPPED_TEST_RE = re.compile(
    r"odoo\.(?:addons|upgrade)\.([a-zA-Z0-9_]+)\.[^\s:]+:\s+skipped\s+([^\s:]+)\s*:\s*(.*)$"
)
TEST_FAIL_HEADER_RE = re.compile(
    r"odoo\.(?:addons|upgrade)\.([a-zA-Z0-9_]+)\.[^\s:]+:\s+(FAIL|ERROR):\s+([^\s]+)"
)
STATS_LINE_RE = re.compile(
    r"odoo\.tests\.stats:\s+([a-zA-Z0-9_]+):\s+(\d+)\s+tests\s+([0-9.]+)s\s+(\d+)\s+queries"
)
STARTING_POST_TESTS_RE = re.compile(r"(?:odoo\.service\.server:\s+Starting post tests|Starting post_install tests)")
POST_TESTS_SUMMARY_RE = re.compile(r"odoo\.service\.server:\s+(\d+)\s+post-tests\s+in\s+([0-9.]+)s")
RESULT_SUMMARY_RE = re.compile(r"(\d+)\s+failed,\s+(\d+)\s+error\(s\)\s+of\s+(\d+)\s+tests")
AT_LEAST_ONE_TEST_FAILED_RE = re.compile(r"At least one test failed when loading the modules\.")


@dataclass
class RuntimeFailureEvent:
    """Structured representation of a runtime or module-test failure during `odoo-bin -i`."""

    module: str
    exception_type: str
    message: str
    relative_file: str = ""
    line_number: int = 0
    sanitized_traceback: str = ""
    failure_signature: str = ""
    logger_name: str = ""
    phase: str = "install"
    test_case: str = ""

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
            "phase": self.phase,
            "test_case": self.test_case,
        }


@dataclass
class ModuleTestExecutionRecord:
    """Per-module Odoo test execution statistics extracted from the test runner log."""

    module: str
    tests_run: int = 0
    at_install_run: int = 0
    post_install_run: int = 0
    failures: int = 0
    errors: int = 0
    skipped: int = 0
    failed_tests: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "module": self.module,
            "tests_run": self.tests_run,
            "at_install_run": self.at_install_run,
            "post_install_run": self.post_install_run,
            "failures": self.failures,
            "errors": self.errors,
            "skipped": self.skipped,
            "failed_tests": list(self.failed_tests),
        }


@dataclass
class OdooTestLogSummary:
    """Complete summary of an Odoo `--test-enable` run across custom modules."""

    total_tests_run: int = 0
    total_failures: int = 0
    total_errors: int = 0
    total_skipped: int = 0
    at_install_tests_run: int = 0
    post_install_tests_run: int = 0
    post_tests_phase_reached: bool = False
    runner_reported_failure: bool = False
    per_module: dict[str, ModuleTestExecutionRecord] = field(default_factory=dict)
    failure_events: list[RuntimeFailureEvent] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_tests_run": self.total_tests_run,
            "total_failures": self.total_failures,
            "total_errors": self.total_errors,
            "total_skipped": self.total_skipped,
            "at_install_tests_run": self.at_install_tests_run,
            "post_install_tests_run": self.post_install_tests_run,
            "post_tests_phase_reached": self.post_tests_phase_reached,
            "runner_reported_failure": self.runner_reported_failure,
            "per_module": {k: v.to_dict() for k, v in sorted(self.per_module.items())},
            "failure_events": [e.to_dict() for e in self.failure_events],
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

    sanitized = re.sub(r"(?:odoorun|omig)_camp_[a-z0-9_]+", "<DISPOSABLE_DB>", sanitized)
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
    in_post_tests = False
    events: list[RuntimeFailureEvent] = []
    seen_signatures: set[str] = set()

    idx = 0
    total = len(lines)
    while idx < total:
        line = lines[idx]
        if STARTING_POST_TESTS_RE.search(line):
            in_post_tests = True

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
                    if any("Traceback" in b for b in block_lines):
                        break
                block_lines.append(next_line)
                idx += 1

            block_text = "\n".join(block_lines)
            frame_mod, rel_file, line_no = _extract_relative_addon_location(block_text, w_dir, custom_set)

            logger_mod = ""
            m_logger = ADDON_TEST_LOGGER_RE.match(logger_name)
            if m_logger and m_logger.group(1) in custom_set:
                logger_mod = m_logger.group(1)

            module = frame_mod or logger_mod or current_loading_module
            if not module and len(custom_set) == 1:
                module = next(iter(custom_set))

            test_case = ""
            phase = "post_install" if in_post_tests else "install"
            m_tf = TEST_FAIL_HEADER_RE.search(line)
            if m_tf:
                test_case = m_tf.group(3)
                phase = "post_install" if in_post_tests else "at_install"
            elif ".tests." in logger_name:
                phase = "post_install" if in_post_tests else "at_install"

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
                        phase=phase,
                        test_case=test_case,
                    )
                )
            continue

        idx += 1

    return events


def parse_odoo_test_log(
    log_path: str | Path,
    custom_modules: set[str] | list[str],
    working_addons_dir: str | Path | None = None,
    community_path: str | Path | None = None,
    enterprise_path: str | Path | None = None,
) -> OdooTestLogSummary:
    """Parse an Odoo `--test-enable` log for test counts, failures, errors, and per-module stats."""
    custom_list = sorted(set(custom_modules))
    custom_set = set(custom_list)
    summary = OdooTestLogSummary(
        per_module={m: ModuleTestExecutionRecord(module=m) for m in custom_list},
    )

    path = Path(log_path)
    if not path.is_file():
        return summary

    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    in_post_tests = False
    stats_counts: dict[str, int] = {}

    for line in lines:
        if STARTING_POST_TESTS_RE.search(line):
            in_post_tests = True
            summary.post_tests_phase_reached = True

        if AT_LEAST_ONE_TEST_FAILED_RE.search(line):
            summary.runner_reported_failure = True

        m_start = STARTING_TEST_RE.search(line)
        if m_start:
            mod, _ = m_start.group(1), m_start.group(2)
            if mod in custom_set:
                rec = summary.per_module[mod]
                rec.tests_run += 1
                if in_post_tests:
                    rec.post_install_run += 1
                else:
                    rec.at_install_run += 1
            continue

        m_skip = SKIPPED_TEST_RE.search(line)
        if m_skip:
            mod = m_skip.group(1)
            if mod in custom_set:
                summary.per_module[mod].skipped += 1
            continue

        m_fail = TEST_FAIL_HEADER_RE.search(line)
        if m_fail:
            mod, kind, tcase = m_fail.group(1), m_fail.group(2), m_fail.group(3)
            if mod not in summary.per_module:
                summary.per_module[mod] = ModuleTestExecutionRecord(module=mod)
            rec = summary.per_module[mod]
            phase_label = "post_install" if in_post_tests else "at_install"
            if kind == "FAIL":
                rec.failures += 1
            else:
                rec.errors += 1
            rec.failed_tests.append(f"{tcase} ({phase_label})")
            summary.runner_reported_failure = True
            continue

        m_stats = STATS_LINE_RE.search(line)
        if m_stats:
            mod, count_str = m_stats.group(1), m_stats.group(2)
            if mod in custom_set:
                stats_counts[mod] = int(count_str)
            continue

        m_res = RESULT_SUMMARY_RE.search(line)
        if m_res:
            f_cnt, e_cnt, _ = int(m_res.group(1)), int(m_res.group(2)), int(m_res.group(3))
            if f_cnt > 0 or e_cnt > 0:
                summary.runner_reported_failure = True

    # Reconcile `Starting ...` counts with `odoo.tests.stats` counts if `odoo.tests.stats` reported higher
    for mod, stat_cnt in stats_counts.items():
        rec = summary.per_module[mod]
        if stat_cnt > rec.tests_run:
            diff = stat_cnt - rec.tests_run
            rec.tests_run = stat_cnt
            if summary.post_tests_phase_reached:
                rec.post_install_run += diff
            else:
                rec.at_install_run += diff

    summary.failure_events = parse_odoo_install_log(
        log_path=log_path,
        custom_modules=custom_set,
        working_addons_dir=working_addons_dir,
        community_path=community_path,
        enterprise_path=enterprise_path,
    )

    # Also attribute any uncaught RuntimeFailureEvent during test run to its module's error count if not already counted
    for ev in summary.failure_events:
        if ev.module in summary.per_module:
            rec = summary.per_module[ev.module]
            if rec.failures == 0 and rec.errors == 0:
                rec.errors += 1
                label = ev.test_case or ev.exception_type
                rec.failed_tests.append(f"{label} ({ev.phase})")
                summary.runner_reported_failure = True

    summary.total_tests_run = sum(r.tests_run for r in summary.per_module.values())
    summary.at_install_tests_run = sum(r.at_install_run for r in summary.per_module.values())
    summary.post_install_tests_run = sum(r.post_install_run for r in summary.per_module.values())
    summary.total_failures = sum(r.failures for r in summary.per_module.values())
    summary.total_errors = sum(r.errors for r in summary.per_module.values())
    summary.total_skipped = sum(r.skipped for r in summary.per_module.values())

    return summary


def log_has_module_errors(log_path: str | Path, module_name: str) -> bool:
    """Return True if the log contains any ERROR/CRITICAL event attributed to `module_name`."""
    events = parse_odoo_install_log(log_path, custom_modules={module_name})
    return any(e.module == module_name or e.module == "unknown" for e in events)
