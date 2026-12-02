"""Executive audit effort estimation, commercial quoting, HTML/PDF, and Excel SpreadsheetML exporters."""

from datetime import datetime, timezone
import html
import math
import re
from typing import Any


def _finding_module(f: dict[str, Any]) -> str:
    meta = f.get("metadata") or {}
    if meta.get("module"):
        return str(meta["module"])
    tc = f.get("target_context") or {}
    if tc.get("source_provider"):
        return str(tc["source_provider"])
    fp = str(f.get("file_path") or "").replace("\\", "/").lstrip("/")
    return fp.split("/", 1)[0] if "/" in fp else (fp or "root")


def _rule_prefix_hours(rule_id: str, impact: str) -> tuple[float, float]:
    """Return (first_occurrence_hours, repeat_occurrence_hours) for a manual finding."""
    rid = rule_id.upper()
    imp = impact.lower()
    if rid.startswith("JS"):
        first = 2.0 if imp in ("blocker", "security") else 1.25
        return first, 0.4
    if rid.startswith("PY"):
        if imp in ("blocker", "security"):
            first = 1.5
        elif imp == "deprecation":
            first = 0.5
        else:
            first = 1.0
        return first, 0.35
    if rid.startswith(("XML", "CSV")):
        return 0.75, 0.25
    if rid.startswith("SCSS"):
        return 0.75, 0.2
    if rid.startswith("MAN"):
        return 0.5, 0.15
    return 1.0, 0.3


def _risk_level(manual_blockers: int, manual_count: int) -> str:
    if manual_blockers >= 3:
        return "critical"
    if manual_blockers >= 1:
        return "high"
    if manual_count > 0:
        return "medium"
    return "low"


def _risk_rank(level: str) -> int:
    return {"low": 0, "medium": 1, "high": 2, "critical": 3}.get(level, 0)


