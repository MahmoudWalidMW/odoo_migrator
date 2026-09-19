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


def test_cli_explain_valid_rules(capsys):
    for rule_id in ("PY16-DECO-API-ONE-001", "XML17-VIEW-ATTRS-001", "MAN19-DEP-MISSING-001", "JS17-LEGACY-DEFINE-001"):
        ret = main(["explain", rule_id])
        assert ret == 0
        captured = capsys.readouterr()
        assert rule_id in captured.out
        assert "Rule ID" in captured.out
        assert "Explanation (Why)" in captured.out
        assert "Impact" in captured.out
        assert "Confidence" in captured.out
        assert "Fix Policy" in captured.out
        assert "Evidence Requirements" in captured.out
        assert "Positive Fixtures" in captured.out
        assert "Negative Fixtures" in captured.out


def test_cli_explain_unknown_rule(capsys):
    ret = main(["explain", "NON_EXISTENT_RULE_XYZ"])
    assert ret == 1
    captured = capsys.readouterr()
    assert "Unknown rule ID" in captured.out
