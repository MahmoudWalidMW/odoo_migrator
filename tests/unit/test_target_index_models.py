"""Unit tests for Target Source Index domain models and serialization."""

from odoo_migrator.target_index.models import (
    InheritanceCertainty,
    SourceOrigin,
    TargetAssetInfo,
    TargetFieldInfo,
    TargetIndexData,
    TargetIndexMetadata,
    TargetLocation,
    TargetMethodInfo,
    TargetModelInfo,
    TargetModuleInfo,
    TargetViewInfo,
    TargetXmlIdInfo,
)


def test_target_index_models_roundtrip():
    loc = TargetLocation(
        origin=SourceOrigin.COMMUNITY,
        module="base",
        file_path="addons/base/models/res_partner.py",
        line=42,
    )
    mod = TargetModuleInfo(
        name="base",
        origin=SourceOrigin.COMMUNITY,
        manifest_path="addons/base/__manifest__.py",
        depends=[],
    )
    model = TargetModelInfo(
        name="res.partner",
        class_name="ResPartner",
        inherits_raw=["mail.thread"],
        location=loc,
    )
    field_info = TargetFieldInfo(
        name="name",
        field_type="Char",
        model_name="res.partner",
        class_name="ResPartner",
        location=loc,
        string="Name",
        required=True,
    )
    method_info = TargetMethodInfo(
        name="check_vat",
        model_name="res.partner",
        class_name="ResPartner",
        location=loc,
        parameters=["self"],
        decorators=["@api.constrains('vat')"],
    )
    xmlid_info = TargetXmlIdInfo(
        xmlid="base.view_partner_form",
        module="base",
        name="view_partner_form",
        model="ir.ui.view",
        location=loc,
        is_view=True,
    )
    view_info = TargetViewInfo(
        xmlid="base.view_partner_form",
        name="res.partner.form",
        model="res.partner",
        location=loc,
        arch="<form string='Partner'><sheet><field name='name'/></sheet></form>",
    )
    asset_info = TargetAssetInfo(
        bundle="web.assets_backend",
        module="base",
        path_or_pattern="base/static/src/js/main.js",
        location=loc,
    )

    idx = TargetIndexData(
        metadata=TargetIndexMetadata(
            community_root="/opt/odoo19",
            community_fingerprint="abc1234",
            built_at="2026-09-19T00:00:00Z",
        ),
        modules={"base": mod},
        models={"res.partner": [model]},
        fields={"res.partner": {"name": [field_info]}},
        methods={"res.partner": {"check_vat": [method_info]}},
        xmlids={"base.view_partner_form": xmlid_info},
        views={"base.view_partner_form": view_info},
        assets=[asset_info],
        module_dependencies={"base": []},
    )

    data_dict = idx.to_dict()
    assert data_dict["metadata"]["community_fingerprint"] == "abc1234"
    assert "base" in data_dict["modules"]
    assert "res.partner" in data_dict["models"]

    reloaded = TargetIndexData.from_dict(data_dict)
    assert reloaded.metadata.community_fingerprint == "abc1234"
    assert reloaded.modules["base"].origin == SourceOrigin.COMMUNITY
    assert reloaded.fields["res.partner"]["name"][0].required is True
    assert reloaded.methods["res.partner"]["check_vat"][0].decorators == ["@api.constrains('vat')"]
    assert reloaded.views["base.view_partner_form"].arch.startswith("<form")
