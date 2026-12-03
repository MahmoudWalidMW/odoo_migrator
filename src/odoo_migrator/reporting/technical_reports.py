"""Technical developer reports (Markdown, CSV, HTML) and full report bundle export."""

from __future__ import annotations

import csv
import html
import io
import json
from pathlib import Path
from typing import Any

from .executive_audit import (
    estimate_migration_effort,
    render_executive_html,
)
from odoo_migrator.fixers.atomic import atomic_write_text
from .json_report import assert_safe_write_target


def _finding_module(finding: dict[str, Any]) -> str:
    meta = finding.get("metadata") or {}
    if meta.get("module"):
        return str(meta["module"])
    ctx = finding.get("target_context") or {}
    if ctx.get("source_provider"):
        return str(ctx["source_provider"])
    fp = str(finding.get("file_path") or "")
    parts = [p for p in fp.replace("\\", "/").split("/") if p]
    return parts[0] if parts else "(root)"


def _active_sorted_findings(report_dict: dict[str, Any], *, include_waived: bool = False) -> list[dict[str, Any]]:
    findings = list(report_dict.get("findings") or [])
    if not include_waived:
        findings = [f for f in findings if f.get("status") != "waived"]
    return sorted(
        findings,
        key=lambda f: (
            _finding_module(f),
            str(f.get("file_path") or ""),
            int(f.get("start_line") or 0),
            str(f.get("rule_id") or ""),
            str(f.get("fingerprint") or ""),
        ),
    )


def render_technical_markdown(report_dict: dict[str, Any], *, include_waived: bool = False) -> str:
    """Render a deterministic, developer-oriented Markdown report grouped by module and file."""
    mig = report_dict.get("migration") or {}
    summary = report_dict.get("summary") or {}
    findings = _active_sorted_findings(report_dict, include_waived=include_waived)

    auto_count = sum(1 for f in findings if f.get("fix_policy") == "safe_auto")
    manual_count = len(findings) - auto_count
    blockers = sum(1 for f in findings if f.get("impact") == "blocker")

    lines = [
        f"# Odoo Migrator Technical Report (v{mig.get('from', '?')} -> v{mig.get('to', '?')})",
        "",
        "## Summary",
        "",
        "| Metric | Count |",
        "| --- | ---: |",
        f"| Active Issues | {len(findings)} |",
        f"| Confirmed / Blocker Impact | {blockers} |",
        f"| Safe Auto-Fixable | {auto_count} |",
        f"| Manual Action Required | {manual_count} |",
        f"| Ignored (Baseline) | {int(summary.get('total_waived') or 0)} |",
        "",
    ]

    if not findings:
        lines.append("No active migration issues remaining.")
        return "\n".join(lines) + "\n"

    grouped: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for f in findings:
        mod = _finding_module(f)
        fp = str(f.get("file_path") or "(unknown)")
        grouped.setdefault(mod, {}).setdefault(fp, []).append(f)

    lines.append("## Issues by Module")
    lines.append("")
    for mod in sorted(grouped):
        mod_files = grouped[mod]
        mod_total = sum(len(items) for items in mod_files.values())
        lines.append(f"### `{mod}` ({mod_total})")
        lines.append("")
        for fp in sorted(mod_files):
            lines.append(f"#### `{fp}`")
            lines.append("")
            lines.append("| Line | Priority | Issue | Suggested Fix |")
            lines.append("| ---: | --- | --- | --- |")
            for f in mod_files[fp]:
                ln = int(f.get("start_line") or 0)
                impact = str(f.get("impact") or "compatibility")
                msg = str(f.get("message") or f.get("title") or "").replace("|", "\\|").replace("\n", " ").strip()
                sug = str(f.get("suggestion") or "").replace("|", "\\|").replace("\n", " ").strip()
                lines.append(f"| {ln} | {impact} | {msg} | {sug} |")
            lines.append("")
    return "\n".join(lines)


def render_technical_csv(report_dict: dict[str, Any], *, include_waived: bool = False) -> str:
    """Render issues as a clean, developer-friendly UTF-8 CSV table."""
    findings = _active_sorted_findings(report_dict, include_waived=include_waived)
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([
        "module",
        "file_path",
        "start_line",
        "priority",
        "issue",
        "suggested_fix",
    ])
    for f in findings:
        writer.writerow([
            _finding_module(f),
            str(f.get("file_path") or ""),
            int(f.get("start_line") or 0),
            str(f.get("impact") or "compatibility"),
            str(f.get("message") or f.get("title") or ""),
            str(f.get("suggestion") or ""),
        ])
    return buf.getvalue()