def estimate_migration_effort(
    report_dict: dict[str, Any],
    *,
    brand_name: str = "",
    client_name: str = "",
    project_name: str = "",
    hourly_rate: float = 0.0,
    currency: str = "USD",
) -> dict[str, Any]:
    """Compute per-module deterministic effort estimation and optional commercial quote."""
    raw_findings = list(report_dict.get("findings") or [])
    active_findings = [f for f in raw_findings if f.get("status") != "waived"]
    try:
        raw_rate = float(hourly_rate or 0.0)
    except (TypeError, ValueError):
        raw_rate = 0.0
    rate = raw_rate if (math.isfinite(raw_rate) and raw_rate > 0.0) else 0.0
    curr = re.sub(r"[^A-Z0-9$€£¥]", "", (currency or "USD").strip().upper())[:6] or "USD"

    by_module: dict[str, list[dict[str, Any]]] = {}
    for f in active_findings:
        by_module.setdefault(_finding_module(f), []).append(f)

    module_rows: list[dict[str, Any]] = []
    total_auto = 0
    total_manual = 0
    total_blockers = 0
    total_hours_saved = 0.0
    total_expected_hours = 0.0
    total_min_hours = 0.0
    total_max_hours = 0.0
    top_blockers: list[dict[str, Any]] = []

    for mod_name, items in by_module.items():
        auto_items = [
            f
            for f in items
            if f.get("fix_policy") == "safe_auto" and f.get("fix_risk", "mechanical") == "mechanical"
        ]
        manual_items = [
            f
            for f in items
            if not (f.get("fix_policy") == "safe_auto" and f.get("fix_risk", "mechanical") == "mechanical")
        ]
        manual_blockers = [
            f for f in manual_items if str(f.get("impact") or "").lower() in ("blocker", "security")
        ]
        confirmed_blockers = [
            f
            for f in items
            if str(f.get("impact") or "").lower() == "blocker"
            and str(f.get("confidence") or "").lower() == "confirmed"
        ]

        # Deterministic safe fixes require minimal verification vs full manual effort.
        auto_review_hours = min(1.5, len(auto_items) * 0.05)
        manual_equiv_hours = len(auto_items) * 0.25
        hours_saved = max(0.0, round(manual_equiv_hours - auto_review_hours, 2))

        manual_work_hours = 0.0
        seen_rules: set[str] = set()
        for f in sorted(manual_items, key=lambda x: (str(x.get("rule_id") or ""), int(x.get("start_line") or 0))):
            rid = str(f.get("rule_id") or "")
            imp = str(f.get("impact") or "behavior")
            first_h, repeat_h = _rule_prefix_hours(rid, imp)
            if rid not in seen_rules:
                seen_rules.add(rid)
                manual_work_hours += first_h
            else:
                manual_work_hours += repeat_h

        qa_buffer = max(0.5 if manual_items else 0.0, (auto_review_hours + manual_work_hours) * 0.2)
        expected_h = max(0.1, round(auto_review_hours + manual_work_hours + qa_buffer, 1)) if items else 0.0
        min_h = round(expected_h * 0.8, 1)
        max_h = round(expected_h * 1.3, 1)
        risk = _risk_level(len(manual_blockers), len(manual_items))

        row: dict[str, Any] = {
            "module": mod_name,
            "risk_level": risk,
            "total_findings": len(items),
            "auto_fixable_count": len(auto_items),
            "manual_count": len(manual_items),
            "manual_blockers_count": len(manual_blockers),
            "manual_other_count": len(manual_items) - len(manual_blockers),
            "confirmed_blockers_count": len(confirmed_blockers),
            "hours_saved": hours_saved,
            "min_hours": min_h,
            "expected_hours": expected_h,
            "max_hours": max_h,
            "estimated_cost": round(expected_h * rate, 2) if rate > 0 else None,
        }
        module_rows.append(row)

        total_auto += len(auto_items)
        total_manual += len(manual_items)
        total_blockers += len(confirmed_blockers)
        total_hours_saved += hours_saved
        total_expected_hours += expected_h
        total_min_hours += min_h
        total_max_hours += max_h

        for blk in manual_blockers:
            top_blockers.append({
                "module": mod_name,
                "rule_id": blk.get("rule_id") or "",
                "impact": blk.get("impact") or "",
                "confidence": blk.get("confidence") or "",
                "file_path": blk.get("file_path") or "",
                "start_line": blk.get("start_line") or 1,
                "message": blk.get("message") or blk.get("title") or "",
                "suggestion": blk.get("suggestion") or "",
            })

    module_rows.sort(key=lambda r: (-r["expected_hours"], -r["manual_blockers_count"], r["module"]))
    top_blockers.sort(key=lambda b: (0 if b["confidence"] == "confirmed" else 1, b["module"], b["file_path"], int(b["start_line"])))
    top_blockers = top_blockers[:15]

    total_active = len(active_findings)
    auto_pct = round((total_auto / total_active) * 100.0, 1) if total_active else 100.0
    overall_risk = "low"
    for r in module_rows:
        if _risk_rank(r["risk_level"]) > _risk_rank(overall_risk):
            overall_risk = r["risk_level"]

    min_total = round(total_min_hours, 1)
    exp_total = round(total_expected_hours, 1)
    max_total = round(total_max_hours, 1)

    mig = report_dict.get("migration") or {}
    mig_from = mig.get("from")
    mig_to = mig.get("to")
    return {
        "project_name": project_name or "Odoo Custom Addons",
        "brand_name": brand_name.strip(),
        "client_name": client_name.strip(),
        "migration": {
            "from": mig_from,
            "to": mig_to,
        },
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "currency": curr,
        "hourly_rate": rate,
        "kpis": {
            "total_modules": len(module_rows),
            "total_active_findings": total_active,
            "total_waived_findings": len(raw_findings) - total_active,
            "safe_auto_count": total_auto,
            "manual_count": total_manual,
            "confirmed_blockers": total_blockers,
            "automation_coverage_pct": auto_pct,
            "hours_saved_by_automation": round(total_hours_saved, 1),
            "min_hours": min_total,
            "expected_hours": exp_total,
            "max_hours": max_total,
            "min_cost": round(min_total * rate, 2) if rate > 0 else None,
            "expected_cost": round(exp_total * rate, 2) if rate > 0 else None,
            "max_cost": round(max_total * rate, 2) if rate > 0 else None,
            "overall_risk": overall_risk,
        },
        "modules": module_rows,
        "top_blockers": top_blockers,
    }


