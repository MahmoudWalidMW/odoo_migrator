"""Unit tests for odoo-migrator CLI."""

from pathlib import Path
import pytest
from odoo_migrator.cli import create_parser, main


def test_cli_parser_help():
    parser = create_parser()
    assert parser.prog == "odoo-migrator"
    subparsers_actions = [
        action for action in parser._actions
        if action.dest == "command"
    ]
    assert len(subparsers_actions) == 1
    choices = subparsers_actions[0].choices
    assert "doctor" in choices
    assert "index" in choices
    assert "scan" in choices
    assert "report" in choices
    assert "explain" in choices


def test_cli_main_help(capsys):
    with pytest.raises(SystemExit) as exc_info:
        main(["--help"])
    assert exc_info.value.code == 0
    captured = capsys.readouterr()
    assert "odoo-migrator" in captured.out
    assert "doctor" in captured.out
    assert "index" in captured.out


def test_cli_main_no_args(capsys):
    ret = main([])
    assert ret == 0
    captured = capsys.readouterr()
    assert "usage:" in captured.out


def test_cli_index_command(tmp_path: Path):
    c_root = tmp_path / "community"
    c_root.mkdir()
    mod = c_root / "addons" / "test_mod"
    mod.mkdir(parents=True)
    (mod / "__manifest__.py").write_text("{'name': 'Test Mod'}")

    cache_file = tmp_path / "cache.json"

    ret = main([
        "index",
        "--community-path", str(c_root),
        "--cache", str(cache_file),
    ])
    assert ret == 0
    assert cache_file.exists()
