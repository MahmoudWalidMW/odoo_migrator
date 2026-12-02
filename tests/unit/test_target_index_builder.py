"""Unit tests for TargetSourceIndex builder, query API, and caching."""

from pathlib import Path
from odoo_migrator.target_index.builder import build_target_index
from odoo_migrator.target_index.models import InheritanceCertainty, SourceOrigin


def create_fixture_target_tree(tmp_path: Path) -> tuple[Path, Path]:
    c_root = tmp_path / "odoo19_community"
    c_root.mkdir()
    e_root = tmp_path / "odoo19_enterprise"
    e_root.mkdir()

    # Community Module: base
    base_dir = c_root / "odoo" / "addons" / "base"
    base_dir.mkdir(parents=True)
    (base_dir / "__manifest__.py").write_text("""{
        'name': 'Base',
        'depends': [],
        'assets': {'web.assets_backend': ['base/static/src/base.js']}
    }""")
    (base_dir / "models").mkdir()
    (base_dir / "models" / "res_partner.py").write_text("""
from odoo import models, fields

class ResPartner(models.Model):
    _name = 'res.partner'
    name = fields.Char('Name', required=True)
    email = fields.Char('Email')

    def check_vat(self, vat_number):
        pass
""")
    (base_dir / "views").mkdir()
    (base_dir / "views" / "partner_views.xml").write_text("""<?xml version="1.0" encoding="utf-8"?>
<odoo>
    <record id="view_partner_form" model="ir.ui.view">
        <field name="name">res.partner.form</field>
        <field name="model">res.partner</field>
        <field name="arch" type="xml">
            <form string="Partner"><field name="name"/></form>
        </field>
    </record>
</odoo>""")

    # Community Module: mail
    mail_dir = c_root / "addons" / "mail"
    mail_dir.mkdir(parents=True)
    (mail_dir / "__manifest__.py").write_text("""{
        'name': 'Mail',
        'depends': ['base']
    }""")
    (mail_dir / "models").mkdir()
    (mail_dir / "models" / "mail_thread.py").write_text("""
from odoo import models, fields

class MailMessage(models.Model):
    _name = 'mail.message'
    res_id = fields.Integer()

class MailThread(models.AbstractModel):
    _name = 'mail.thread'
    message_ids = fields.One2many('mail.message', 'res_id', 'Messages')

    def message_post(self, body='', **kwargs):
        pass
""")
    # Inherit in mail
    (mail_dir / "models" / "res_partner.py").write_text("""
from odoo import models, fields

class ResPartnerMail(models.Model):
    _inherit = ['res.partner', 'mail.thread']

    channel_ids = fields.Many2many('mail.channel')
""")

    # Model with dynamic/unresolved parent
    (mail_dir / "models" / "dynamic_model.py").write_text("""
from odoo import models, fields

class DynamicModel(models.Model):
    _name = 'dynamic.model'
    _inherit = ['some.external.unindexed.model']

    title = fields.Char('Title')
""")

    # Enterprise Module: account_reports
    acct_dir = e_root / "account_reports"
    acct_dir.mkdir()
    (acct_dir / "__manifest__.py").write_text("""{
        'name': 'Accounting Reports',
        'depends': ['base', 'mail']
    }""")
    (acct_dir / "views").mkdir()
    (acct_dir / "views" / "report_views.xml").write_text("""<?xml version="1.0" encoding="utf-8"?>
<odoo>
    <record id="view_partner_form_inherit" model="ir.ui.view">
        <field name="name">res.partner.form.inherit</field>
        <field name="model">res.partner</field>
        <field name="inherit_id" ref="base.view_partner_form"/>
        <field name="arch" type="xml">
            <xpath expr="//field[@name='name']" position="after">
                <field name="email"/>
            </xpath>
        </field>
    </record>
</odoo>""")

    return c_root, e_root


