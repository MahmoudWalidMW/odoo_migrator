"""Integration tests enforcing strict offline operation and network-free execution."""

from pathlib import Path
import socket
import sys
import pytest

from odoo_migrator.doctor import run_doctor
from odoo_migrator.operations import execute


@pytest.fixture
def block_network(monkeypatch):
    """Fixture that forbids all socket connections and socket creation."""
    def guarded_socket(*args, **kwargs):
        raise RuntimeError("Network access is strictly forbidden in odoo-migrator runtime!")

    monkeypatch.setattr(socket, "socket", guarded_socket)
    monkeypatch.setattr(socket, "create_connection", guarded_socket)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_socket)


def test_core_runtime_never_imports_network_libraries():
    """Verify runtime does not import requests, httpx, urllib.request, or openai in a clean process."""
    import subprocess

    script = (
        "import sys; "
        "import odoo_migrator.web, odoo_migrator.analysis, odoo_migrator.doctor, odoo_migrator.operations; "
        "forbidden = ['requests', 'httpx', 'urllib.request', 'openai']; "
        "loaded = [m for m in forbidden if m in sys.modules]; "
        "assert not loaded, f'Forbidden modules loaded: {loaded}'"
    )
    proc = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr or proc.stdout


def test_offline_doctor_scan_and_report(tmp_path: Path, block_network):
    """
    Test doctor, scan skeleton, and report under strict network-blocked conditions.
    """
    # Create valid addon test structure
    addons_dir = tmp_path / "custom_addons"
    addons_dir.mkdir()
    mod_dir = addons_dir / "sample_mod"
    mod_dir.mkdir()
    (mod_dir / "__manifest__.py").write_text("{'name': 'Sample Module', 'version': '16.0.1.0'}")
    (mod_dir / "__init__.py").write_text("# init")

    report_file = tmp_path / "report.json"
    config_file = tmp_path / "odoo-migrator.toml"
    config_content = f"""
    [project]
    addons_paths = ["{addons_dir}"]

    [migration]
    from_version = 16
    to_version = 19

    [output]
    json_report = "{report_file}"
    """
    config_file.write_text(config_content, encoding="utf-8")

    # 1. Test doctor execution offline
    doc_report = run_doctor(config_file)
    assert doc_report.is_healthy is True

    res_doctor = execute("doctor", {"config": str(config_file)})
    assert res_doctor["exit_code"] == 0

    # 2. Test scan skeleton execution offline
    res_scan = execute("scan", {"config": str(config_file)})
    assert res_scan["exit_code"] == 0
    assert report_file.exists()

    # 3. Test report execution offline
    res_report = execute("report", {"input_file": str(report_file)})
    assert res_report["exit_code"] == 0
