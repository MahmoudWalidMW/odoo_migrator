"""Local-only API and bundled Chakra application."""
from contextlib import asynccontextmanager
from dataclasses import asdict
import json
import hashlib
import os
from pathlib import Path
import secrets
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
import tomlkit

from odoo_migrator.config import Config, load_config, load_config_from_dict
from odoo_migrator.domain.report import MigrationReport
from odoo_migrator.fixers.atomic import atomic_write_text
from odoo_migrator.fixers.models import compute_source_digest
from odoo_migrator.operations import compare_reports
from odoo_migrator.reporting.json_report import is_protected_reference_tree
from odoo_migrator.rules.starter_rules import STARTER_RULES
from .lock import ProcessFileLock
from .queue import RunQueue
from .store import Store, default_web_data_dir, now


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProjectInput(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    root: str
    config_path: str = ".odoo-migrator/odoo-migrator.toml"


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


class WaiveFindingsInput(StrictModel):
    findings: list[dict] = Field(min_length=1)
    reason: str = ""
    output: str = ".odoo-migrator/baseline.json"
    from_version: int = 16
    to_version: int = 19
    config_fingerprint: str = ""
    rule_set_fingerprint: str = ""


class RollbackInput(StrictModel):
    force: bool = False


_SHARED_TARGET_OPTS = frozenset({
    "config", "from_version", "to_version", "target_path",
    "community_path", "enterprise_path", "edition", "cache_path",
})
_COMMAND_OPTIONS: dict[str, frozenset[str]] = {
    "scan": _SHARED_TARGET_OPTS | {
        "addons_paths", "files", "output_file", "baseline", "fail_on", "report_dir",
        "include_tests", "include_demo", "include_vendor", "include_description_assets",
        "strict_manifest", "show_waived",
    },
    "fix": _SHARED_TARGET_OPTS | {
        "addons_paths", "files", "propose", "safe", "allow_dirty",
        "atomic_rollback", "git_branch", "backup_dir", "report_dir", "max_files",
    },
    "index": _SHARED_TARGET_OPTS | {"force"},
    "doctor": _SHARED_TARGET_OPTS | {"addons_paths"},
    "validate": _SHARED_TARGET_OPTS | {"addons_paths", "files"},
    "report": frozenset({
        "config", "input_file", "executive_html", "markdown", "csv",
        "technical_html", "report_dir", "show_waived", "project_name", "client_name",
    }),
    "explain": frozenset({"rule_id"}),
    "baseline": frozenset({"config", "input_file", "output", "reason", "addons_paths", "from_version", "to_version"}),
}
_SINGLE_READ_PATHS = (
    "config", "input_file", "baseline", "target_path", "community_path", "enterprise_path",
)
_SINGLE_WRITE_PATHS = (
    "output_file", "output", "backup_dir", "cache_path", "executive_html",
    "markdown", "csv", "technical_html", "report_dir",
)


def create_app(data_dir=None, port=8765):
    root = Path(data_dir) if data_dir else default_web_data_dir()
    store = Store(root)
    queue = RunQueue(store)
    token = secrets.token_urlsafe(32)

    @asynccontextmanager
    async def lifespan(app):
        # Hold a cross-platform process lock to prevent two servers from consuming the same queue.
        lock = ProcessFileLock(store.root / "server.lock")
        lock.acquire()
        store.prune_orphan_files()
        queue.start()
        try:
            yield
        finally:
            queue.close()
            lock.release()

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
        if p.get("config_path") == "odoo-migrator.toml":
            root_path = Path(p["root"])
            if not (root_path / "odoo-migrator.toml").exists() and (root_path / ".odoo-migrator" / "odoo-migrator.toml").exists():
                p["config_path"] = ".odoo-migrator/odoo-migrator.toml"
                store.put("projects", p)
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
        if (
            body.config_path == ".odoo-migrator/odoo-migrator.toml"
            and not cfg.exists()
            and (path / "odoo-migrator.toml").exists()
        ):
            p["config_path"] = "odoo-migrator.toml"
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
        store.delete_project_data(pid)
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
        p.pop("index_cache_path", None)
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
                res = subprocess.run(
                    ["powershell", "-NoProfile", "-Command", cmd],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                )
                if res.returncode == 0 and res.stdout.strip():
                    return {"path": res.stdout.strip()}
            except Exception:
                pass
        return {"path": None}

    @app.get("/api/v1/inspect-folder")
    def inspect_folder(path: str):
        from odoo_migrator.discovery.addons import discover_addons

        target = Path(path).expanduser().resolve()
        if not target.exists() or not target.is_dir():
            return {"valid": False, "error": "Folder does not exist", "mode": "empty", "modules": [], "count": 0}
        if is_protected_reference_tree(target):
            return {"valid": False, "error": "Protected Odoo reference directory", "mode": "empty", "modules": [], "count": 0}

        is_single = (target / "__manifest__.py").is_file() or (target / "__openerp__.py").is_file()
        discovery = discover_addons([target])
        modules = sorted(discovery.modules.keys())
        suggested_addons_path = str(target)
        mode = "module" if is_single else ("project" if modules else "empty")

        if mode == "empty":
            # Check immediate subdirectories for a nested addons container (e.g. custom_addons/, addons/)
            try:
                for sub in sorted(p for p in target.iterdir() if p.is_dir() and not p.name.startswith(".")):
                    sub_disc = discover_addons([sub])
                    if sub_disc.modules:
                        modules = sorted(sub_disc.modules.keys())
                        suggested_addons_path = str(sub.resolve())
                        mode = "project"
                        break
            except OSError:
                pass

        existing_cfg = None
        for rel in (".odoo-migrator/odoo-migrator.toml", "odoo-migrator.toml"):
            cand = target / rel
            if cand.is_file():
                try:
                    loaded = load_config(cand)
                    existing_cfg = {
                        "config_path": rel,
                        "from_version": loaded.migration.from_version,
                        "to_version": loaded.migration.to_version,
                        "community_path": loaded.target.community_path,
                        "enterprise_path": loaded.target.enterprise_path,
                        "edition": loaded.target.edition,
                        "addons_paths": loaded.project.addons_paths,
                    }
                except Exception:
                    pass
                break

        return {
            "valid": True,
            "path": str(target),
            "suggested_name": target.name,
            "mode": mode,
            "modules": modules[:50],
            "count": len(modules),
            "suggested_addons_path": suggested_addons_path,
            "existing_config": existing_cfg,
        }

    @app.get("/api/v1/browse")
    def browse_fs(path: str = ""):
        home = Path.home().resolve()
        target = Path(path).expanduser().resolve() if path else home
        allowed = [home, store.root.resolve()]
        for p_rec in store.list("projects"):
            if p_rec.get("root"):
                try:
                    allowed.append(Path(p_rec["root"]).resolve())
                except OSError:
                    pass
        if os.name == "nt":
            for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
                drive_root = Path(f"{letter}:\\")
                if drive_root.exists():
                    allowed.append(drive_root)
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
                    if os.name == "nt" and resolved.name.lower() in ("windows", "program files", "program files (x86)"):
                        continue
                except (OSError, PermissionError):
                    continue
                if item.name.startswith(".") and item.name != ".odoo-migrator":
                    continue
                entries.append({"name": item.name, "path": str(resolved), "directory": item.is_dir()})
        except (OSError, PermissionError):
            pass
        parent = str(target.parent) if target.parent != target and any(target.parent == r or target.parent.is_relative_to(r) for r in allowed) else None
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
        allowed = _COMMAND_OPTIONS.get(command)
        if allowed is None:
            raise ValueError(f"Unsupported command: {command}")
        if set(raw) - allowed:
            raise ValueError(f"Unknown options: {sorted(set(raw) - allowed)}")
        opts = {
            key: value for key, value in raw.items()
            if value is not None and value != [] and value != ""
        }
        if "config" in allowed:
            path = config_file(p)
            if not path.exists():
                raise ValueError("Save Project Settings before starting operations")
            opts.setdefault("config", str(path))
        if command == "explain" and not opts.get("rule_id"):
            raise ValueError("rule_id is required")
        if "fail_on" in opts and opts["fail_on"] not in ("none", "confirmed", "high", "review", "all"):
            raise ValueError(f"Invalid fail_on value: {opts['fail_on']}")
        for key in _SINGLE_READ_PATHS:
            if opts.get(key):
                checked_path(p, str(opts[key]), write=False)
        for key in _SINGLE_WRITE_PATHS:
            if opts.get(key):
                checked_path(p, str(opts[key]), write=True)
        for key in ("addons_paths", "files"):
            for path in opts.get(key) or []:
                checked_path(p, str(path))
        return opts, command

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

    def _release_preview_lock(apply_run: dict) -> None:
        """Unlock a preview run if the linked apply run was cancelled, rolled back, or produced no changes."""
        if apply_run.get("command") != "fix" or not (apply_run.get("options") or {}).get("safe"):
            return
        prev_id = apply_run.get("preview_id")
        if not prev_id:
            return
        try:
            prev = store.get("runs", prev_id)
        except KeyError:
            return
        if prev.get("applied_run_id") in (None, apply_run.get("id")):
            prev["applied"] = False
            prev.pop("applied_run_id", None)
            store.put("runs", prev)

    @app.post("/api/v1/projects/{pid}/runs", status_code=202)
    def start_run(pid: str, body: RunInput):
        p = project(pid)
        raw_options = dict(body.options)
        remembered_cache = p.get("index_cache_path")
        if remembered_cache and body.command in ("doctor", "scan", "fix", "validate"):
            raw_options.setdefault("cache_path", remembered_cache)
        if body.command in ("scan", "fix") and not raw_options.get("baseline"):
            default_baseline = Path(p["root"]) / ".odoo-migrator" / "baseline.json"
            if default_baseline.is_file():
                raw_options["baseline"] = str(default_baseline)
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
            for key in ("files", "rules", "target_path", "config", "addons_paths", "community_path", "enterprise_path", "edition", "from_version", "to_version", "multi_pass"):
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
                preview["applied_run_id"] = run["id"]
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
        cancelled = queue.cancel(rid)
        with queue.lock:
            _release_preview_lock(cancelled)
        return cancelled

    @app.post("/api/v1/runs/{rid}/rollback")
    def rollback_run(rid: str, body: RollbackInput | None = None):
        force = bool(body.force) if body is not None else False
        with queue.lock:
            run = dict(store.get("runs", rid))
            pid = run.get("project_id", "")
            p = project(pid)
            if any(r["project_id"] == pid and r["state"] in ("queued", "running") for r in store.list("runs")):
                raise ValueError("Wait for active operations to finish before rolling back")
            if run.get("command") != "fix":
                raise ValueError("Only fix operations support rollback")
            if run.get("rolled_back"):
                raise ValueError("This fix run has already been rolled back")
            if not store.snapshot_path(rid).exists():
                raise ValueError("No rollback snapshot is available for this run")

            snapshot = store.load_snapshot(rid)
            snap_files = snapshot.get("files") or []
            if not snap_files:
                raise ValueError("Snapshot contains no modified files to restore")

            validated_targets: list[tuple[Path, str]] = []
            for entry in snap_files:
                target_file = checked_path(p, str(entry["file_path"]), write=True)
                if not force:
                    if not target_file.is_file():
                        raise ValueError(
                            f"File '{target_file}' was deleted after the fix run. Confirm forced rollback to recreate it."
                        )
                    current_digest = compute_source_digest(target_file.read_bytes())
                    if current_digest != entry.get("after_digest"):
                        raise ValueError(
                            f"File '{target_file.name}' was modified after this fix run. Confirm forced rollback to overwrite manual edits."
                        )
                validated_targets.append((target_file, str(entry["before"])))

            for target_file, before_text in validated_targets:
                atomic_write_text(target_file, before_text)

            run["rolled_back"] = True
            run["rolled_back_at"] = now()
            run.setdefault("events", []).append(
                {"at": now(), "message": f"Rolled back {len(validated_targets)} file(s) to pre-fix state"}
            )
            store.put("runs", run)
            _release_preview_lock(run)
        return {"rolled_back": True, "files_restored": len(validated_targets), "run": run}

    @app.get("/api/v1/runs/{rid}/download")
    def download(rid: str):
        store.get("runs", rid)
        data = store.result(rid)
        return JSONResponse(data.get("report", data), headers={"Content-Disposition": f'attachment; filename="report-{rid}.json"'})

    def _run_report_payload(rid: str) -> tuple[dict, dict]:
        run = store.get("runs", rid)
        p = project(run["project_id"])
        data = store.result(rid)
        report_dict = data.get("report", data)
        if not isinstance(report_dict, dict) or "findings" not in report_dict:
            raise ValueError("Selected run does not contain a scan report")
        return p, report_dict

    @app.get("/api/v1/runs/{rid}/executive-audit")
    def executive_audit(
        rid: str,
        brand_name: str = "",
        client_name: str = "",
        hourly_rate: float = 0.0,
        currency: str = "USD",
    ):
        from odoo_migrator.reporting.executive_audit import estimate_migration_effort

        p, report_dict = _run_report_payload(rid)
        return estimate_migration_effort(
            report_dict,
            project_name=p["name"],
            brand_name=brand_name,
            client_name=client_name,
            hourly_rate=hourly_rate,
            currency=currency,
        )

    @app.get("/api/v1/runs/{rid}/executive-export")
    def executive_export(
        rid: str,
        download: bool = False,
    ):
        from odoo_migrator.reporting.executive_audit import (
            estimate_migration_effort,
            render_executive_html,
        )

        p, report_dict = _run_report_payload(rid)
        audit = estimate_migration_effort(
            report_dict,
            project_name=p["name"],
        )
        html_body = render_executive_html(audit)
        headers = (
            {"Content-Disposition": f'attachment; filename="summary-report-{rid[:8]}.html"'}
            if download
            else {}
        )
        return Response(content=html_body, media_type="text/html; charset=utf-8", headers=headers)

    @app.get("/api/v1/runs/{rid}/technical-export")
    def technical_export(rid: str, format: str = "md", download: bool = True):
        from odoo_migrator.reporting.technical_reports import (
            render_technical_csv,
            render_technical_html,
            render_technical_markdown,
        )

        _, report_dict = _run_report_payload(rid)
        fmt = format.lower().strip()
        if fmt == "csv":
            body = render_technical_csv(report_dict)
            media = "text/csv; charset=utf-8"
            ext = "csv"
        elif fmt == "html":
            body = render_technical_html(report_dict)
            media = "text/html; charset=utf-8"
            ext = "html"
        elif fmt == "json":
            body = json.dumps(report_dict, indent=2) + "\n"
            media = "application/json; charset=utf-8"
            ext = "json"
        else:
            body = render_technical_markdown(report_dict)
            media = "text/markdown; charset=utf-8"
            ext = "md"
        headers = (
            {"Content-Disposition": f'attachment; filename="technical-report-{rid[:8]}.{ext}"'}
            if download
            else {}
        )
        return Response(content=body, media_type=media, headers=headers)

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
                "cwd": p["root"], "command_text": f"report ({path.name})",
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

        target = checked_path(project(pid), path, write=True)
        if not target.is_file():
            return {"entries": []}
        return BaselineFile.from_dict(json.loads(target.read_text(encoding="utf-8"))).to_dict()

    @app.post("/api/v1/projects/{pid}/baseline/waive")
    def waive_to_baseline(pid: str, body: WaiveFindingsInput):
        from odoo_migrator.baseline.models import BaselineEntry, BaselineFile
        from odoo_migrator.baseline.service import write_baseline_file

        p = project(pid)
        out_path = checked_path(p, body.output, write=True)
        clean_reason = body.reason.strip() or "Reviewed / Ignored"

        merged: dict[str, BaselineEntry] = {}
        if out_path.exists():
            try:
                existing = BaselineFile.from_dict(json.loads(out_path.read_text(encoding="utf-8")))
                if (
                    existing.source_version == body.from_version
                    and existing.target_version == body.to_version
                    and (not body.config_fingerprint or existing.config_fingerprint == body.config_fingerprint)
                    and (not body.rule_set_fingerprint or existing.rule_set_fingerprint == body.rule_set_fingerprint)
                ):
                    for entry in existing.entries:
                        merged[entry.fingerprint] = entry
            except Exception:
                pass

        for item in body.findings:
            fp = str(item.get("fingerprint") or item.get("id") or "")
            if not fp:
                continue
            merged[fp] = BaselineEntry(
                fingerprint=fp,
                rule_id=str(item.get("rule_id") or ""),
                file_path=str(item.get("file_path") or ""),
                impact=str(item.get("impact") or "compatibility"),
                confidence=str(item.get("confidence") or "medium"),
                reason=clean_reason,
            )

        entries = sorted(merged.values(), key=lambda e: e.fingerprint)
        bf = BaselineFile(
            schema_version=1,
            source_version=body.from_version,
            target_version=body.to_version,
            config_fingerprint=body.config_fingerprint,
            rule_set_fingerprint=body.rule_set_fingerprint,
            entries=entries,
        )
        written = write_baseline_file(bf, out_path)
        return {"path": str(written), "entries_count": len(entries)}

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
