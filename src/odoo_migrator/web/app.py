"""Local-only API and bundled Chakra application."""
from contextlib import asynccontextmanager
from dataclasses import asdict
import json
import hashlib
import os
from pathlib import Path
import secrets
import shlex
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
import tomlkit

from odoo_migrator.config import Config, load_config, load_config_from_dict
from odoo_migrator.domain.report import MigrationReport
from odoo_migrator.fixers.atomic import atomic_write_text
from odoo_migrator.operations import compare_reports
from odoo_migrator.reporting.json_report import is_protected_reference_tree
from odoo_migrator.rules.starter_rules import STARTER_RULES
from .queue import RunQueue
from .store import Store, now


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProjectInput(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    root: str
    config_path: str = "odoo-migrator.toml"


class SettingsInput(StrictModel):
    config: dict
    expected_text: str | None = None


class RunInput(StrictModel):
    command: Literal["doctor", "index", "scan", "fix", "validate", "report", "baseline", "explain"]
    options: dict = Field(default_factory=dict)
    preview_id: str | None = None
    workflow_step: int | None = Field(default=None, ge=0, le=6)


class WorkflowInput(StrictModel):
    step: int = Field(ge=0, le=7)
    skip_fix: bool = False


class ImportInput(StrictModel):
    path: str


def create_app(data_dir=None, port=8765):
    root = data_dir or Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "odoo-migrator"
    store = Store(root)
    queue = RunQueue(store)
    token = secrets.token_urlsafe(32)

    @asynccontextmanager
    async def lifespan(app):
        # Hold a process lock to prevent two servers from consuming the same queue.
        import fcntl
        lock = (store.root / "server.lock").open("a")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close()
            raise RuntimeError("Another web server is using this data directory")
        queue.start()
        yield
        queue.close()
        lock.close()

    app = FastAPI(title="Odoo Migrator Local API", version="1", lifespan=lifespan)
    app.state.store, app.state.queue = store, queue

    @app.middleware("http")
    async def local_session(request: Request, call_next):
        hostname = urlsplit("//" + request.headers.get("host", "")).hostname
        if hostname not in ("localhost", "127.0.0.1"):
            return JSONResponse({"detail": "Local host required"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            return JSONResponse({"detail": "Cross-origin requests are not allowed"}, status_code=403)
        if request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"detail": "Cross-site requests are not allowed"}, status_code=403)
        api = request.url.path.startswith("/api/")
        if api and request.url.path != "/api/v1/session":
            if request.cookies.get("migrator_session") != token:
                return JSONResponse({"detail": "Open the local app to start a session"}, status_code=401)
            if request.method not in ("GET", "HEAD") and request.headers.get("x-migrator-csrf") != token:
                return JSONResponse({"detail": "Invalid session token"}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        if api:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(KeyError)
    async def missing(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(OSError)
    async def filesystem_error(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    def settings_digest(p):
        path = config_file(p)
        if not path.exists():
            return ""
        return hashlib.sha256(json.dumps(asdict(load_config(path)), sort_keys=True).encode()).hexdigest()

    def project(pid):
        p = store.get("projects", pid)
        digest = settings_digest(p)
        if p.get("settings_digest") != digest:
            p["settings_digest"] = digest
            p["workflow"] = {"step": 0, "runs": {}, "skip_fix": False}
            store.put("projects", p)
        cfg_path = config_file(p)
        cfg = load_config(cfg_path) if cfg_path.exists() else Config()
        p["migration"] = {"from_version": cfg.migration.from_version, "to_version": cfg.migration.to_version}
        return p

    def absolute(p, text):
        path = Path(text).expanduser()
        return (Path(p["root"]) / path).resolve() if not path.is_absolute() else path.resolve()

    def config_file(p):
        return absolute(p, p["config_path"])

    def allowed_roots(p):
        cfg = load_config(config_file(p)) if config_file(p).exists() else Config()
        paths = [Path(p["root"]), Path.home(), store.root]
        paths.extend(absolute(p, x) for x in cfg.project.addons_paths)
        paths.extend(absolute(p, x) for x in (cfg.target.community_path, cfg.target.enterprise_path) if x)
        return paths

    def checked_path(p, text, write=False):
        path = absolute(p, text)
        if not any(path.is_relative_to(r) for r in allowed_roots(p)):
            raise ValueError("Path is outside the project, home, and configured roots")
        if write and is_protected_reference_tree(path):
            raise ValueError("Cannot write into protected Odoo reference trees")
        return path

    def workflow(p):
        return p.get("workflow", {"step": 0, "runs": {}, "skip_fix": False})

    @app.get("/api/v1/session")
    def session(response: Response):
        response.set_cookie("migrator_session", token, httponly=True, samesite="strict")
        return {"csrf": token, "data_dir": str(store.root)}

    @app.get("/api/v1/projects")
    def projects():
        return [project(p["id"]) for p in store.list("projects")]

    @app.post("/api/v1/projects", status_code=201)
    def add_project(body: ProjectInput):
        path = Path(body.root).expanduser().resolve()
        if not path.is_dir():
            raise ValueError("Project folder does not exist")
        if is_protected_reference_tree(path):
            raise ValueError("Choose custom addons, not a protected Odoo reference tree")
        p = body.model_dump()
        p["root"] = str(path)
        cfg = config_file(p)
        if not cfg.is_relative_to(path):
            raise ValueError("The configuration file must be inside the project folder")
        if cfg.exists():
            load_config(cfg)
        p["settings_digest"] = settings_digest(p)
        return store.put("projects", p)

    @app.patch("/api/v1/projects/{pid}")
    def update_project(pid: str, body: ProjectInput):
        p = project(pid)
        if any(r["project_id"] == pid and r["state"] in ("queued", "running") for r in store.list("runs")):
            raise ValueError("Wait for this project's operations before editing it")
        root = Path(body.root).expanduser().resolve()
        if not root.is_dir() or is_protected_reference_tree(root):
            raise ValueError("Choose an existing custom-project directory")
        config = (root / body.config_path).resolve()
        if not config.is_relative_to(root):
            raise ValueError("The configuration file must be inside the project folder")
        if config.exists():
            load_config(config)
        changed = (p["root"], p["config_path"]) != (str(root), body.config_path)
        p.update(name=body.name, root=str(root), config_path=body.config_path)
        if changed:
            p["workflow"] = {"step": 0, "runs": {}, "skip_fix": False}
        p["settings_digest"] = settings_digest(p)
        return store.put("projects", p)

    @app.delete("/api/v1/projects/{pid}")
    def remove_project(pid: str, reset_config: bool = False):
        p = project(pid)
        if any(r["project_id"] == pid and r["state"] in ("queued", "running") for r in store.list("runs")):
            raise ValueError("Wait for pending operations before removing this project")
        config_deleted = False
        if reset_config:
            path = checked_path(p, str(config_file(p)), write=True)
            if path.exists():
                path.unlink()
                config_deleted = True
            for backup in path.parent.glob(f"{path.name}.backup-*"):
                if backup.is_file() or backup.is_symlink():
                    backup.unlink()
                    config_deleted = True
        store.delete("projects", pid)
        return {"removed": True, "config_deleted": config_deleted}

    @app.get("/api/v1/projects/{pid}/settings")
    def settings(pid: str):
        p = project(pid)
        path = config_file(p)
        exists = path.exists()
        cfg = load_config(path) if exists else Config()
        config = asdict(cfg)
        if not exists:
            config["project"]["addons_paths"] = []
            config["migration"]["from_version"] = None
            config["migration"]["to_version"] = None
        return {"config": config, "text": path.read_text() if exists else "",
                "path": str(path), "exists": exists}

    @app.put("/api/v1/projects/{pid}/settings")
    def save_settings(pid: str, body: SettingsInput):
        p = project(pid)
        if any(r["project_id"] == pid and r["state"] in ("queued", "running") for r in store.list("runs")):
            raise ValueError("Wait for this project's operations before saving settings")
        cfg = load_config_from_dict(body.config)
        path = checked_path(p, str(config_file(p)), write=True)
        text = path.read_text() if path.exists() else ""
        if body.expected_text is not None and text != body.expected_text:
            raise ValueError("The configuration changed on disk. Reload before saving.")
        document = tomlkit.parse(text)
        for section, values in asdict(cfg).items():
            if section not in document:
                document[section] = tomlkit.table()
            for key, value in values.items():
                if value is None:
                    document[section].pop(key, None)
                else:
                    document[section][key] = value
        atomic_write_text(path, tomlkit.dumps(document))
        p["workflow"] = {"step": 0, "runs": {}, "skip_fix": False}
        p["settings_digest"] = settings_digest(p)
        store.put("projects", p)
        return settings(pid)

    @app.get("/api/v1/pick-folder")
    def pick_folder():
        import shutil, subprocess, sys
        if sys.platform.startswith("linux"):
            if shutil.which("zenity"):
                try:
                    res = subprocess.run(
                        ["zenity", "--file-selection", "--directory", "--title=Select Odoo Project Folder"],
                        capture_output=True, text=True, timeout=60
                    )
                    if res.returncode == 0 and res.stdout.strip():
                        return {"path": res.stdout.strip()}
                except Exception:
                    pass
            if shutil.which("kdialog"):
                try:
                    res = subprocess.run(
                        ["kdialog", "--getexistingdirectory", "--title", "Select Odoo Project Folder"],
                        capture_output=True, text=True, timeout=60
                    )
                    if res.returncode == 0 and res.stdout.strip():
                        return {"path": res.stdout.strip()}
                except Exception:
                    pass
        elif sys.platform == "darwin":
            try:
                res = subprocess.run(
                    ["osascript", "-e", 'POSIX path of (choose folder with prompt "Select Odoo Project Folder")'],
                    capture_output=True, text=True, timeout=60
                )
                if res.returncode == 0 and res.stdout.strip():
                    return {"path": res.stdout.strip()}
            except Exception:
                pass
        elif sys.platform == "win32":
            try:
                cmd = "[System.Reflection.Assembly]::LoadWithPartialName('System.windows.forms') | Out-Null; $f = New-Object System.Windows.Forms.FolderBrowserDialog; if($f.ShowDialog() -eq 'OK'){ $f.SelectedPath }"
                res = subprocess.run(["powershell", "-Command", cmd], capture_output=True, text=True, timeout=60)
                if res.returncode == 0 and res.stdout.strip():
                    return {"path": res.stdout.strip()}
            except Exception:
                pass
        return {"path": None}

    @app.get("/api/v1/browse")
    def browse_fs(path: str = ""):
        home = Path.home().resolve()
        target = Path(path).expanduser().resolve() if path else home
        allowed = [home, store.root.resolve()]
        if not any(target == r or target.is_relative_to(r) for r in allowed):
            target = home
        if not target.is_dir():
            target = target.parent
        entries = []
        try:
            for item in sorted(target.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
                try:
                    resolved = item.resolve()
                    if not any(resolved == r or resolved.is_relative_to(r) for r in allowed):
                        continue
                except (OSError, PermissionError):
                    continue
                if item.name.startswith(".") and item.name != ".odoo-migrator":
                    continue
                entries.append({"name": item.name, "path": str(resolved), "directory": item.is_dir()})
        except (OSError, PermissionError):
            pass
        parent = str(target.parent) if any(target.parent == r or target.parent.is_relative_to(r) for r in allowed) else None
        return {"path": str(target), "parent": parent, "entries": entries}

    @app.get("/api/v1/projects/{pid}/browse")
    def browse(pid: str, path: str = ""):
        p = project(pid)
        folder = checked_path(p, path or p["root"])
        if not folder.is_dir():
            folder = folder.parent
        entries = []
        for item in sorted(folder.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
            try:
                checked_path(p, str(item))
            except ValueError:
                continue
            if item.name.startswith(".") and item.name != ".odoo-migrator":
                continue
            entries.append({"name": item.name, "path": str(item.resolve()), "directory": item.is_dir()})
        parent = str(folder.parent) if any(folder.parent.is_relative_to(r) for r in allowed_roots(p)) else None
        return {"path": str(folder), "parent": parent, "entries": entries}

    @app.get("/api/v1/projects/{pid}/source")
    def read_source_snippet(
        pid: str,
        file: str,
        module: str = "",
        line: int = 1,
        end_line: int | None = None,
        context: int = 6,
    ):
        p = project(pid)
        cfg_path = config_file(p)
        cfg = load_config(cfg_path) if cfg_path.exists() else Config()
        rel = file.replace("\\", "/").lstrip("/")
        mod = module.strip("/")
        candidates: list[Path] = []
        raw_path = Path(file).expanduser()
        if raw_path.is_absolute():
            candidates.append(raw_path)
        else:
            candidates.append(Path(p["root"]) / rel)
            if mod:
                candidates.append(Path(p["root"]) / mod / rel)
            for addon_root in cfg.project.addons_paths:
                base = absolute(p, addon_root)
                candidates.append(base / rel)
                if mod:
                    candidates.append(base / mod / rel)
                # Also handle when addon_root already points to the module directory
                if base.name == mod:
                    candidates.append(base / rel)

        resolved_file: Path | None = None
        for cand in candidates:
            try:
                checked = checked_path(p, str(cand))
            except ValueError:
                continue
            if checked.is_file():
                resolved_file = checked
                break

        if resolved_file is None and mod:
            from odoo_migrator.discovery.addons import discover_addons
            search_roots = [absolute(p, x) for x in cfg.project.addons_paths] + [Path(p["root"])]
            discovered = discover_addons(search_roots)
            mod_info = discovered.modules.get(mod)
            if mod_info is not None:
                cand = mod_info.path / rel
                try:
                    checked = checked_path(p, str(cand))
                    if checked.is_file():
                        resolved_file = checked
                except ValueError:
                    pass

        if resolved_file is None:
            return {"found": False, "path": file, "lines": []}

        ctx = max(0, min(context, 30))
        target_start = max(1, line)
        target_end = max(target_start, end_line or target_start)
        # Cap huge multi-line ranges so the snippet stays fast and readable
        if target_end - target_start > 40:
            target_end = target_start + 40

        all_lines = resolved_file.read_text(encoding="utf-8", errors="replace").splitlines()
        total = len(all_lines)
        if total == 0:
            return {"found": True, "path": file, "resolved_path": str(resolved_file), "total_lines": 0, "start_line": 1, "end_line": 0, "target_start_line": target_start, "target_end_line": target_end, "lines": []}

        win_start = max(1, min(target_start, total) - ctx)
        win_end = min(total, max(target_end, 1) + ctx)
        return {
            "found": True,
            "path": file,
            "resolved_path": str(resolved_file),
            "total_lines": total,
            "start_line": win_start,
            "end_line": win_end,
            "target_start_line": target_start,
            "target_end_line": target_end,
            "lines": [{"line": idx, "text": all_lines[idx - 1]} for idx in range(win_start, win_end + 1)],
        }

    @app.get("/api/v1/rules")
    def rules():
        return [asdict(rule) for rule in STARTER_RULES]

    def normalize_options(p, command, raw):
        # Validate against the actual CLI parser, preserving all existing switches.
        from odoo_migrator.cli import create_parser
        parser = create_parser()
        subs = next(a for a in parser._actions if a.dest == "command").choices
        cmd_parser = subs[command]
        if command == "baseline":
            cmd_parser = next(a for a in cmd_parser._actions if a.dest == "baseline_command").choices["create"]
        actions = {a.dest: a for a in cmd_parser._actions if a.dest != "help"}
        if set(raw) - actions.keys():
            raise ValueError(f"Unknown options: {sorted(set(raw) - actions.keys())}")
        opts = dict(raw)
        if "config" in actions:
            path = config_file(p)
            if not path.exists():
                raise ValueError("Save Project Settings before starting operations")
            opts.setdefault("config", str(path))
        args = [command] + (["create"] if command == "baseline" else [])
        for key, value in opts.items():
            if value is None or value is False or value == [] or value == "":
                continue
            action = actions[key]
            flag = next((x for x in action.option_strings if x.startswith("--")), None)
            values = value if isinstance(value, list) else [value]
            for val in values:
                if flag:
                    args.append(flag)
                if val is not True:
                    args.append(str(val))
        try:
            parsed = vars(parser.parse_args(args))
        except SystemExit:
            raise ValueError("Invalid command options") from None
        # Restrict filesystem exposure and check write destinations before queueing.
        for key in ("config", "input_file", "baseline", "target_path", "community_path", "enterprise_path",
                    "output_file", "output", "backup_dir", "cache_path"):
            if parsed.get(key):
                checked_path(p, parsed[key], write=key in ("output_file", "output", "backup_dir", "cache_path"))
        for key in ("addons_paths", "files"):
            for path in parsed.get(key) or []:
                checked_path(p, path)
        parsed.pop("command", None)
        parsed.pop("baseline_command", None)
        return parsed, shlex.join(["odoo-migrator", *args])

    def next_run_number(pid: str) -> int:
        project_runs = [r for r in store.list("runs") if r["project_id"] == pid]
        max_num = max((int(r["run_number"]) for r in project_runs if isinstance(r.get("run_number"), int)), default=0)
        return max(max_num, len(project_runs)) + 1

    def enrich_project_runs(p: dict, project_runs: list[dict]) -> list[dict]:
        chronological = list(reversed(project_runs))
        enriched = []
        for idx, r in enumerate(chronological, start=1):
            item = dict(r)
            item.setdefault("project_name", p["name"])
            item.setdefault("run_number", idx)
            enriched.append(item)
        enriched.reverse()
        return enriched

    @app.get("/api/v1/projects/{pid}/runs")
    def runs(pid: str):
        p = project(pid)
        project_runs = [r for r in store.list("runs") if r["project_id"] == pid]
        return enrich_project_runs(p, project_runs)

    @app.post("/api/v1/projects/{pid}/runs", status_code=202)
    def start_run(pid: str, body: RunInput):
        p = project(pid)
        raw_options = dict(body.options)
        remembered_cache = p.get("index_cache_path")
        if remembered_cache and body.command in ("doctor", "scan", "fix", "validate"):
            raw_options.setdefault("cache_path", remembered_cache)
        options, command_text = normalize_options(p, body.command, raw_options)
        if body.command == "index" and options.get("cache_path"):
            p["index_cache_path"] = options["cache_path"]
            store.put("projects", p)
        if body.command == "fix" and options.get("safe"):
            if not body.preview_id:
                raise ValueError("Review a preview before applying fixes")
            preview = store.get("runs", body.preview_id)
            if preview["project_id"] != pid or preview["command"] != "fix" or not preview["options"].get("propose") or preview["state"] != "completed":
                raise ValueError("Select a completed preview from this project")
            for key in ("files", "rules", "target_path", "config", "addons_paths", "community_path", "enterprise_path", "from_version", "to_version"):
                if key == "files":
                    continue
                if options.get(key) != preview["options"].get(key):
                    raise ValueError("Selection changed. Generate a new preview before applying.")
            preview_result = store.result(preview["id"])
            preview_paths = {item["file_path"] for item in preview_result.get("diffs", [])}
            selected_paths = set(options.get("files") or [])
            if selected_paths and not selected_paths.issubset(preview_paths):
                raise ValueError("Selected files must come from the reviewed preview.")
            if preview.get("applied"):
                raise ValueError("This preview was already submitted. Generate a new preview.")
        if body.workflow_step is not None:
            if body.workflow_step != workflow(p)["step"]:
                raise ValueError("Workflow step changed")
            expected_command = {1: "index", 2: "doctor", 3: "scan", 4: "fix", 5: "validate", 6: "scan"}
            if expected_command.get(body.workflow_step) != body.command:
                raise ValueError("Operation does not match this workflow step")
        with queue.lock:
            run = store.put("runs", {
                "project_id": pid, "project_name": p["name"], "run_number": next_run_number(pid),
                "command": body.command, "options": options,
                "preview_id": body.preview_id, "cwd": p["root"], "command_text": command_text,
                "state": "queued", "events": [{"at": now(), "message": "Queued"}],
            })
            if body.command == "fix" and options.get("safe"):
                preview["applied"] = True
                store.put("runs", preview)
        if body.workflow_step is not None:
            wf = workflow(p)
            step = body.workflow_step
            wf["runs"][str(step)] = run["id"]
            p["workflow"] = wf
            store.put("projects", p)
        return run

    @app.get("/api/v1/runs/{rid}")
    def run_detail(rid: str):
        run = dict(store.get("runs", rid))
        if "project_name" not in run or "run_number" not in run:
            try:
                p = project(run["project_id"])
                project_runs = [r for r in store.list("runs") if r["project_id"] == run["project_id"]]
                for item in enrich_project_runs(p, project_runs):
                    if item["id"] == rid:
                        run = item
                        break
            except KeyError:
                pass
        result = store.result(rid) if store.artifact(rid).exists() else None
        return {**run, "result": result}

    @app.delete("/api/v1/runs/{rid}")
    def cancel_run(rid: str):
        with queue.lock:
            run = store.get("runs", rid)
            if run["state"] != "queued":
                raise ValueError("Only queued operations can be cancelled")
            run.update(state="cancelled", finished_at=now())
            store.put("runs", run)
        return run

    @app.get("/api/v1/runs/{rid}/download")
    def download(rid: str):
        store.get("runs", rid)
        data = store.result(rid)
        return JSONResponse(data.get("report", data), headers={"Content-Disposition": f'attachment; filename="report-{rid}.json"'})

    @app.post("/api/v1/projects/{pid}/reports/import", status_code=201)
    def import_report(pid: str, body: ImportInput):
        p = project(pid)
        path = checked_path(p, body.path)
        raw = json.loads(path.read_text())
        report = MigrationReport.from_dict(raw).to_dict()
        # Do not synthesize missing compatibility evidence from legacy defaults.
        for key in ("migration", "config_fingerprint", "rule_set_fingerprint", "target_index_fingerprint"):
            if key not in raw:
                report[key] = None
        with queue.lock:
            run = store.put("runs", {
                "project_id": pid, "project_name": p["name"], "run_number": next_run_number(pid),
                "command": "report", "options": {"input_file": str(path)},
                "cwd": p["root"], "command_text": shlex.join(["odoo-migrator", "report", "--input", str(path)]),
                "state": "completed", "exit_code": 0, "events": [], "finished_at": now(),
            })
        store.save_result(run["id"], {"exit_code": 0, "report": report})
        return run

    @app.get("/api/v1/projects/{pid}/compare")
    def compare(pid: str, before: str, after: str):
        project(pid)
        if any(store.get("runs", rid)["project_id"] != pid for rid in (before, after)):
            raise ValueError("Reports must belong to this project")
        left, right = store.result(before), store.result(after)
        if "report" not in left or "report" not in right:
            raise ValueError("Select two reports")
        return compare_reports(left["report"], right["report"])

    @app.get("/api/v1/projects/{pid}/baseline")
    def baseline(pid: str, path: str):
        from odoo_migrator.baseline.models import BaselineFile
        return BaselineFile.from_dict(json.loads(checked_path(project(pid), path).read_text())).to_dict()

    @app.put("/api/v1/projects/{pid}/workflow")
    def save_workflow(pid: str, body: WorkflowInput):
        p = project(pid)
        wf = workflow(p)
        current = wf["step"]
        if body.step > current + 1:
            raise ValueError("Complete each workflow step in order")
        if body.step > current:
            if current == 0 and not config_file(p).exists():
                raise ValueError("Save project settings first")
            if current in (1, 2, 3, 4, 5, 6) and not (current == 4 and body.skip_fix):
                rid = wf["runs"].get(str(current))
                if not rid:
                    raise ValueError("Run this step before continuing")
                run = store.get("runs", rid)
                if run["state"] != "completed":
                    raise ValueError("Resolve the operation error before continuing")
            wf["skip_fix"] = current == 4 and body.skip_fix
        if body.step < current:
            wf["runs"] = {k: v for k, v in wf["runs"].items() if int(k) < body.step}
        wf["step"] = body.step
        p["workflow"] = wf
        return store.put("projects", p)

    static = Path(__file__).parent / "static"

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        candidate = (static / path).resolve()
        if not candidate.is_relative_to(static.resolve()):
            raise HTTPException(404)
        if candidate.is_file():
            return FileResponse(candidate)
        if not (static / "index.html").exists():
            return JSONResponse({"detail": "Build the frontend with npm run build"}, status_code=503)
        return FileResponse(static / "index.html")

    return app
