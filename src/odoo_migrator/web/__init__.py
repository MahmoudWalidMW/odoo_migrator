"""Optional localhost UI; importing the CLI never imports the web dependencies."""
from pathlib import Path
import os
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
