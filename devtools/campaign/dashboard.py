"""Development-only read-only local web dashboard for Autonomous Migration Campaigns.

INTERNAL DEVELOPMENT TOOL ONLY — never packaged or exposed in the commercial product.
"""

import json
from pathlib import Path
import re
import threading
from typing import Any
from urllib.parse import urlsplit
import webbrowser

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse

from .config import DEFAULT_CAMPAIGNS_ROOT
from .governor import CampaignGovernor, CampaignState
from .reporting import build_campaign_final_report, write_campaign_reports


CAMPAIGN_ID_SAFE_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


def _resolve_safe_campaign_dir(campaigns_root: Path, campaign_id: str) -> Path:
    """Resolve `<campaigns_root>/<campaign_id>` with strict path-traversal protection."""
    if not campaign_id or not CAMPAIGN_ID_SAFE_RE.fullmatch(campaign_id) or ".." in campaign_id:
        raise HTTPException(status_code=400, detail="Invalid campaign ID.")
    root_resolved = campaigns_root.resolve()
    candidate = (root_resolved / campaign_id).resolve()
    if candidate == root_resolved or not candidate.is_relative_to(root_resolved):
        raise HTTPException(status_code=400, detail="Path traversal rejected.")
    if not candidate.is_dir():
        raise HTTPException(status_code=404, detail=f"Campaign '{campaign_id}' not found.")
    return candidate


def load_campaign_dashboard_detail(campaign_dir: Path) -> dict[str, Any]:
    """Reconstruct complete campaign detail from `campaign_state.json` (or `campaign_report.json`)."""
    state_file = campaign_dir / "campaign_state.json"
    report_file = campaign_dir / "campaign_report.json"

    if state_file.is_file():
        raw_state = json.loads(state_file.read_text(encoding="utf-8"))
        state = CampaignState.from_dict(raw_state)
        return build_campaign_final_report(state)

    if report_file.is_file():
        return json.loads(report_file.read_text(encoding="utf-8"))

    raise FileNotFoundError(f"No campaign state or report found in {campaign_dir.name}")


def summarize_campaign_for_overview(detail: dict[str, Any]) -> dict[str, Any]:
    """Extract overview row metrics from a full campaign detail payload."""
    mig = detail.get("migration", {})
    tsum = detail.get("module_test_summary", {})
    ehist = detail.get("error_history", {})
    merge_eval = detail.get("merge_evaluation", {})
    return {
        "campaign_id": detail.get("campaign_id", ""),
        "project_identifier": detail.get("project_identifier", ""),
        "from_version": mig.get("from_version", 16),
        "to_version": mig.get("to_version", 19),
        "rule_coverage": mig.get("rule_coverage", ""),
        "created_at": detail.get("created_at", ""),
        "updated_at": detail.get("updated_at", ""),
        "status": detail.get("status", ""),
        "stopping_reason": detail.get("stopping_reason", ""),
        "iterations_completed": int(detail.get("iterations_completed", 0)),
        "installed_modules_count": int(detail.get("installed_modules_count", 0)),
        "failed_modules_count": int(detail.get("failed_modules_count", 0)),
        "total_modules_count": int(detail.get("total_modules_count", 0)),
        "total_tests_run": int(tsum.get("total_tests_run", 0)),
        "total_test_failures": int(tsum.get("total_test_failures", 0)),
        "total_test_errors": int(tsum.get("total_test_errors", 0)),
        "unique_issues_count": int(ehist.get("unique_issues_count", 0)),
        "unresolved_issues_count": int(ehist.get("unresolved_issues_count", 0)),
        "verified_resolved_issues_count": int(ehist.get("verified_resolved_issues_count", 0)),
        "total_occurrences_count": int(ehist.get("total_occurrences_count", 0)),
        "new_rules_count": len(detail.get("new_rules_created", [])),
        "modified_rules_count": len(detail.get("existing_rules_modified", [])),
        "safe_auto_fixes_count": len(detail.get("safe_auto_fixes_applied", [])),
        "manual_findings_count": len(detail.get("manual_findings_detected", [])),
        "manual_interventions_count": len(detail.get("controlled_manual_interventions", [])),
        "branch_name": detail.get("branch_name", ""),
        "head_commit": detail.get("head_commit", ""),
        "pr_url": detail.get("pr_url", ""),
        "ready_for_merge": bool(merge_eval.get("ready_for_merge", False)),
        "ready_for_merge_label": merge_eval.get("ready_for_merge_label", "NO"),
    }