def _fmt_money(amount: float | None, currency: str) -> str:
    if amount is None:
        return "—"
    return f"{currency} {amount:,.2f}"


def _fmt_transition(mig: dict[str, Any]) -> str:
    f_ver = mig.get("from")
    t_ver = mig.get("to")
    if f_ver is not None and t_ver is not None:
        return f"Odoo v{f_ver} → Odoo v{t_ver}"
    return "Odoo Upgrade"


def render_executive_html(audit: dict[str, Any]) -> str:
    """Render a print/PDF-ready HTML5 Business Migration Summary report."""
    esc = html.escape
    kpis = audit["kpis"]
    mig = audit["migration"]
    transition_label = _fmt_transition(mig)
    brand = audit.get("brand_name") or "Odoo Migrator"
    proj = audit.get("project_name") or "Custom Addons"

    mod_rows_html = []
    for row in audit.get("modules", []):
        risk = str(row["risk_level"]).upper()
        badge_cls = f"risk-{esc(row['risk_level'])}"
        mod_rows_html.append(
            "<tr>"
            f"<td><code>{esc(str(row['module']))}</code></td>"
            f"<td><span class='badge {badge_cls}'>{esc(risk)}</span></td>"
            f"<td class='num'>{row['total_findings']}</td>"
            f"<td class='num'>{row['auto_fixable_count']}</td>"
            f"<td class='num'>{row['manual_blockers_count']}</td>"
            f"<td class='num'>{row['manual_other_count']}</td>"
            "</tr>"
        )
    if not mod_rows_html:
        mod_rows_html.append("<tr><td colspan='6' class='empty'>No active migration issues detected.</td></tr>")

    blocker_rows_html = []
    for b in audit.get("top_blockers", []):
        loc = f"{b['file_path']}:{b['start_line']}"
        blocker_rows_html.append(
            "<tr>"
            f"<td><code>{esc(str(b['module']))}</code></td>"
            f"<td><code>{esc(loc)}</code></td>"
            f"<td>{esc(str(b['message']))}</td>"
            "</tr>"
        )
    if not blocker_rows_html:
        blocker_rows_html.append("<tr><td colspan='3' class='empty'>No manual blocker issues.</td></tr>")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>{esc(brand)} — {esc(proj)} ({esc(transition_label)})</title>
