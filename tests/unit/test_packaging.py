"""Unit tests for Phase 7 packaging, artifact integrity, sdist self-test, and leak audits."""

import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tomllib
import zipfile
import pytest

import odoo_migrator

FORBIDDEN_LEAK_PATTERNS = (
    "/home/" + "mahmoudwalid/",
    "/home/" + "odoo/",
    "odoo_" + "workspace/odoo_versions",
    "odoo_" + "migrator_v2_plan",
    "." + "agent",
    "BEGIN " + "RSA PRIVATE KEY",
    "BEGIN " + "OPENSSH PRIVATE KEY",
)


def test_single_source_version() -> None:
    """Canonical version is single-sourced from odoo_migrator.__version__."""
    assert odoo_migrator.__version__ == "0.1.1"

    pyproject_text = Path("pyproject.toml").read_text(encoding="utf-8")
    parsed = tomllib.loads(pyproject_text)
    # Dynamic versioning configured
    assert "version" in parsed.get("project", {}).get("dynamic", [])
    assert parsed.get("tool", {}).get("setuptools", {}).get("dynamic", {}).get("version", {}).get("attr") == "odoo_migrator.__version__"
    # No static version literal in [project]
    assert "version" not in parsed.get("project", {})


def _build_artifacts(dist_dir: Path) -> tuple[Path, Path]:
    build_script = (
        "import shutil\n"
        "import setuptools.build_meta as bm\n"
        "import sys\n"
        "shutil.rmtree('build', ignore_errors=True)\n"
        "dist_dir = sys.argv[1]\n"
        "whl = bm.build_wheel(dist_dir)\n"
        "sdist = bm.build_sdist(dist_dir)\n"
        "print(whl)\n"
        "print(sdist)\n"
    )
    res = subprocess.run(
        [sys.executable, "-c", build_script, str(dist_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"Subprocess build failed: {res.stderr}"

    ver = odoo_migrator.__version__
    wheel_path = dist_dir / f"odoo_migrator-{ver}-py3-none-any.whl"
    sdist_path = dist_dir / f"odoo_migrator-{ver}.tar.gz"
    assert wheel_path.exists()
    assert sdist_path.exists()
    return wheel_path, sdist_path


def test_packaging_build_and_contents(tmp_path: Path) -> None:
    """Wheel contains only runtime code; sdist contains complete source and test regression corpus."""
    ver = odoo_migrator.__version__
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    wheel_path, sdist_path = _build_artifacts(dist_dir)

    # 1. Wheel Contents Audit: runtime package only, strictly NO tests
    with zipfile.ZipFile(wheel_path, "r") as zf:
        namelist = zf.namelist()
        for name in namelist:
            assert name.startswith("odoo_migrator/") or name.startswith(f"odoo_migrator-{ver}.dist-info/"), (
                f"Unexpected entry in wheel: {name}"
            )
            assert not name.startswith("tests/"), f"Test files leaked into wheel: {name}"
            assert not name.startswith("devtools/"), f"Devtools leaked into wheel: {name}"
            assert "campaign" not in name.lower(), f"Campaign tool leaked into wheel: {name}"
            assert "__pycache__" not in name, f"Bytecode cache leaked into wheel: {name}"
            assert not name.startswith(".git"), f"Git files leaked into wheel: {name}"
            assert not name.startswith(".venv"), f"Venv leaked into wheel: {name}"

        # Entry points
        ep = zf.read(f"odoo_migrator-{ver}.dist-info/entry_points.txt").decode("utf-8")
        assert "odoo-migrator = odoo_migrator.web:main" in ep
        assert "devtools" not in ep
        assert "campaign" not in ep.lower()

        # Metadata checks
        meta = zf.read(f"odoo_migrator-{ver}.dist-info/METADATA").decode("utf-8")
        assert "Name: odoo-migrator" in meta
        assert f"Version: {ver}" in meta
        assert "Requires-Python: >=3.11" in meta
        assert "Requires-Dist: fastapi" in meta
        assert "Requires-Dist: lxml" in meta
        assert "Requires-Dist: libcst" in meta

    # 2. Sdist Contents Audit: complete reproducibility corpus
    with tarfile.open(sdist_path, "r:gz") as tf:
        sdist_names = tf.getnames()
        # Essential top-level files
        assert any(n.endswith("pyproject.toml") for n in sdist_names)
        assert any(n.endswith("README.md") for n in sdist_names)
        assert any(n.endswith("src/odoo_migrator/__init__.py") for n in sdist_names)

        # Development-only campaign tools and artifacts MUST NOT be in sdist
        for name in sdist_names:
            assert "/devtools/" not in name and not name.endswith("/devtools"), (
                f"Devtools leaked into sdist: {name}"
            )
            assert "AGENT_CAMPAIGN.md" not in name, (
                f"AGENT_CAMPAIGN.md leaked into sdist: {name}"
            )
            assert "/tests/unit/campaign" not in name, (
                f"Campaign tests leaked into sdist: {name}"
            )
            assert "/.odoo-migrator/campaigns" not in name and "/.odoo-migrator/campaign_env.toml" not in name, (
                f"Campaign runtime directory leaked into sdist: {name}"
            )

        # Regression corpus requirements
        required_dirs = [
            "tests/unit",
            "tests/integration",
            "tests/fixtures/incidents",
            "tests/fixtures/negative_corpus",
            "tests/fixtures/mutation_safety",
            "tests/fixtures/benchmarks",
            "tests/golden",
        ]
        for req in required_dirs:
            matching = [n for n in sdist_names if req in n]
            assert len(matching) > 0, f"Sdist is missing required test directory: {req}"

        # Sdist PKG-INFO
        pkg_info_name = [n for n in sdist_names if n.endswith("PKG-INFO")][0]
        f = tf.extractfile(pkg_info_name)
        assert f is not None
        pkg_info = f.read().decode("utf-8")
        assert "Name: odoo-migrator" in pkg_info
        assert f"Version: {ver}" in pkg_info


def test_sdist_self_test_extraction(tmp_path: Path) -> None:
    """Extract sdist outside repository and verify reproducibility and independent execution."""
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    _, sdist_path = _build_artifacts(dist_dir)

    extract_dir = tmp_path / "extracted"
    extract_dir.mkdir()

    with tarfile.open(sdist_path, "r:gz") as tf:
        tf.extractall(extract_dir)

    root_entries = list(extract_dir.iterdir())
    assert len(root_entries) == 1
    extracted_root = root_entries[0]

    # Verify pyproject.toml parses cleanly
    pyproject_file = extracted_root / "pyproject.toml"
    assert pyproject_file.exists()
    parsed_cfg = tomllib.loads(pyproject_file.read_text(encoding="utf-8"))
    assert parsed_cfg["project"]["name"] == "odoo-migrator"

    # Verify test corpus paths exist
    assert (extracted_root / "tests/unit").is_dir()
    assert (extracted_root / "tests/integration").is_dir()
    assert (extracted_root / "tests/fixtures/incidents").is_dir()
    assert (extracted_root / "tests/golden").is_dir()

    # Verify incident metadata loads
    incidents_dir = extracted_root / "tests/fixtures/incidents"
    incident_tomls = list(incidents_dir.glob("*/metadata.toml"))
    assert len(incident_tomls) >= 8
    for inc_toml in incident_tomls:
        meta_data = tomllib.loads(inc_toml.read_text(encoding="utf-8"))
        assert "id" in meta_data
        assert "provenance" in meta_data

    # Verify golden reports exist
    assert (extracted_root / "tests/golden/clean_odoo19_report.json").exists()
    assert (extracted_root / "tests/golden/migrated_live_report.json").exists()

    # Run isolated pytest on domain tests inside extracted sdist
    env = dict(os.environ)
    env["PYTHONPATH"] = str(extracted_root / "src")
    res = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/unit/test_domain.py"],
        cwd=extracted_root,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert res.returncode == 0, f"Extracted sdist pytest failed: {res.stderr}\n{res.stdout}"


def test_artifact_text_content_leak_audit(tmp_path: Path) -> None:
    """Inspect all text members of wheel and sdist for private paths and token leaks."""
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    wheel_path, sdist_path = _build_artifacts(dist_dir)

    text_extensions = (
        ".py", ".toml", ".txt", ".xml", ".json", ".md", ".js", ".cfg",
        "METADATA", "PKG-INFO", "entry_points.txt", "SOURCES.txt",
    )

    inspected_wheel_count = 0
    with zipfile.ZipFile(wheel_path, "r") as zf:
        for info in zf.infolist():
            if any(info.filename.endswith(ext) for ext in text_extensions):
                content = zf.read(info.filename).decode("utf-8", errors="replace")
                inspected_wheel_count += 1
                for forbidden in FORBIDDEN_LEAK_PATTERNS:
                    assert forbidden not in content, (
                        f"Leak detected in wheel member '{info.filename}': found '{forbidden}'"
                    )

    assert inspected_wheel_count >= 20, f"Expected at least 20 text members in wheel, inspected {inspected_wheel_count}"

    inspected_sdist_count = 0
    with tarfile.open(sdist_path, "r:gz") as tf:
        for member in tf.getmembers():
            if member.isfile() and any(member.name.endswith(ext) for ext in text_extensions):
                f = tf.extractfile(member)
                if f is not None:
                    content = f.read().decode("utf-8", errors="replace")
                    inspected_sdist_count += 1
                    for forbidden in FORBIDDEN_LEAK_PATTERNS:
                        assert forbidden not in content, (
                            f"Leak detected in sdist member '{member.name}': found '{forbidden}'"
                        )

    assert inspected_sdist_count >= 50, f"Expected at least 50 text members in sdist, inspected {inspected_sdist_count}"
