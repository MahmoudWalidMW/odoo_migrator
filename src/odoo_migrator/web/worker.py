"""One serial subprocess worker. Only the child changes working directory."""

import argparse
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from odoo_migrator.analysis import resolve_configured_target_index
from odoo_migrator.config import load_config, merge_cli_overrides
from odoo_migrator.fixers.models import compute_source_digest
from odoo_migrator.operations import default_index_cache_path, execute, fix_operation
from odoo_migrator.rules import get_starter_rule_registry
from odoo_migrator.rules.registry import compute_rule_set_fingerprint
from odoo_migrator.target_index.cache import get_target_index_fingerprint
from .store import Store, now


class _RunCancelledError(RuntimeError):
    """Raised inside worker when user cancels an active run."""


def context_digest(options: dict[str, Any]) -> str:
    cfg = merge_cli_overrides(load_config(options.get("config")), options)
    index = resolve_configured_target_index(cfg, options.get("cache_path") or default_index_cache_path(cfg, options))
    payload = {
        "config": asdict(cfg),
        "rules": compute_rule_set_fingerprint(
            get_starter_rule_registry().active(cfg.migration.from_version, cfg.migration.to_version)
        ),
        "index": get_target_index_fingerprint(index.data if index else None),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def perform(store: Store, run: dict[str, Any]) -> dict[str, Any]:
    def progress(update: dict[str, Any]) -> None:
        current = store.get("runs", run["id"])
        if current.get("state") == "cancelled":
            raise _RunCancelledError("Operation cancelled by user")
        current["progress"] = update
        store.put("runs", current)

    options = dict(run["options"])
    os.chdir(run["cwd"])
    if run["command"] == "fix" and options.get("safe"):
        preview = store.get("runs", run["preview_id"])
        if preview["project_id"] != run["project_id"] or preview["state"] != "completed":
            raise ValueError("Preview is unavailable")
        expected = store.result(preview["id"])
        if expected.get("context_digest") != context_digest(options):
            raise ValueError("Configuration, rules or target index changed. Generate a new preview.")
        for item in expected["diffs"]:
            if compute_source_digest(Path(item["file_path"]).read_bytes()) != item["original_digest"]:
                raise ValueError("Source changed since preview. Generate a new preview.")
        selected_paths = set(options.get("files") or [])
        expected_diffs = [
            item for item in expected["diffs"]
            if not selected_paths or item["file_path"] in selected_paths
        ]
        cfg = merge_cli_overrides(load_config(options.get("config")), options)
        return fix_operation(cfg, options, progress=progress, expected_diffs=expected_diffs)
    result = execute(run["command"], options, progress=progress)
    if run["command"] == "fix" and options.get("propose"):
        result["context_digest"] = context_digest(options)
    return result


def run_worker(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("data_dir")
    parser.add_argument("run_id")
    args = parser.parse_args(argv)
    store = Store(args.data_dir)
    run = store.get("runs", args.run_id)
    if run.get("state") == "cancelled":
        return 0
    try:
        result = perform(store, run)
    except _RunCancelledError:
        return 0
    except Exception as exc:
        result = {"exit_code": 3, "error": str(exc)}

    latest = store.get("runs", args.run_id)
    if latest.get("state") == "cancelled":
        return 0

    snap_files: list[dict[str, Any]] = []
    if latest.get("command") == "fix" and (latest.get("options") or {}).get("safe"):
        modified_set = set((result.get("accounting") or {}).get("files_modified") or ())
        for diff_item in result.get("diffs") or []:
            fpath = diff_item.get("file_path")
            if fpath and fpath in modified_set and "before" in diff_item and "after" in diff_item:
                snap_files.append({
                    "file_path": fpath,
                    "before": diff_item["before"],
                    "after_digest": compute_source_digest(diff_item["after"]),
                })
        if snap_files:
            store.save_snapshot(
                latest["id"],
                {
                    "run_id": latest["id"],
                    "project_id": latest.get("project_id", ""),
                    "created_at": now(),
                    "files": snap_files,
                },
            )

    store.save_result(latest["id"], result)
    latest = store.get("runs", args.run_id)
    if latest.get("state") == "cancelled":
        return 0
    latest.update(
        state="failed" if result["exit_code"] in (3, 4) else "completed",
        exit_code=result["exit_code"],
        finished_at=now(),
    )
    if snap_files:
        latest["can_rollback"] = True
        latest["rolled_back"] = False
    if latest.get("progress"):
        latest["progress"]["state"] = latest["state"]
    latest.setdefault("events", []).append(
        {"at": now(), "message": result.get("error", f"Finished with exit code {result['exit_code']}")}
    )
    store.put("runs", latest)
    if (
        latest.get("command") == "fix"
        and (latest.get("options") or {}).get("safe")
        and latest.get("preview_id")
        and (latest.get("state") == "failed" or not snap_files)
    ):
        try:
            prev = store.get("runs", latest["preview_id"])
            if prev.get("applied_run_id") in (None, latest.get("id")):
                prev["applied"] = False
                prev.pop("applied_run_id", None)
                store.put("runs", prev)
        except KeyError:
            pass
    if latest.get("project_id"):
        store.prune_project_runs(latest["project_id"])
    return 0


def main() -> None:
    raise SystemExit(run_worker())


if __name__ == "__main__":
    main()
