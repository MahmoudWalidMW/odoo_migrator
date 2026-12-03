"""Durable local metadata, schema-versioned SQLite store, snapshots, and artifact lifecycle."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys
from typing import Any
import uuid

from odoo_migrator.fixers.atomic import atomic_write_text

SCHEMA_VERSION = 2
DEFAULT_MAX_RUNS_PER_PROJECT = 100


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def default_web_data_dir() -> Path:
    """Resolve OS-appropriate user-local application data directory (Windows/macOS/Linux)."""
    override = os.environ.get("ODOO_MIGRATOR_DATA_DIR")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = (
            os.environ.get("LOCALAPPDATA")
            or os.environ.get("APPDATA")
            or str(Path.home() / "AppData" / "Local")
        )
        return Path(base) / "odoo-migrator"
    if sys.platform == "darwin" and "XDG_DATA_HOME" not in os.environ:
        return Path.home() / "Library" / "Application Support" / "odoo-migrator"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "odoo-migrator"


def _validate_hex_id(identity: str) -> None:
    if len(identity) != 32 or any(c not in "0123456789abcdef" for c in identity):
        raise ValueError("Invalid artifact ID")


class Store:
    def __init__(self, root: str | Path | None = None, max_runs_per_project: int = DEFAULT_MAX_RUNS_PER_PROJECT):
        self.root = Path(root or default_web_data_dir()).expanduser().resolve()
        self.max_runs_per_project = max(10, int(max_runs_per_project))
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "artifacts").mkdir(exist_ok=True)
        (self.root / "snapshots").mkdir(exist_ok=True)
        self._init_and_migrate_schema()

    def _init_and_migrate_schema(self) -> None:
        with self.connection() as db:
            try:
                db.execute("PRAGMA journal_mode=WAL")
            except sqlite3.OperationalError:
                pass
            db.execute("CREATE TABLE IF NOT EXISTS records (kind TEXT, id TEXT, data TEXT, PRIMARY KEY(kind,id))")
            db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
            row = db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
            current_version = int(row[0]) if row and str(row[0]).isdigit() else 1
            if current_version < 2:
                db.execute("CREATE INDEX IF NOT EXISTS idx_records_kind ON records(kind)")
            db.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    @property
    def schema_version(self) -> int:
        with self.connection() as db:
            row = db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
        return int(row[0]) if row and str(row[0]).isdigit() else 1

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.root / "web.sqlite3", timeout=30)
        try:
            with db:
                yield db
        finally:
            db.close()

    def put(self, kind: str, data: dict[str, Any]) -> dict[str, Any]:
        data = dict(data)
        data.setdefault("id", uuid.uuid4().hex)
        data.setdefault("created_at", now())
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO records VALUES (?, ?, ?)", (kind, data["id"], json.dumps(data)))
        return data

    def get(self, kind: str, identity: str) -> dict[str, Any]:
        with self.connection() as db:
            row = db.execute("SELECT data FROM records WHERE kind=? AND id=?", (kind, identity)).fetchone()
        if row is None:
            raise KeyError(f"{kind} not found")
        return json.loads(row[0])

    def list(self, kind: str) -> list[dict[str, Any]]:
        with self.connection() as db:
            rows = db.execute("SELECT data FROM records WHERE kind=?", (kind,)).fetchall()
        return sorted((json.loads(r[0]) for r in rows), key=lambda d: d["created_at"], reverse=True)

    def delete(self, kind: str, identity: str) -> None:
        with self.connection() as db:
            db.execute("DELETE FROM records WHERE kind=? AND id=?", (kind, identity))
        if kind == "runs":
            self._unlink_run_files(identity)

    def _unlink_run_files(self, identity: str) -> None:
        try:
            _validate_hex_id(identity)
        except ValueError:
            return
        for sub in ("artifacts", "snapshots"):
            f = self.root / sub / f"{identity}.json"
            if f.exists():
                try:
                    f.unlink()
                except OSError:
                    pass

    def delete_project_data(self, project_id: str) -> int:
        """Delete a project record along with all its run records, artifacts, and snapshots."""
        removed_runs = 0
        for run in self.list("runs"):
            if run.get("project_id") == project_id:
                self.delete("runs", run["id"])
                removed_runs += 1
        self.delete("projects", project_id)
        return removed_runs

    def prune_project_runs(self, project_id: str, max_runs: int | None = None) -> int:
        """Prune oldest terminal runs and their artifacts/snapshots beyond retention limit."""
        limit = self.max_runs_per_project if max_runs is None else max(1, int(max_runs))
        try:
            proj = self.get("projects", project_id)
        except KeyError:
            proj = {}
        protected_ids = set(((proj.get("workflow") or {}).get("runs") or {}).values())

        project_runs = [r for r in self.list("runs") if r.get("project_id") == project_id]
        # Preserve the latest un-rolled-back safe fix snapshot so One-Click Rollback remains available
        for r in project_runs:
            if r.get("can_rollback") and not r.get("rolled_back"):
                protected_ids.add(r["id"])
                break

        if len(project_runs) <= limit:
            return 0

        pruned = 0
        # Iterate from oldest to newest among overflow candidates
        for run in reversed(project_runs[limit:]):
            rid = run.get("id", "")
            if not rid or rid in protected_ids:
                continue
            if run.get("state") in ("queued", "running"):
                continue
            self.delete("runs", rid)
            pruned += 1
        return pruned

    def prune_orphan_files(self) -> int:
        """Remove orphaned artifact or snapshot JSON files not backed by a run record."""
        known_run_ids = {r["id"] for r in self.list("runs") if "id" in r}
        removed = 0
        for sub in ("artifacts", "snapshots"):
            folder = self.root / sub
            if not folder.is_dir():
                continue
            for item in folder.glob("*.json"):
                stem = item.stem
                if len(stem) == 32 and all(c in "0123456789abcdef" for c in stem) and stem not in known_run_ids:
                    try:
                        item.unlink()
                        removed += 1
                    except OSError:
                        pass
        return removed

    def artifact(self, identity: str) -> Path:
        _validate_hex_id(identity)
        return self.root / "artifacts" / f"{identity}.json"

    def save_result(self, identity: str, result: dict[str, Any]) -> None:
        atomic_write_text(self.artifact(identity), json.dumps(result, indent=2, default=str))

    def result(self, identity: str) -> dict[str, Any]:
        return json.loads(self.artifact(identity).read_text(encoding="utf-8"))

    def snapshot_path(self, identity: str) -> Path:
        _validate_hex_id(identity)
        return self.root / "snapshots" / f"{identity}.json"

    def save_snapshot(self, identity: str, snapshot: dict[str, Any]) -> None:
        atomic_write_text(self.snapshot_path(identity), json.dumps(snapshot, indent=2, default=str))

    def load_snapshot(self, identity: str) -> dict[str, Any]:
        return json.loads(self.snapshot_path(identity).read_text(encoding="utf-8"))
