"""Serial durable run queue with no shell execution."""
import os
from pathlib import Path
import subprocess
import sys
import threading

from .store import now


class RunQueue:
    def __init__(self, store):
        self.store = store
        self.stop = threading.Event()
        self.lock = threading.RLock()
        self.thread = None
        self.process = None

    def start(self):
        for run in self.store.list("runs"):
            if run["state"] in ("running", "queued"):
                run.update(state="interrupted", finished_at=now())
                self.store.put("runs", run)
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def loop(self):
        while not self.stop.wait(0.2):
            with self.lock:
                pending = [r for r in reversed(self.store.list("runs")) if r["state"] == "queued"]
                if not pending:
                    continue
                run = pending[0]
                run.update(state="running", started_at=now())
                run["events"].append({"at": now(), "message": f"Running {run['command']}"})
                self.store.put("runs", run)
            env = dict(os.environ)
            env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2]) + os.pathsep + env.get("PYTHONPATH", "")
            with open(os.devnull, "w") as log:
                self.process = subprocess.Popen(
                    [sys.executable, "-m", "odoo_migrator.web.worker", str(self.store.root), run["id"]],
                    env=env, stdout=log, stderr=log,
                )
                self.process.wait()
            current = self.store.get("runs", run["id"])
            if current["state"] == "running":
                current.update(state="interrupted", finished_at=now())
                current["events"].append({"at": now(), "message": "Worker exited before recording its result"})
                self.store.put("runs", current)
            self.process = None

    def close(self):
        self.stop.set()
        # Finish the current atomic operation; queued work is not started.
        if self.thread:
            self.thread.join()