<style>
  @page {{ size: A4; margin: 0; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #161616; background: #ffffff; margin: 0; padding: 24px; line-height: 1.45; }}
  .toolbar {{ display: flex; justify-content: flex-end; gap: 8px; margin-bottom: 16px; }}
  .btn-print {{ background: #161616; color: #fff; border: 0; padding: 8px 16px; font-size: 13px; font-weight: 600; cursor: pointer; border-radius: 4px; }}
  .header {{ border-bottom: 1px solid #e0e0e0; padding-bottom: 14px; margin-bottom: 18px; display: flex; justify-content: space-between; gap: 16px; flex-wrap: wrap; }}
  .brand {{ font-size: 20px; font-weight: 700; color: #161616; margin: 0; }}
  .sub {{ font-size: 13px; color: #525252; margin-top: 4px; }}
  .meta {{ text-align: right; font-size: 12px; color: #525252; }}
  .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin-bottom: 20px; }}
  .kpi {{ border: 1px solid #e0e0e0; border-radius: 6px; padding: 12px; background: #f9fafb; }}
  .kpi-label {{ display: block; font-size: 11px; text-transform: uppercase; color: #525252; letter-spacing: .04em; }}
  .kpi-value {{ display: block; font-size: 20px; font-weight: 700; margin: 4px 0; }}
  .kpi-sub {{ display: block; font-size: 11px; color: #525252; }}
  .note {{ background: #f4f4f4; border: 1px solid #e0e0e0; border-radius: 6px; padding: 10px 12px; font-size: 12px; color: #393939; margin-bottom: 18px; }}
  h2 {{ font-size: 15px; margin: 20px 0 8px; color: #161616; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12px; margin-bottom: 16px; }}
  th, td {{ border: 1px solid #e0e0e0; padding: 7px 8px; text-align: left; vertical-align: top; }}
  th {{ background: #f4f4f4; font-weight: 600; }}
  .num {{ text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .empty {{ text-align: center; color: #6f6f6f; padding: 16px; }}
  code {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px; }}
  .badge {{ display: inline-block; padding: 2px 7px; font-size: 10px; font-weight: 700; border-radius: 3px; }}
  .risk-low {{ background: #defbe6; color: #0e6027; }}
  .risk-medium {{ background: #fff1cc; color: #8e5700; }}
  .risk-high {{ background: #ffd7d9; color: #a2191f; }}
  .risk-critical {{ background: #a2191f; color: #ffffff; }}
  @media print {{
    body {{ padding: 14mm; }}
    .no-print {{ display: none !important; }}
  }}
</style>
</head>
<body>
  <div class="toolbar no-print">
    <button class="btn-print" onclick="window.print()">Print / Save as PDF</button>
  </div>
  <div class="header">
    <div>
      <h1 class="brand">{esc(proj)}</h1>
      <div class="sub">Migration Summary Report · {esc(brand)}</div>
    </div>
    <div class="meta">
      <div><strong>Transition:</strong> {esc(transition_label)}</div>
      <div><strong>Generated:</strong> {esc(str(audit['generated_at']))}</div>
    </div>
  </div>
  <div class="kpis">
    <div class="kpi">
      <span class="kpi-label">Modules / Issues</span>
      <strong class="kpi-value">{kpis['total_modules']} / {kpis['total_active_findings']}</strong>
      <span class="kpi-sub">Confirmed blockers: {kpis['confirmed_blockers']}</span>
    </div>
    <div class="kpi">
      <span class="kpi-label">Automation Coverage</span>
      <strong class="kpi-value">{kpis['automation_coverage_pct']}%</strong>
      <span class="kpi-sub">{kpis['safe_auto_count']} automatic fixes ready</span>
    </div>
    <div class="kpi">
      <span class="kpi-label">Manual Review Needed</span>
      <strong class="kpi-value">{kpis['manual_count']}</strong>
      <span class="kpi-sub">Overall risk: {esc(str(kpis['overall_risk']).upper())}</span>
    </div>
  </div>
  <div class="note">
    Automatic fixes apply mechanically with AST/XML verification. Remaining manual issues are summarized below by module and priority.
  </div>
  <h2>Module Risk &amp; Issue Breakdown</h2>
  <table>
    <thead>
      <tr>
        <th>Module</th><th>Risk</th><th class='num'>Issues</th><th class='num'>Auto-Fix</th>
        <th class='num'>Manual Blockers</th><th class='num'>Manual Other</th>
      </tr>
    </thead>
    <tbody>
      {"".join(mod_rows_html)}
    </tbody>
  </table>
  <h2>Top Priority Manual Issues</h2>
  <table>
    <thead>
      <tr><th>Module</th><th>Location</th><th>Issue Summary</th></tr>
    </thead>
    <tbody>
      {"".join(blocker_rows_html)}
    </tbody>
  </table>
</body>
</html>
"""
