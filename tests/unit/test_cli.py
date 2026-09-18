"""Unit tests for odoo-migrator CLI."""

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


def test_cli_main_no_args(capsys):
    ret = main([])
    assert ret == 0
    captured = capsys.readouterr()
    assert "usage:" in captured.out
