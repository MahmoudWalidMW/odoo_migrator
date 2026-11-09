"""One serial subprocess worker. Only the child changes working directory."""
import argparse
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import sys

from odoo_migrator.config import load_config, merge_cli_overrides
from odoo_migrator.operations import default_index_cache_path, execute
from odoo_migrator.rules.registry import compute_rule_set_fingerprint
from odoo_migrator.rules import get_starter_rule_registry
from odoo_migrator.analysis import resolve_configured_target_index
from odoo_migrator.target_index.cache import get_target_index_fingerprint
from odoo_migrator.fixers.models import compute_source_digest
from .store import Store, now


def context_digest(options):
    cfg = merge_cli_overrides(load_config(options.get("config")), options)
    index = resolve_configured_target_index(cfg, options.get("cache_path") or default_index_cache_path(cfg, options))
    payload = {
        "config": asdict(cfg),
        "rules": compute_rule_set_fingerprint(get_starter_rule_registry().active(cfg.migration.from_version, cfg.migration.to_version)),
        "index": get_target_index_fingerprint(index.data if index else None),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def perform(store, run):
    def progress(update):
        current = store.get("runs", run["id"])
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
        # Re-simulate and compare complete candidates before any mutation.
        fresh = execute("fix", {**options, "safe": False, "propose": True}, progress=progress)
        selected_paths = set(options.get("files") or [])
        expected_diffs = [
            item for item in expected["diffs"]
            if not selected_paths or item["file_path"] in selected_paths
        ]
        if fresh["diffs"] != expected_diffs:
            raise ValueError("Fix candidates changed. Generate a new preview.")
    result = execute(run["command"], options, progress=progress)
    if run["command"] == "fix" and options.get("propose"):
        result["context_digest"] = context_digest(options)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("data_dir")
    parser.add_argument("run_id")
    args = parser.parse_args()
    store = Store(args.data_dir)
    run = store.get("runs", args.run_id)
    try:
        result = perform(store, run)
    except Exception as exc:
        result = {"exit_code": 3, "error": str(exc)}
    store.save_result(run["id"], result)
    run.update(state="failed" if result["exit_code"] in (3, 4) else "completed",
               exit_code=result["exit_code"], finished_at=now())
    if run.get("progress"):
        run["progress"]["state"] = run["state"]
    run["events"].append({"at": now(), "message": result.get("error", f"Finished with exit code {result['exit_code']}")})
    store.put("runs", run)


if __name__ == "__main__":
    main()