def test_build_and_query_target_index(tmp_path: Path):
    c_root, e_root = create_fixture_target_tree(tmp_path)
    cache_file = tmp_path / "cache.json"

    index = build_target_index(
        community_root=c_root,
        enterprise_root=e_root,
        cache_path=cache_file,
    )

    # 1. Modules & dependencies
    assert index.has_module("base")
    assert index.has_module("mail")
    assert index.has_module("account_reports")
    assert index.modules["account_reports"].origin == SourceOrigin.ENTERPRISE
    assert index.module_dependencies("account_reports") == ["base", "mail"]
    assert index.module_dependency_closure("account_reports") == {"account_reports", "base", "mail"}

    # 2. Models
    assert index.has_model("res.partner")
    assert index.has_model("mail.thread")
    assert not index.has_model("non.existent.model")

    providers = index.model_providers("res.partner")
    assert len(providers) >= 2  # base + mail extensions

    # 3. Fields & inheritance certainty
    # Direct field
    has_name, cert_name, defs_name = index.model_has_field("res.partner", "name")
    assert has_name is True
    assert cert_name == InheritanceCertainty.DIRECTLY_DECLARED
    assert len(defs_name) == 1
    assert defs_name[0].location.module == "base"

    # Extension field
    has_chan, cert_chan, _ = index.model_has_field("res.partner", "channel_ids")
    assert has_chan is True
    assert cert_chan == InheritanceCertainty.DIRECTLY_DECLARED

    # Inherited field via mail.thread
    has_msg, cert_msg, defs_msg = index.model_has_field("res.partner", "message_ids")
    assert has_msg is True
    assert cert_msg == InheritanceCertainty.STATICALLY_INHERITED
    assert len(defs_msg) == 1
    assert defs_msg[0].model_name == "res.partner"

    visible_msg, _ = index.effective_field_definitions("account_reports", "res.partner", "message_ids")
    assert visible_msg
    hidden_msg, hidden_cert = index.effective_field_definitions("base", "res.partner", "message_ids")
    assert hidden_msg == []
    assert hidden_cert == InheritanceCertainty.DIRECTLY_DECLARED

    # Confirmed absent field (all parents resolved)
    has_fake, cert_fake, _ = index.model_has_field("res.partner", "non_existent_field")
    assert has_fake is False
    assert cert_fake == InheritanceCertainty.DIRECTLY_DECLARED

    resolved_path = index.resolve_field_path("res.partner", "message_ids.res_id")
    assert resolved_path.status == "resolved"
    assert resolved_path.resolved_models == ("res.partner", "mail.message")

    missing_path = index.resolve_field_path("res.partner", "message_ids.not_a_field")
    assert missing_path.status == "missing"
    assert missing_path.failed_model == "mail.message"

    # 4. Incomplete inheritance safety:
    # Model inherits from unindexed model -> absence must be UNKNOWN, not confirmed absent!
    has_unres, cert_unres, _ = index.model_has_field("dynamic.model", "some_missing_field")
    assert has_unres is False
    assert cert_unres == InheritanceCertainty.UNKNOWN

    has_unres_m, cert_unres_m, _ = index.model_has_method("dynamic.model", "some_missing_method")
    assert has_unres_m is False
    assert cert_unres_m == InheritanceCertainty.UNKNOWN

    # 5. Methods & Signatures
    has_vat, cert_vat, defs_vat = index.model_has_method("res.partner", "check_vat")
    assert has_vat is True
    assert cert_vat == InheritanceCertainty.DIRECTLY_DECLARED
    assert index.method_signatures("res.partner", "check_vat") == [["self", "vat_number"]]

    has_post, cert_post, _ = index.model_has_method("res.partner", "message_post")
    assert has_post is True
    assert cert_post == InheritanceCertainty.STATICALLY_INHERITED

    # 6. XML IDs & View lookup
    assert index.has_xmlid("base.view_partner_form")
    assert index.has_xmlid("account_reports.view_partner_form_inherit")

    v_parent = index.get_view("base.view_partner_form")
    assert v_parent is not None
    assert v_parent.model == "res.partner"
    assert "<form" in index.get_view_arch("base.view_partner_form")

    v_child = index.get_view("account_reports.view_partner_form_inherit")
    assert v_child is not None
    assert v_child.inherit_id == "base.view_partner_form"

    v_resolved_parent = index.get_view_parent("account_reports.view_partner_form_inherit")
    assert v_resolved_parent is not None
    assert v_resolved_parent.xmlid == "base.view_partner_form"

    # 7. Cache loading test
    assert cache_file.exists()
    cached_index = build_target_index(
        community_root=c_root,
        enterprise_root=e_root,
        cache_path=cache_file,
        force_rebuild=False,
    )
    assert cached_index.has_model("res.partner")
    assert cached_index.has_xmlid("base.view_partner_form")


