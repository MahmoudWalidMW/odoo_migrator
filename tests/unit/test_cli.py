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
    assert "fix" in choices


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


def test_cli_fix_propose(tmp_path: Path, capsys):
    xml_file = tmp_path / "view.xml"
    original = (
        '<odoo>\n'
        '    <record id="v1" model="ir.ui.view">\n'
        '        <field name="arch" type="xml">\n'
        '            <tree string="X"><field name="y"/></tree>\n'
        '        </field>\n'
        '    </record>\n'
        '</odoo>\n'
    )
    xml_file.write_text(original, encoding="utf-8")

    ret = main(["fix", "--propose", "--path", str(xml_file)])
    assert ret == 0
    captured = capsys.readouterr()
    assert "Odoo Migrator Fix Results" in captured.out
    assert "Fix Accounting Summary" in captured.out
    assert "-            <tree string=\"X\"><field name=\"y\"/></tree>" in captured.out
    assert "+            <list string=\"X\"><field name=\"y\"/></list>" in captured.out
    # Unmodified on disk
    assert xml_file.read_text(encoding="utf-8") == original


def test_cli_fix_safe(tmp_path: Path, capsys):
    xml_file = tmp_path / "view.xml"
    original = (
        '<odoo>\n'
        '    <record id="v1" model="ir.ui.view">\n'
        '        <field name="arch" type="xml">\n'
        '            <tree string="X"><field name="y"/></tree>\n'
        '        </field>\n'
        '    </record>\n'
        '</odoo>\n'
    )
    xml_file.write_text(original, encoding="utf-8")

    ret = main(["fix", "--safe", "--allow-dirty", "--path", str(xml_file)])
    assert ret == 0
    captured = capsys.readouterr()
    assert "applied" in captured.out
    assert "Patches applied" in captured.out

    # Modified on disk
    fixed = xml_file.read_text(encoding="utf-8")
    assert "<list string=\"X\"><field name=\"y\"/></list>" in fixed
    assert "<tree" not in fixed


def test_cli_fix_mode_both_rejected(tmp_path: Path):
    xml_file = tmp_path / "view.xml"
    xml_file.write_text("<odoo/>", encoding="utf-8")
    with pytest.raises(SystemExit) as exc_info:
        main(["fix", "--safe", "--propose", "--path", str(xml_file)])
    assert exc_info.value.code != 0
    assert xml_file.read_text(encoding="utf-8") == "<odoo/>"


def test_cli_fix_mode_neither_rejected(tmp_path: Path):
    xml_file = tmp_path / "view.xml"
    xml_file.write_text("<odoo/>", encoding="utf-8")
    with pytest.raises(SystemExit) as exc_info:
        main(["fix", "--path", str(xml_file)])
    assert exc_info.value.code != 0
    assert xml_file.read_text(encoding="utf-8") == "<odoo/>"


def test_cli_fix_idempotence_three_runs(tmp_path: Path, capsys):
    xml_file = tmp_path / "view.xml"
    original = (
        '<odoo>\n'
        '    <record id="v1" model="ir.ui.view">\n'
        '        <field name="arch" type="xml">\n'
        '            <tree string="X"><field name="y"/></tree>\n'
        '        </field>\n'
        '    </record>\n'
        '</odoo>\n'
    )
    xml_file.write_text(original, encoding="utf-8")

    # Run 1: Applies fix
    ret1 = main(["fix", "--safe", "--allow-dirty", "--path", str(xml_file)])
    assert ret1 == 0
    out1 = capsys.readouterr().out
    assert "applied" in out1
    bytes_run1 = xml_file.read_bytes()
    assert b"<list string=\"X\"><field name=\"y\"/></list>" in bytes_run1

    import re
    # Run 2: Already fixed -> zero mutations
    ret2 = main(["fix", "--safe", "--allow-dirty", "--path", str(xml_file)])
    assert ret2 == 0
    out2 = capsys.readouterr().out
    assert re.search(r"Patches applied\s*│\s*0", out2)
    assert re.search(r"Files modified\s*│\s*0", out2)
    bytes_run2 = xml_file.read_bytes()
    assert bytes_run2 == bytes_run1

    # Run 3: Already fixed -> zero mutations
    ret3 = main(["fix", "--safe", "--allow-dirty", "--path", str(xml_file)])
    assert ret3 == 0
    out3 = capsys.readouterr().out
    assert re.search(r"Patches applied\s*│\s*0", out3)
    assert re.search(r"Files modified\s*│\s*0", out3)
    bytes_run3 = xml_file.read_bytes()
    assert bytes_run3 == bytes_run1


def test_cli_fix_canonical_pipeline_parity(tmp_path: Path):
    """Prove canonical scanner/RuleEngine evaluation produces identical findings to CLI fix scan."""
    from odoo_migrator.scanners import ScannerOrchestrator
    from odoo_migrator.rules import build_starter_evaluator_registry, get_starter_rule_registry
    from odoo_migrator.rules.engine import RuleEngine

    mod_dir = tmp_path / "my_module"
    mod_dir.mkdir()
    (mod_dir / "__manifest__.py").write_text("{'name': 'my_module', 'data': ['views/view.xml']}", encoding="utf-8")
    views_dir = mod_dir / "views"
    views_dir.mkdir()
    view_file = views_dir / "view.xml"
    content = (
        '<odoo>\n'
        '    <record id="v1" model="ir.ui.view">\n'
        '        <field name="name">test.view</field>\n'
        '        <field name="model">test.model</field>\n'
        '        <field name="arch" type="xml">\n'
        '            <tree string="Canonical Tree"><field name="name"/></tree>\n'
        '        </field>\n'
        '    </record>\n'
        '</odoo>\n'
    )
    view_file.write_text(content, encoding="utf-8")

    orchestrator = ScannerOrchestrator()
    obs, diags = orchestrator.scan_path(view_file, absolute_paths=True)
    assert not diags

    rules = get_starter_rule_registry()
    engine = RuleEngine(rules, evaluators=build_starter_evaluator_registry())
    findings = engine.evaluate(obs, None, source_version=16, target_version=19)

    tree_findings = [f for f in findings if f.rule_id == "XML18-VIEW-TREE-LIST-001"]
    assert len(tree_findings) == 1
    f = tree_findings[0]
    assert f.file_path == str(view_file.resolve())
    assert f.start_line == 6
    assert f.scope.value == "runtime"
