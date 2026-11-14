"""Architectural boundary and safety contract tests."""

import ast
from pathlib import Path

SRC_ROOT = Path(__file__).resolve().parents[2] / "src" / "odoo_migrator"


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.add(node.module)
    return imports


def test_domain_layer_never_imports_fixers_or_rules():
    for py_file in (SRC_ROOT / "domain").rglob("*.py"):
        mods = _imported_modules(py_file)
        bad = [m for m in mods if m.startswith("odoo_migrator.fixers") or m.startswith("odoo_migrator.rules")]
        assert not bad, f"{py_file} has forbidden upward imports: {bad}"


def test_rules_layer_never_imports_fixers():
    for py_file in (SRC_ROOT / "rules").rglob("*.py"):
        mods = _imported_modules(py_file)
        bad = [m for m in mods if m.startswith("odoo_migrator.fixers")]
        assert not bad, f"{py_file} imports fixers layer: {bad}"


def test_rewriters_never_import_starter_rules():
    for py_file in (SRC_ROOT / "fixers" / "rewriters").rglob("*.py"):
        mods = _imported_modules(py_file)
        bad = [m for m in mods if m == "odoo_migrator.rules.starter_rules"]
        assert not bad, f"{py_file} imports starter_rules directly: {bad}"


def test_offline_core_never_imports_campaign_harness():
    core_dirs = (
        "domain",
        "discovery",
        "target_index",
        "scanners",
        "rules",
        "fixers",
        "validation",
        "baseline",
        "reporting",
        "migration_knowledge",
    )
    core_files = [
        SRC_ROOT / "analysis.py",
        SRC_ROOT / "config.py",
        SRC_ROOT / "doctor.py",
        SRC_ROOT / "operations.py",
    ]
    for d in core_dirs:
        core_files.extend((SRC_ROOT / d).rglob("*.py"))

    for py_file in core_files:
        mods = _imported_modules(py_file)
        bad = [m for m in mods if m == "odoo_migrator.campaign" or m.startswith("odoo_migrator.campaign.")]
        assert not bad, f"Offline core module {py_file} imports runtime campaign harness: {bad}"


def test_core_never_imports_network_libraries():
    forbidden = ("requests", "httpx", "urllib.request", "openai")
    for py_file in SRC_ROOT.rglob("*.py"):
        mods = _imported_modules(py_file)
        bad = [
            m for m in mods
            if any(m == pkg or m.startswith(f"{pkg}.") for pkg in forbidden)
        ]
        assert not bad, f"{py_file} imports forbidden network library: {bad}"


def test_safe_auto_rules_never_have_semantic_risk_and_match_allowlist():
    from odoo_migrator.domain.enums import FixPolicy, FixRisk
    from odoo_migrator.domain.safe_fix_allowlist import SAFE_FIX_ALLOWLIST
    from odoo_migrator.fixers.engine import get_default_fixer_registry
    from odoo_migrator.rules.starter_rules import get_starter_rule_registry

    rules = get_starter_rule_registry()
    fixer_registry = get_default_fixer_registry()
    for rule in rules.all_rules():
        if rule.fix_policy is FixPolicy.SAFE_AUTO:
            assert rule.fix_risk is FixRisk.MECHANICAL, (
                f"Rule {rule.rule_id} is SAFE_AUTO with non-mechanical risk {rule.fix_risk}"
            )
        if rule.rule_id in SAFE_FIX_ALLOWLIST:
            assert fixer_registry.get(rule.rule_id) is not None, (
                f"Allowlisted rule {rule.rule_id} has no registered fixer"
            )