def test_duplicate_module_providers_and_models_retained(tmp_path: Path):
    c_root = tmp_path / "c_root"
    c_root.mkdir()
    e_root = tmp_path / "e_root"
    e_root.mkdir()

    # Community module duplicate
    c_mod = c_root / "addons" / "common_addon"
    c_mod.mkdir(parents=True)
    (c_mod / "__manifest__.py").write_text("{'name': 'Common Community', 'depends': []}")
    (c_mod / "models").mkdir()
    (c_mod / "models" / "model.py").write_text("""
from odoo import models, fields
class CommonModel(models.Model):
    _name = 'common.model'
    c_field = fields.Char('Community Field')
""")

    # Enterprise module duplicate
    e_mod = e_root / "common_addon"
    e_mod.mkdir(parents=True)
    (e_mod / "__manifest__.py").write_text("{'name': 'Common Enterprise', 'depends': []}")
    (e_mod / "models").mkdir()
    (e_mod / "models" / "model.py").write_text("""
from odoo import models, fields
class CommonModel(models.Model):
    _name = 'common.model'
    e_field = fields.Char('Enterprise Field')
""")

    # Build index with explicit source priority: Community > Enterprise
    index = build_target_index(
        community_root=c_root,
        enterprise_root=e_root,
        source_priority=[SourceOrigin.COMMUNITY, SourceOrigin.ENTERPRISE],
    )

    # 1. Duplicate providers are all preserved
    providers = index.module_providers("common_addon")
    assert len(providers) == 2
    origins = [p.origin for p in providers]
    assert SourceOrigin.COMMUNITY in origins
    assert SourceOrigin.ENTERPRISE in origins

    # 2. Canonical selection followed priority policy
    assert index.get_module("common_addon").origin == SourceOrigin.COMMUNITY

    # 3. Model definitions from BOTH providers are indexed
    m_providers = index.model_providers("common.model")
    assert len(m_providers) == 2
    m_origins = [m.location.origin for m in m_providers]
    assert SourceOrigin.COMMUNITY in m_origins
    assert SourceOrigin.ENTERPRISE in m_origins

    # 4. Fields from BOTH providers are accessible
    assert index.model_has_field("common.model", "c_field")[0] is True
    assert index.model_has_field("common.model", "e_field")[0] is True


def test_is_complete_target_provenance_requires_both_roots(tmp_path: Path):
    c_root, e_root = create_fixture_target_tree(tmp_path)

    # 1. Community-only with is_complete_target=True -> forced to False
    c_only_index = build_target_index(
        community_root=c_root,
        enterprise_root=None,
        is_complete_target=True,
    )
    assert c_only_index.metadata.is_complete_target is False

    # 2. Community + Enterprise with is_complete_target=True -> preserved True
    complete_index = build_target_index(
        community_root=c_root,
        enterprise_root=e_root,
        is_complete_target=True,
    )
    assert complete_index.metadata.is_complete_target is True


def test_cache_roundtrip_preserves_completeness_and_defaults_old_cache(tmp_path: Path):
    c_root, e_root = create_fixture_target_tree(tmp_path)
    cache_path = tmp_path / "cache_complete.json"

    # Build and cache complete target index
    index = build_target_index(
        community_root=c_root,
        enterprise_root=e_root,
        cache_path=cache_path,
        is_complete_target=True,
    )
    assert index.metadata.is_complete_target is True

    # 1. Reload from cache preserves is_complete_target=True
    reloaded = build_target_index(
        community_root=c_root,
        enterprise_root=e_root,
        cache_path=cache_path,
        force_rebuild=False,
    )
    assert reloaded.metadata.is_complete_target is True

    # 2. If reloaded with Community-only roots, forced to False
    c_only_reloaded = build_target_index(
        community_root=c_root,
        enterprise_root=None,
        cache_path=cache_path,
        force_rebuild=False,
    )
    assert c_only_reloaded.metadata.is_complete_target is False

    # 3. Backward compatibility: Old cache without is_complete_target field in JSON
    import json
    raw = json.loads(cache_path.read_text(encoding="utf-8"))
    if "is_complete_target" in raw["metadata"]:
        del raw["metadata"]["is_complete_target"]
    old_cache_path = tmp_path / "old_cache.json"
    old_cache_path.write_text(json.dumps(raw), encoding="utf-8")

    from odoo_migrator.target_index.cache import load_index_cache
    old_loaded = load_index_cache(old_cache_path)
    assert old_loaded is not None
    assert old_loaded.metadata.is_complete_target is False


