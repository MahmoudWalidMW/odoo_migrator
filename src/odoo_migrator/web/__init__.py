"""Localhost Web UI entrypoint."""
import argparse
import os
from pathlib import Path
import sys
import threading
import webbrowser


def launch(port=8765, no_open=False, data_dir=None):
    try:
        import uvicorn
        from .app import create_app
    except ImportError:
        print("Install web support with: pip install 'odoo-migrator[web]'")
        return 3
    if not 1 <= port <= 65535:
        print("Port must be between 1 and 65535.")
        return 3
    if not (Path(__file__).parent / "static/index.html").exists():
        print("Web assets missing. Run npm ci && npm run build in frontend/.")
        return 3
    app = create_app(data_dir, port=port)
    if not no_open:
        timer = threading.Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{port}"))
        timer.daemon = True
        timer.start()
    uvicorn.run(app, host="127.0.0.1", port=port)
    return 0


def main(argv=None) -> int:
    raw_argv = sys.argv[1:] if argv is None else list(argv)
    if raw_argv and raw_argv[0] == "--internal-worker":
        from .worker import run_worker

        return run_worker(raw_argv[1:])

    from odoo_migrator import __version__

    parser = argparse.ArgumentParser(prog="odoo-migrator", description="Odoo Migrator Web UI")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--port", type=int, default=int(os.environ.get("ODOO_MIGRATOR_PORT", "8765")))
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--data-dir", default=None)
    args = parser.parse_args(raw_argv)
    return launch(port=args.port, no_open=args.no_open, data_dir=args.data_dir)
