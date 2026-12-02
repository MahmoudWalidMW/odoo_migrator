"""Integration tests for Target Source Index using real local Odoo 19 source code."""

from pathlib import Path
import pytest

from odoo_migrator.target_index.builder import build_target_index
from odoo_migrator.target_index.models import InheritanceCertainty, SourceOrigin

import os

_DEFAULT_COMMUNITY = Path.home() / "odoo_workspace" / "odoo_versions" / "v19" / "odoo19"
_DEFAULT_ENTERPRISE = Path.home() / "odoo_workspace" / "odoo_versions" / "v19" / "enterprise-19.0"

COMMUNITY_PATH = Path(os.environ.get("ODOO_COMMUNITY_PATH", str(_DEFAULT_COMMUNITY)))
ENTERPRISE_PATH = Path(os.environ.get("ODOO_ENTERPRISE_PATH", str(_DEFAULT_ENTERPRISE)))


@pytest.mark.odoo_source
def test_real_odoo19_target_source_index(tmp_path: Path):
    if not COMMUNITY_PATH.exists() or not COMMUNITY_PATH.is_dir():
        pytest.skip(f"Odoo 19 Community source tree not found at {COMMUNITY_PATH}")

    ent_path = ENTERPRISE_PATH if (ENTERPRISE_PATH.exists() and ENTERPRISE_PATH.is_dir()) else None
    cache_file = tmp_path / "test_real_odoo19_cache.json"

    index = build_target_index(
        community_root=COMMUNITY_PATH,
        enterprise_root=ent_path,
        cache_path=cache_file,
    )

    # 1. Verify core modules indexed
    assert index.has_module("base")
    assert index.modules["base"].origin == SourceOrigin.COMMUNITY

    if ent_path:
        # Enterprise should have modules indexed
        ent_modules = [m for m in index.modules.values() if m.origin == SourceOrigin.ENTERPRISE]
        assert len(ent_modules) > 0

    # 2. Verify fundamental models exist
    assert index.has_model("res.partner")
    assert index.has_model("res.users")
    assert index.has_model("ir.ui.view")

    # 3. Verify fields with evidence
    has_name, cert_name, defs_name = index.model_has_field("res.partner", "name")
    assert has_name is True
    assert cert_name in (InheritanceCertainty.DIRECTLY_DECLARED, InheritanceCertainty.STATICALLY_INHERITED)
    assert len(defs_name) >= 1
    assert defs_name[0].location.file_path != ""

    # 4. Verify fundamental XML IDs and Views
    assert index.has_xmlid("base.view_partner_form")
    view_partner = index.get_view("base.view_partner_form")
    assert view_partner is not None
    assert view_partner.model == "res.partner"
    assert "<form" in view_partner.arch

    # 5. Verify cache written and readable
    assert cache_file.exists()
    assert cache_file.stat().st_size > 1000