def test_community_edition_enables_complete_coverage_without_enterprise(tmp_path: Path):
    """Explicit edition='community' marks a clean Community root complete without requiring Enterprise."""
    from odoo_migrator.target_index.cache import get_target_index_fingerprint
    from odoo_migrator.target_index.models import IndexCoverage

    c_root, _ = create_fixture_target_tree(tmp_path)
    idx = build_target_index(
        community_root=c_root,
        enterprise_root=None,
        is_complete_target=True,
        edition="community",
    )
    assert idx.metadata.edition == "community"
    assert idx.metadata.is_complete_target is True
    assert idx.check_model_coverage() == IndexCoverage.COMPLETE_FOR_QUERY
    _, coverage = get_target_index_fingerprint(idx)
    assert coverage == "complete"


def test_bundled_community_indexes_v17_v18_v19_and_zero_setup_scan(tmp_path: Path):
    """Bundled Community indexes load for 17, 18, 19 and power full target-index rules with community_path=''."""
    from odoo_migrator.analysis import run_migration_scan
    from odoo_migrator.config import Config, MigrationConfig, ProjectConfig, TargetConfig
    from odoo_migrator.target_index.bundled import has_bundled_community_index, load_bundled_community_index
    from odoo_migrator.target_index.models import IndexCoverage

    for ver in (17, 18, 19):
        assert has_bundled_community_index(ver)
        idx = load_bundled_community_index(ver)
        assert idx is not None
        assert idx.metadata.target_version == ver
        assert idx.metadata.is_complete_target is True
        assert idx.check_model_coverage() == IndexCoverage.COMPLETE_FOR_QUERY
        assert idx.has_module("base")
        assert idx.has_model("res.partner")
        assert idx.has_xmlid("base.view_partner_form")
        assert "<home/" not in idx.metadata.community_root and "/home/" not in idx.metadata.community_root

    # Verify zero-setup Community scan (community_path='') catches missing deps & broken XPaths!
    mod = tmp_path / "comm_addon"
    (mod / "views").mkdir(parents=True)
    (mod / "__manifest__.py").write_text(
        '{\n'
        '    "name": "Comm Addon",\n'
        '    "version": "18.0.1.0.0",\n'
        '    "depends": ["base", "non_existent_addon_xyz"],\n'
        '    "data": ["views/partner_view.xml"],\n'
        '}\n',
        encoding="utf-8",
    )
    (mod / "__init__.py").write_text("", encoding="utf-8")
    (mod / "views" / "partner_view.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<odoo>\n"
        '    <record id="view_partner_broken_xpath" model="ir.ui.view">\n'
        '        <field name="name">res.partner.broken</field>\n'
        '        <field name="model">res.partner</field>\n'
        '        <field name="inherit_id" ref="base.view_partner_form"/>\n'
        '        <field name="arch" type="xml">\n'
        '            <xpath expr="//field[@name=\'totally_nonexistent_anchor_xyz\']" position="after">\n'
        '                <field name="email"/>\n'
        "            </xpath>\n"
        "        </field>\n"
        "    </record>\n"
        "</odoo>\n",
        encoding="utf-8",
    )
    report, _ = run_migration_scan(
        Config(
            project=ProjectConfig(addons_paths=[str(mod)]),
            migration=MigrationConfig(from_version=16, to_version=18),
            target=TargetConfig(community_path="", edition="community"),
        )
    )
    rids = {f.rule_id for f in report.findings}
    assert "MAN19-DEP-MISSING-001" in rids
    assert "XML19-VIEW-XPATH-BROKEN-001" in rids
    assert report.target_index_coverage == "complete"
