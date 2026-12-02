"""Serial durable run queue with cross-platform cancellation and frozen-binary worker support."""

import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
from typing import Any

from .store import Store, now


def is_frozen_executable() -> bool:
    """Return True when running inside a PyInstaller or Nuitka compiled binary."""
    return bool(getattr(sys, "frozen", False) or "__compiled__" in globals())


def build_worker_command_and_env(data_dir: Path | str, run_id: str) -> tuple[list[str], dict[str, str]]:
    """Build subprocess argv and env compatible with both Python interpreters and frozen binaries."""
    env = dict(os.environ)
    if is_frozen_executable():
        return [sys.executable, "--internal-worker", str(data_dir), str(run_id)], env

    src_candidate = Path(__file__).resolve().parents[2]
    if (src_candidate / "odoo_migrator" / "__init__.py").is_file():
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = str(src_candidate) + (os.pathsep + existing_pp if existing_pp else "")
    return [sys.executable, "-m", "odoo_migrator", "--internal-worker", str(data_dir), str(run_id)], env


def _terminate_worker_process(proc: subprocess.Popen[bytes]) -> None:
    """Safely terminate a running worker subprocess across Windows and POSIX."""
    if proc.poll() is not None:
        return
    try:
        if os.name != "nt":
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError, OSError):
                proc.terminate()
        else:
            proc.terminate()
        try:
            proc.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            if os.name != "nt":
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError, OSError):
                    proc.kill()
            else:
                proc.kill()
    except OSError:
        pass


class RunQueue:
    def __init__(self, store: Store):
        self.store = store
        self.stop = threading.Event()
        self.lock = threading.RLock()
        self.thread: threading.Thread | None = None
        self.process: subprocess.Popen[bytes] | None = None
        self.active_run_id: str | None = None

    def start(self) -> None:
        for run in self.store.list("runs"):
            if run["state"] in ("running", "queued"):
                run.update(state="interrupted", finished_at=now())
                self.store.put("runs", run)
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def cancel(self, run_id: str) -> dict[str, Any]:
        """Cancel a queued or actively running operation safely."""
        proc_to_stop: subprocess.Popen[bytes] | None = None
        with self.lock:
            run = self.store.get("runs", run_id)
            state = run.get("state")
            if state == "queued":
                run.update(state="cancelled", finished_at=now())
                run.setdefault("events", []).append({"at": now(), "message": "Cancelled while queued"})
                self.store.put("runs", run)
                return run
            if state == "running":
                run.update(state="cancelled", finished_at=now())
                run.setdefault("events", []).append({"at": now(), "message": "Cancelled by user"})
                self.store.put("runs", run)
                if self.active_run_id == run_id and self.process is not None:
                    proc_to_stop = self.process
            else:
                raise ValueError("Only queued or running operations can be cancelled")

        if proc_to_stop is not None:
            _terminate_worker_process(proc_to_stop)
        return self.store.get("runs", run_id)

    def loop(self) -> None:
        while not self.stop.wait(0.2):
            with self.lock:
                pending = [r for r in reversed(self.store.list("runs")) if r["state"] == "queued"]
                if not pending:
                    continue
                run = pending[0]
                run.update(state="running", started_at=now())
                run.setdefault("events", []).append({"at": now(), "message": f"Running {run['command']}"})
                self.store.put("runs", run)
                self.active_run_id = run["id"]

            cmd, env = build_worker_command_and_env(self.store.root, run["id"])
            popen_kwargs: dict[str, Any] = {
                "env": env,
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.PIPE,
            }
            if os.name != "nt":
                popen_kwargs["start_new_session"] = True
            else:
                creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                if creationflags:
                    popen_kwargs["creationflags"] = creationflags

            with self.lock:
                latest_before_spawn = self.store.get("runs", run["id"])
                if latest_before_spawn.get("state") != "running":
                    self.active_run_id = None
                    continue
                proc = subprocess.Popen(cmd, **popen_kwargs)
                self.process = proc

            _, stderr_bytes = proc.communicate()
            with self.lock:
                self.process = None
                self.active_run_id = None
                try:
                    current = self.store.get("runs", run["id"])
                except KeyError:
                    continue
                if current["state"] == "running":
                    stderr_tail = (stderr_bytes or b"").decode("utf-8", errors="replace").strip()[-1000:]
                    msg = (
                        f"Worker exited before recording its result: {stderr_tail}"
                        if stderr_tail
                        else "Worker exited before recording its result"
                    )
                    current.update(state="interrupted", finished_at=now())
                    current.setdefault("events", []).append({"at": now(), "message": msg})
                    self.store.put("runs", current)

    def close(self) -> None:
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=10.0)
            if self.thread.is_alive() and self.process is not None:
                _terminate_worker_process(self.process)
                self.thread.join(timeout=2.0)