def render_technical_html(report_dict: dict[str, Any], *, include_waived: bool = False) -> str:
    """Render a standalone HTML developer report grouped by module and file."""
    mig = report_dict.get("migration") or {}
    summary = report_dict.get("summary") or {}
    findings = _active_sorted_findings(report_dict, include_waived=include_waived)
    auto_count = sum(1 for f in findings if f.get("fix_policy") == "safe_auto")
    manual_count = len(findings) - auto_count
    blockers = sum(1 for f in findings if f.get("impact") == "blocker")

    rows_html: list[str] = []
    for f in findings:
        impact = str(f.get("impact") or "compatibility")
        badge_cls = "badge-danger" if impact == "blocker" else "badge-warn"
        rows_html.append(
            "<tr>"
            f"<td><code>{html.escape(_finding_module(f))}</code></td>"
            f"<td><code>{html.escape(str(f.get('file_path') or ''))}:{int(f.get('start_line') or 0)}</code></td>"
            f"<td><span class='badge {badge_cls}'>{html.escape(impact)}</span></td>"
            f"<td><strong>{html.escape(str(f.get('message') or f.get('title') or ''))}</strong>"
            f"<div class='fix'>Fix: {html.escape(str(f.get('suggestion') or ''))}</div></td>"
            "</tr>"
        )

    table_block = (
        "<p class='clean'>No active migration issues remaining.</p>"
        if not rows_html
        else (
            "<table><thead><tr><th>Module</th><th>Location</th>"
            "<th>Priority</th><th>Issue &amp; Suggested Fix</th></tr></thead><tbody>"
            + "\n".join(rows_html)
            + "</tbody></table>"
        )
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>Odoo Migrator Technical Report (v{html.escape(str(mig.get('from', '?')))} -&gt; v{html.escape(str(mig.get('to', '?')))}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 28px; color: #161616; background: #fff; }}
  h1 {{ font-size: 22px; margin: 0 0 6px; }}
  .sub {{ color: #525252; font-size: 13px; margin-bottom: 18px; }}
  .kpis {{ display: grid; grid-template-columns: repeat(5, minmax(120px, 1fr)); gap: 10px; margin-bottom: 20px; }}
  .kpi {{ border: 1px solid #e0e0e0; border-radius: 6px; padding: 10px 12px; background: #f8f9fa; }}
  .kpi span {{ display: block; font-size: 11px; color: #525252; text-transform: uppercase; }}
  .kpi strong {{ font-size: 20px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
  th, td {{ border-bottom: 1px solid #e0e0e0; padding: 8px 10px; text-align: left; vertical-align: top; }}
  th {{ background: #f4f4f4; font-weight: 600; }}
  code {{ background: #f4f4f4; padding: 1px 4px; border-radius: 3px; font-size: 12px; }}
  .badge {{ display: inline-block; padding: 2px 6px; border-radius: 4px; font-size: 11px; font-weight: 600; }}
  .badge-danger {{ background: #ffd7d9; color: #750e13; }}
  .badge-warn {{ background: #fcf4d6; color: #684e00; }}
  .badge-auto {{ background: #defbe6; color: #0e6027; }}
  .badge-manual {{ background: #edf5ff; color: #0043ce; }}
  .detail {{ color: #393939; margin-top: 3px; }}
  .fix {{ color: #0043ce; margin-top: 3px; }}
  .clean {{ padding: 16px; background: #defbe6; color: #0e6027; border-radius: 6px; font-weight: 600; }}
</style>
</head>
<body>
  <h1>Odoo Migrator — Technical Issue Report</h1>
  <div class="sub">Migration transition: v{html.escape(str(mig.get('from', '?')))} &rarr; v{html.escape(str(mig.get('to', '?')))}</div>
  <div class="kpis">
    <div class="kpi"><span>Active Issues</span><strong>{len(findings)}</strong></div>
    <div class="kpi"><span>Blockers</span><strong>{blockers}</strong></div>
    <div class="kpi"><span>Safe Auto-Fix</span><strong>{auto_count}</strong></div>
    <div class="kpi"><span>Manual Required</span><strong>{manual_count}</strong></div>
    <div class="kpi"><span>Ignored (Baseline)</span><strong>{int(summary.get('total_waived') or 0)}</strong></div>
  </div>
  {table_block}
</body>
</html>
"""


def export_report_bundle(
    report_dict: dict[str, Any],
    report_dir: Path,
    *,
    brand_name: str = "",
    client_name: str = "",
    project_name: str = "",
    hourly_rate: float = 0.0,
    currency: str = "USD",
) -> dict[str, str]:
    """Write the complete Business + Technical report bundle into `report_dir`."""
    out_dir = Path(report_dir).resolve()
    assert_safe_write_target(out_dir / "report.json")
    out_dir.mkdir(parents=True, exist_ok=True)

    audit = estimate_migration_effort(
        report_dict,
        brand_name=brand_name,
        client_name=client_name,
        project_name=project_name,
        hourly_rate=hourly_rate,
        currency=currency,
    )
    files = {
        "executive_html": (out_dir / "summary_report.html", render_executive_html(audit)),
        "technical_markdown": (out_dir / "technical_report.md", render_technical_markdown(report_dict)),
        "technical_html": (out_dir / "technical_report.html", render_technical_html(report_dict)),
        "technical_csv": (out_dir / "technical_issues.csv", render_technical_csv(report_dict)),
        "json": (out_dir / "report.json", json.dumps(report_dict, indent=2) + "\n"),
    }
    written: dict[str, str] = {}
    for key, (target, content) in files.items():
        assert_safe_write_target(target)
        atomic_write_text(target, content)
        written[key] = str(target)
    return written