def create_campaign_dashboard_app(
    campaigns_root: str | Path = DEFAULT_CAMPAIGNS_ROOT,
) -> FastAPI:
    """Create the read-only FastAPI application for the Development Campaign Dashboard."""
    root_dir = Path(campaigns_root).resolve()
    static_index = Path(__file__).resolve().parent / "dashboard_static" / "index.html"

    app = FastAPI(
        title="Odoo Migrator DevTools — Campaign Dashboard",
        version="dev",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.campaigns_root = root_dir

    @app.middleware("http")
    async def localhost_read_only_guard(request: Request, call_next):
        hostname = urlsplit("//" + request.headers.get("host", "")).hostname
        if hostname not in ("localhost", "127.0.0.1", "testserver"):
            return JSONResponse({"detail": "Localhost access only"}, status_code=403)
        if request.method not in ("GET", "HEAD"):
            return JSONResponse(
                {"detail": "Campaign dashboard is read-only; campaigns are executed via AI Agent CLI."},
                status_code=405,
            )
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/", response_class=HTMLResponse)
    async def serve_dashboard_ui():
        if not static_index.is_file():
            raise HTTPException(status_code=500, detail="Dashboard HTML template missing.")
        return HTMLResponse(static_index.read_text(encoding="utf-8"))

    @app.get("/api/dev/campaigns")
    async def list_campaigns(
        status: str | None = Query(default=None),
        from_version: int | None = Query(default=None),
        to_version: int | None = Query(default=None),
        ready_for_merge: bool | None = Query(default=None),
        q: str | None = Query(default=None),
        sort_by: str = Query(default="updated_at"),
        order: str = Query(default="desc"),
    ):
        items: list[dict[str, Any]] = []
        if root_dir.is_dir():
            for child in sorted(root_dir.iterdir()):
                if not child.is_dir():
                    continue
                if not ((child / "campaign_state.json").is_file() or (child / "campaign_report.json").is_file()):
                    continue
                try:
                    detail = load_campaign_dashboard_detail(child)
                    row = summarize_campaign_for_overview(detail)
                    items.append(row)
                except Exception:
                    continue

        if status:
            items = [i for i in items if i["status"] == status]
        if from_version is not None:
            items = [i for i in items if i["from_version"] == from_version]
        if to_version is not None:
            items = [i for i in items if i["to_version"] == to_version]
        if ready_for_merge is not None:
            items = [i for i in items if i["ready_for_merge"] is ready_for_merge]
        if q:
            needle = q.strip().lower()
            items = [
                i
                for i in items
                if needle in i["campaign_id"].lower()
                or needle in i["project_identifier"].lower()
                or needle in i["branch_name"].lower()
                or needle in i["status"].lower()
            ]

        reverse = order.lower() != "asc"
        valid_sort_keys = {
            "campaign_id",
            "project_identifier",
            "created_at",
            "updated_at",
            "status",
            "iterations_completed",
            "installed_modules_count",
            "failed_modules_count",
            "total_tests_run",
            "unique_issues_count",
        }
        sort_key = sort_by if sort_by in valid_sort_keys else "updated_at"
        items.sort(key=lambda r: (r.get(sort_key) or "", r.get("campaign_id", "")), reverse=reverse)
        return {"campaigns": items, "total": len(items)}

    @app.get("/api/dev/campaigns/{campaign_id}")
    async def get_campaign_detail(campaign_id: str):
        c_dir = _resolve_safe_campaign_dir(root_dir, campaign_id)
        try:
            return load_campaign_dashboard_detail(c_dir)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/dev/campaigns/{campaign_id}/report.json")
    async def download_campaign_json(campaign_id: str):
        c_dir = _resolve_safe_campaign_dir(root_dir, campaign_id)
        state_file = c_dir / "campaign_state.json"
        json_path = c_dir / "campaign_report.json"
        if state_file.is_file():
            gov = CampaignGovernor(c_dir)
            json_path, _ = write_campaign_reports(gov.load_state())
        if not json_path.is_file():
            raise HTTPException(status_code=404, detail="Campaign JSON report not found.")
        return FileResponse(
            path=json_path,
            media_type="application/json",
            filename=f"campaign_{campaign_id}_report.json",
        )

    @app.get("/api/dev/campaigns/{campaign_id}/summary.md")
    async def download_campaign_markdown(campaign_id: str):
        c_dir = _resolve_safe_campaign_dir(root_dir, campaign_id)
        state_file = c_dir / "campaign_state.json"
        md_path = c_dir / "CAMPAIGN_SUMMARY.md"
        if state_file.is_file():
            gov = CampaignGovernor(c_dir)
            _, md_path = write_campaign_reports(gov.load_state())
        if not md_path.is_file():
            raise HTTPException(status_code=404, detail="Campaign Markdown summary not found.")
        return PlainTextResponse(
            content=md_path.read_text(encoding="utf-8"),
            headers={"Content-Disposition": f'attachment; filename="CAMPAIGN_{campaign_id}_SUMMARY.md"'},
        )

    return app


def launch_campaign_dashboard(
    port: int = 8766,
    no_open: bool = False,
    campaigns_root: str | Path = DEFAULT_CAMPAIGNS_ROOT,
) -> int:
    """Launch the local development-only Campaign Dashboard on `127.0.0.1:<port>`."""
    try:
        import uvicorn
    except ImportError:
        print("Install web dependencies with: pip install -e '.[web]'")
        return 3
    if not 1 <= int(port) <= 65535:
        print("Port must be between 1 and 65535.")
        return 3

    app = create_campaign_dashboard_app(campaigns_root=campaigns_root)
    url = f"http://127.0.0.1:{int(port)}"
    print(f"Starting Development Campaign Dashboard (READ-ONLY) at {url}")
    if not no_open:
        timer = threading.Timer(1.0, lambda: webbrowser.open(url))
        timer.daemon = True
        timer.start()
    uvicorn.run(app, host="127.0.0.1", port=int(port))
    return 0
