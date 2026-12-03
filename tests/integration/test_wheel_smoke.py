"""Integration tests for Phase 7 two-tier wheel smoke testing."""

from pathlib import Path
import site
import subprocess
import sys
import sysconfig
import venv
import pytest


def _active_site_packages() -> Path:
    """Locate the active Python environment's site-packages directory portably."""
    purelib = Path(sysconfig.get_path("purelib"))
    if purelib.is_dir():
        return purelib
    for candidate in site.getsitepackages():
        path = Path(candidate)
        if path.is_dir():
            return path
    for entry in sys.path:
        if "site-packages" in entry and Path(entry).is_dir():
            return Path(entry)
    raise RuntimeError(f"Could not locate active site-packages in sys.path: {sys.path}")


@pytest.fixture(scope="module")
def built_wheel(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build canonical wheel artifact once for smoke tests in isolated subprocess."""
    dist_dir = tmp_path_factory.mktemp("dist")
    build_script = (
        "import setuptools.build_meta as bm\n"
        "import sys\n"
        "dist_dir = sys.argv[1]\n"
        "print(bm.build_wheel(dist_dir))\n"
    )
    res = subprocess.run(
        [sys.executable, "-c", build_script, str(dist_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"Wheel build failed: {res.stderr}"
    wheel_name = res.stdout.strip().splitlines()[-1]
    wheel_path = dist_dir / wheel_name
    assert wheel_path.exists()
    return wheel_path


def _create_isolated_venv(venv_dir: Path) -> None:
    """Create an isolated venv and provision pip from the active Python environment without network or ensurepip."""
    venv.create(venv_dir, system_site_packages=False, with_pip=False)
    site_packages = list(venv_dir.glob("lib/python*/site-packages"))[0]
    curr_sp = _active_site_packages()
    for item in curr_sp.glob("pip*"):
        dest = site_packages / item.name
        if not dest.exists():
            dest.symlink_to(item)


def test_wheel_smoke_tier1_isolated_install(built_wheel: Path, tmp_path: Path) -> None:
    """Tier 1: Isolated wheel install into temp venv with --no-index --no-deps proving installability."""
    venv_dir = tmp_path / "venv_tier1"
    _create_isolated_venv(venv_dir)

    py_bin = venv_dir / "bin" / "python"
    migrator_bin = venv_dir / "bin" / "odoo-migrator"

    res = subprocess.run(
        [str(py_bin), "-m", "pip", "install", "--no-index", "--no-deps", str(built_wheel)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"pip install failed: {res.stderr}"
    assert migrator_bin.exists(), "CLI executable 'odoo-migrator' was not created in venv bin/"

    site_packages = list(venv_dir.glob("lib/python*/site-packages"))[0]
    pkg_dir = site_packages / "odoo_migrator"
    assert pkg_dir.is_dir(), f"Package directory not found in site-packages: {pkg_dir}"
    assert (pkg_dir / "__init__.py").exists()

    import odoo_migrator
    ver = odoo_migrator.__version__
    # Verify package metadata in isolation without executing dependencies
    check_meta = (
        "import importlib.metadata\n"
        "v = importlib.metadata.version('odoo-migrator')\n"
        "print('TIER1_VERSION:', v)\n"
        f"assert v == {ver!r}, f'Expected {ver}, got {{v}}'\n"
        "files = importlib.metadata.files('odoo-migrator')\n"
        "assert files is not None and len(files) > 0\n"
    )
    res_meta = subprocess.run([str(py_bin), "-c", check_meta], capture_output=True, text=True, check=False)
    assert res_meta.returncode == 0, f"Tier-1 metadata verification failed: {res_meta.stderr}"


def test_wheel_smoke_tier2_functional_cli(built_wheel: Path, tmp_path: Path) -> None:
    """Tier 2: Offline functional CLI smoke using wheel in pre-provisioned dependency environment."""
    venv_dir = tmp_path / "venv_tier2"
    _create_isolated_venv(venv_dir)

    site_packages = list(venv_dir.glob("lib/python*/site-packages"))[0]
    # Link pre-provisioned runtime dependencies (rich, lxml, libcst) from active Python environment
    curr_sp = str(_active_site_packages())
    (site_packages / "pre_provisioned.pth").write_text(curr_sp + "\n", encoding="utf-8")

    py_bin = venv_dir / "bin" / "python"
    migrator_bin = venv_dir / "bin" / "odoo-migrator"

    # Install built wheel
    res = subprocess.run(
        [str(py_bin), "-m", "pip", "install", "--no-index", "--no-deps", str(built_wheel)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"pip install failed: {res.stderr}"

    import odoo_migrator as _host_migrator
    ver = _host_migrator.__version__
    # Verify runtime location and metadata version
    check_code = (
        "import importlib.metadata\n"
        "import odoo_migrator\n"
        "print('MIGRATOR_PATH:', odoo_migrator.__file__)\n"
        "print('METADATA_VERSION:', importlib.metadata.version('odoo-migrator'))\n"
        "assert 'site-packages' in odoo_migrator.__file__\n"
        "assert '/src/odoo_migrator' not in odoo_migrator.__file__\n"
        f"assert odoo_migrator.__version__ == {ver!r}\n"
        f"assert importlib.metadata.version('odoo-migrator') == {ver!r}\n"
    )
    res_import = subprocess.run([str(py_bin), "-c", check_code], capture_output=True, text=True, check=False)
    assert res_import.returncode == 0, f"Import verification failed: {res_import.stderr}"

    # Setup isolated smoke workspace with valid addons dir and index cache for doctor
    smoke_ws = tmp_path / "smoke_workspace"
    smoke_ws.mkdir()
    (smoke_ws / "custom_addons").mkdir()
    repo_cache = Path(".odoo-migrator/cache/target-v19-index.json")
    if repo_cache.exists():
        ws_cache_dir = smoke_ws / ".odoo-migrator/cache"
        ws_cache_dir.mkdir(parents=True, exist_ok=True)
        import shutil
        shutil.copy(repo_cache, ws_cache_dir / "target-v19-index.json")

    # Verify Web UI entrypoint flags exit 0
    commands = [
        ["--version"],
        ["--help"],
    ]

    for cmd in commands:
        res_cmd = subprocess.run(
            [str(migrator_bin), *cmd],
            cwd=str(smoke_ws),
            capture_output=True,
            text=True,
            check=False,
        )
        assert res_cmd.returncode == 0, (
            f"Entrypoint '{cmd}' failed with code {res_cmd.returncode}:\n"
            f"STDOUT:\n{res_cmd.stdout}\nSTDERR:\n{res_cmd.stderr}"
        )
        if cmd == ["--version"]:
            assert ver in res_cmd.stdout

    # Verify core operations execute cleanly from the installed wheel
    op_check = subprocess.run(
        [
            str(py_bin),
            "-c",
            "from odoo_migrator.operations import execute; "
            "res = execute('doctor', {'addons_paths': ['custom_addons']}); "
            "assert res['exit_code'] == 0, res",
        ],
        cwd=str(smoke_ws),
        capture_output=True,
        text=True,
        check=False,
    )
    assert op_check.returncode == 0, f"Installed wheel operation check failed:\n{op_check.stderr}"


def test_active_site_packages_portable_without_dot_venv(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Ensure _active_site_packages resolves non-.venv environments such as hostedtoolcache."""
    hosted_sp = tmp_path / "opt" / "hostedtoolcache" / "Python" / "3.12.7" / "x64" / "lib" / "python3.12" / "site-packages"
    hosted_sp.mkdir(parents=True)
    monkeypatch.setattr(sysconfig, "get_path", lambda name: str(hosted_sp) if name == "purelib" else "")
    monkeypatch.setattr(sys, "path", [str(tmp_path), str(hosted_sp)])
    assert _active_site_packages() == hosted_sp
