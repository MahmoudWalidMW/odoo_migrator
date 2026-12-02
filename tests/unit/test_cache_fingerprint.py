"""Unit tests verifying the hardened non-Git target source cache fingerprinting."""

from pathlib import Path
from odoo_migrator.target_index.cache import compute_content_fallback_fingerprint


def create_sample_tree(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    mod_dir = root / "addons" / "my_module"
    mod_dir.mkdir(parents=True)
    (mod_dir / "__manifest__.py").write_text("{'name': 'My Module'}", encoding="utf-8")

    models_dir = mod_dir / "models"
    models_dir.mkdir()
    (models_dir / "partner.py").write_text("class Partner: pass", encoding="utf-8")

    views_dir = mod_dir / "views"
    views_dir.mkdir()
    (views_dir / "partner_views.xml").write_text("<odoo><record/></odoo>", encoding="utf-8")


def test_fingerprint_unchanged_tree(tmp_path: Path):
    tree = tmp_path / "target_tree"
    create_sample_tree(tree)

    fp1 = compute_content_fallback_fingerprint(tree)
    fp2 = compute_content_fallback_fingerprint(tree)

    assert fp1 == fp2
    assert len(fp1) == 64


def test_fingerprint_changes_on_python_content_change(tmp_path: Path):
    tree = tmp_path / "target_tree"
    create_sample_tree(tree)
    fp_initial = compute_content_fallback_fingerprint(tree)

    # Modify python file
    py_file = tree / "addons" / "my_module" / "models" / "partner.py"
    py_file.write_text("class PartnerModified: pass", encoding="utf-8")

    fp_modified = compute_content_fallback_fingerprint(tree)
    assert fp_initial != fp_modified


def test_fingerprint_changes_on_xml_content_change(tmp_path: Path):
    tree = tmp_path / "target_tree"
    create_sample_tree(tree)
    fp_initial = compute_content_fallback_fingerprint(tree)

    # Modify xml file
    xml_file = tree / "addons" / "my_module" / "views" / "partner_views.xml"
    xml_file.write_text("<odoo><record id='new_id'/></odoo>", encoding="utf-8")

    fp_modified = compute_content_fallback_fingerprint(tree)
    assert fp_initial != fp_modified


def test_fingerprint_changes_on_manifest_change(tmp_path: Path):
    tree = tmp_path / "target_tree"
    create_sample_tree(tree)
    fp_initial = compute_content_fallback_fingerprint(tree)

    # Modify manifest
    mf_file = tree / "addons" / "my_module" / "__manifest__.py"
    mf_file.write_text("{'name': 'My Module v2', 'version': '19.0.2.0'}", encoding="utf-8")

    fp_modified = compute_content_fallback_fingerprint(tree)
    assert fp_initial != fp_modified


def test_fingerprint_changes_on_file_addition(tmp_path: Path):
    tree = tmp_path / "target_tree"
    create_sample_tree(tree)
    fp_initial = compute_content_fallback_fingerprint(tree)

    # Add a new python file
    new_py = tree / "addons" / "my_module" / "models" / "extra.py"
    new_py.write_text("class Extra: pass", encoding="utf-8")

    fp_modified = compute_content_fallback_fingerprint(tree)
    assert fp_initial != fp_modified


def test_fingerprint_changes_on_file_deletion(tmp_path: Path):
    tree = tmp_path / "target_tree"
    create_sample_tree(tree)
    fp_initial = compute_content_fallback_fingerprint(tree)

    # Delete python file
    py_file = tree / "addons" / "my_module" / "models" / "partner.py"
    py_file.unlink()

    fp_modified = compute_content_fallback_fingerprint(tree)
    assert fp_initial != fp_modified


def test_fingerprint_changes_on_file_rename(tmp_path: Path):
    tree = tmp_path / "target_tree"
    create_sample_tree(tree)
    fp_initial = compute_content_fallback_fingerprint(tree)

    # Rename xml file
    xml_file = tree / "addons" / "my_module" / "views" / "partner_views.xml"
    renamed = tree / "addons" / "my_module" / "views" / "partner_views_renamed.xml"
    xml_file.rename(renamed)

    fp_modified = compute_content_fallback_fingerprint(tree)
    assert fp_initial != fp_modified


def test_community_only_target_index_contract(tmp_path: Path):
    """
    Contract test proving:
    - Community-only target index is labeled 'community_only' in fingerprint/coverage.
    - is_complete_target is strictly False.
    - Target absence resolvers return UNKNOWN (never confirming target entity absence).
    """
    from odoo_migrator.target_index.builder import build_target_index
    from odoo_migrator.target_index.cache import get_target_index_fingerprint
    from odoo_migrator.rules.evaluation import EvaluationState, EvidenceState
    from odoo_migrator.rules.starter_rules import MAN19_MISSING_DEPEND, _eval_manifest_missing_dep
    from odoo_migrator.scanners.models import Observation
    from odoo_migrator.target_index.models import IndexCoverage, InheritanceCertainty

    comm_root = tmp_path / "odoo_community"
    create_sample_tree(comm_root)

    # Build target index with Community root only, even requesting is_complete_target=True
    index = build_target_index(
        community_root=comm_root,
        enterprise_root=None,
        is_complete_target=True,
    )

    # 1. Complete target is forced to False because Enterprise is absent
    assert index.metadata.is_complete_target is False

    # 2. Coverage is 'community_only'
    fp, coverage = get_target_index_fingerprint(index.data)
    assert coverage == "community_only"
    assert fp is not None
    assert ":" not in fp  # Only community hash, no enterprise component

    # 3. Model absence check cannot confirm absence; returns INCOMPLETE / UNKNOWN
    assert index.check_model_coverage() == IndexCoverage.INCOMPLETE
    exists, certainty, _ = index.model_has_field("crm.lead", "any_field")
    assert exists is False
    assert certainty == InheritanceCertainty.UNKNOWN

    obs = Observation(scanner="manifest", kind="MANIFEST_DEPENDS", module="custom", file="custom/__manifest__.py", scope="runtime", data={"value": ["crm_enterprise"]})
    eval_res = _eval_manifest_missing_dep(MAN19_MISSING_DEPEND, obs, target_index=index, context={})
    assert eval_res.state == EvaluationState.INSUFFICIENT_EVIDENCE
    assert eval_res.evidence[0].state == EvidenceState.UNKNOWN
