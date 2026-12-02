"""Version-indexed Odoo migration knowledge shared across rule evaluators and fixers."""

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class VersionedRemap:
    target: str
    since_version: int


@dataclass(frozen=True)
class VersionedRemoval:
    remediation: str
    since_version: int


VERSIONED_MODEL_RENAMES: dict[str, VersionedRemap] = {
    "account.analytic.group": VersionedRemap("account.analytic.plan", 16),
    "stock.quant.package": VersionedRemap("stock.package", 19),
    "procurement.group": VersionedRemap("stock.reference", 19),
    "hr.contract": VersionedRemap("hr.version", 19),
}

VERSIONED_RELATED_RENAMES: dict[str, VersionedRemap] = {
    "employee_id.contract_id": VersionedRemap("employee_id.version_id", 19),
}

VERSIONED_MODULE_REMAPS: dict[str, VersionedRemap] = {
    "data_merge": VersionedRemap("data_cleaning", 18),
    "hr_contract": VersionedRemap("hr", 19),
    "hr_work_entry_contract": VersionedRemap("hr_work_entry", 19),
    "hr_work_entry_contract_enterprise": VersionedRemap("hr_work_entry_enterprise", 19),
    "web_editor": VersionedRemap("html_editor", 19),
}

VERSIONED_ASSET_BUNDLE_REMAPS: dict[str, VersionedRemap] = {
    "point_of_sale.assets": VersionedRemap("point_of_sale._assets_pos", 17),
}

VERSIONED_REMOVED_ASSET_BUNDLES: dict[str, VersionedRemoval] = {
    "web.assets_common": VersionedRemoval(
        "Bundle 'web.assets_common' was removed in Odoo 17+ (files placed in it are silently ignored); "
        "move assets into 'web.assets_backend' and/or 'web.assets_frontend'.",
        17,
    ),
    "web.assets_backend_prod_only": VersionedRemoval(
        "Bundle 'web.assets_backend_prod_only' was removed in Odoo 17+; move backend assets into 'web.assets_backend' or 'web.assets_web'.",
        17,
    ),
    "web.assets_backend_legacy_lazy": VersionedRemoval(
        "Bundle 'web.assets_backend_legacy_lazy' was removed in Odoo 17+; migrate legacy widgets to OWL 2 in 'web.assets_backend'.",
        17,
    ),
    "web.frontend_legacy": VersionedRemoval(
        "Bundle 'web.frontend_legacy' was removed in Odoo 17+; move portal/website assets into 'web.assets_frontend'.",
        17,
    ),
    "web.frontend_legacy_tests": VersionedRemoval(
        "Bundle 'web.frontend_legacy_tests' was removed in Odoo 17+; move tour/test assets into 'web.assets_tests'.",
        17,
    ),
    "web.tests_assets_common": VersionedRemoval(
        "Bundle 'web.tests_assets_common' was removed in Odoo 17+; move test assets into 'web.assets_tests' or 'web.qunit_suite_tests'.",
        17,
    ),
    "web.dark_mode_assets_common": VersionedRemoval(
        "Bundle 'web.dark_mode_assets_common' was removed in Odoo 17+; move dark-mode assets into 'web.assets_web_dark'.",
        17,
    ),
    "point_of_sale.pos_assets_backend": VersionedRemoval(
        "Bundle 'point_of_sale.pos_assets_backend' was removed in Odoo 17+; move POS assets into 'point_of_sale._assets_pos' or 'web.assets_backend'.",
        17,
    ),
    "point_of_sale.pos_assets_backend_style": VersionedRemoval(
        "Bundle 'point_of_sale.pos_assets_backend_style' was removed in Odoo 17+; move POS styles into 'point_of_sale._assets_pos'.",
        17,
    ),
    "point_of_sale.assets_backend_prod_only": VersionedRemoval(
        "Bundle 'point_of_sale.assets_backend_prod_only' was removed in Odoo 17+; move POS assets into 'point_of_sale._assets_pos'.",
        17,
    ),
    "point_of_sale.qunit_suite_tests": VersionedRemoval(
        "Bundle 'point_of_sale.qunit_suite_tests' was replaced by 'point_of_sale.assets_qunit_tests' in Odoo 17+.",
        17,
    ),
    "point_of_sale.tests_assets": VersionedRemoval(
        "Bundle 'point_of_sale.tests_assets' was removed in Odoo 17+; use 'point_of_sale.assets_qunit_tests' or 'web.assets_tests'.",
        17,
    ),
    "mail.assets_messaging": VersionedRemoval(
        "Bundle 'mail.assets_messaging' was removed in Odoo 17+; move messaging OWL assets into 'web.assets_backend' or 'mail.assets_public'.",
        17,
    ),
    "mail.assets_core_messaging": VersionedRemoval(
        "Bundle 'mail.assets_core_messaging' was removed in Odoo 17+; move messaging assets into 'web.assets_backend'.",
        17,
    ),
    "mail.assets_discuss_public": VersionedRemoval(
        "Bundle 'mail.assets_discuss_public' was removed in Odoo 17+; move public discuss assets into 'mail.assets_public'.",
        17,
    ),
    "mail.assets_common_discuss_public": VersionedRemoval(
        "Bundle 'mail.assets_common_discuss_public' was removed in Odoo 17+; move public discuss assets into 'mail.assets_public'.",
        17,
    ),
    "mail.assets_model_data": VersionedRemoval(
        "Bundle 'mail.assets_model_data' was removed in Odoo 17+; move mail model extensions into 'web.assets_backend'.",
        17,
    ),
    "im_livechat.assets_public_livechat": VersionedRemoval(
        "Bundle 'im_livechat.assets_public_livechat' was removed in Odoo 17+; use 'im_livechat.assets_embed_core'.",
        17,
    ),
    "im_livechat.external_lib": VersionedRemoval(
        "Bundle 'im_livechat.external_lib' was removed in Odoo 17+; use 'im_livechat.assets_embed_external'.",
        17,
    ),
    "web_editor.assets_legacy_wysiwyg": VersionedRemoval(
        "Bundle 'web_editor.assets_legacy_wysiwyg' was removed in Odoo 18+; use 'web_editor.assets_wysiwyg' (Odoo 18) or 'html_editor' (Odoo 19).",
        18,
    ),
    "web.pdf_js_lib": VersionedRemoval(
        "Bundle 'web.pdf_js_lib' was removed in Odoo 18+; PDF.js is loaded directly by its viewer route.",
        18,
    ),
    "documents.pdf_js_assets": VersionedRemoval(
        "Bundle 'documents.pdf_js_assets' was removed in Odoo 18+.",
        18,
    ),
    "knowledge.assets_wysiwyg": VersionedRemoval(
        "Bundle 'knowledge.assets_wysiwyg' was removed in Odoo 18+.",
        18,
    ),
    "web_editor.assets_wysiwyg": VersionedRemoval(
        "Bundle 'web_editor.assets_wysiwyg' was removed in Odoo 19 ('web_editor' replaced by 'html_editor'); migrate editor plugins to 'web.assets_backend' or 'website.assets_wysiwyg'.",
        19,
    ),
    "web_editor.backend_assets_wysiwyg": VersionedRemoval(
        "Bundle 'web_editor.backend_assets_wysiwyg' was removed in Odoo 19 ('web_editor' replaced by 'html_editor'); move backend editor assets into 'web.assets_backend'.",
        19,
    ),
    "web_editor.assets_media_dialog": VersionedRemoval(
        "Bundle 'web_editor.assets_media_dialog' was replaced by 'html_editor.assets_media_dialog' in Odoo 19.",
        19,
    ),
    "web_editor.assets_snippets_menu": VersionedRemoval(
        "Bundle 'web_editor.assets_snippets_menu' was removed in Odoo 19; use 'website.assets_wysiwyg'.",
        19,
    ),
    "web_editor.wysiwyg_iframe_editor_assets": VersionedRemoval(
        "Bundle 'web_editor.wysiwyg_iframe_editor_assets' was removed in Odoo 19 ('web_editor' replaced by 'html_editor').",
        19,
    ),
    "website.assets_wysiwyg_inside": VersionedRemoval(
        "Bundle 'website.assets_wysiwyg_inside' was removed in Odoo 19; move website styles/scripts into 'web.assets_frontend' or 'website.assets_wysiwyg'.",
        19,
    ),
    "website.assets_all_wysiwyg_inside": VersionedRemoval(
        "Bundle 'website.assets_all_wysiwyg_inside' was removed in Odoo 19; use 'website.assets_all_wysiwyg'.",
        19,
    ),
    "website.backend_assets_all_wysiwyg": VersionedRemoval(
        "Bundle 'website.backend_assets_all_wysiwyg' was removed in Odoo 19; use 'website.assets_all_wysiwyg'.",
        19,
    ),
    "mass_mailing.assets_wysiwyg": VersionedRemoval(
        "Bundle 'mass_mailing.assets_wysiwyg' was removed in Odoo 19; use 'mass_mailing.mailing_assets'.",
        19,
    ),
    "web.qunit_mobile_suite_tests": VersionedRemoval(
        "Bundle 'web.qunit_mobile_suite_tests' was removed in Odoo 19; migrate tests to Hoot ('web.assets_unit_tests').",
        19,
    ),
}

VERSIONED_VIEW_INHERIT_REMAPS: dict[str, VersionedRemap] = {
    "account_asset.view_account_asset_expense_form": VersionedRemap("account_asset.view_account_asset_form", 16),
    "hr.res_users_view_form_profile": VersionedRemap("hr.res_users_view_form_preferences", 19),
    "hr_contract.hr_contract_view_form": VersionedRemap("hr.hr_contract_template_form_view", 19),
    "l10n_gcc_invoice.arabic_english_invoice": VersionedRemap("l10n_gcc_report_invoice_document", 19),
}

VERSIONED_XML_REF_REMAPS: dict[str, VersionedRemap] = {
    "hr_contract.model_hr_contract": VersionedRemap("hr.model_hr_version", 19),
    "hr_contract.structure_type_employee": VersionedRemap("hr.structure_type_employee", 19),
    "hr_contract.group_hr_contract_manager": VersionedRemap("hr.group_hr_manager", 19),
    "hr_contract.group_hr_contract_employee": VersionedRemap("hr.group_hr_user", 19),
    "hr_work_entry_contract.work_entry_type_leave": VersionedRemap("hr_work_entry.work_entry_type_leave", 19),
    "hr_work_entry_contract.work_entry_type_compensatory": VersionedRemap("hr_work_entry.work_entry_type_compensatory", 19),
    "hr_work_entry_contract.work_entry_type_home_working": VersionedRemap("hr_work_entry.work_entry_type_home_working", 19),
    "hr_work_entry_contract.work_entry_type_unpaid_leave": VersionedRemap("hr_work_entry.work_entry_type_unpaid_leave", 19),
    "hr_work_entry_contract.work_entry_type_sick_leave": VersionedRemap("hr_work_entry.work_entry_type_sick_leave", 19),
    "hr_work_entry_contract.work_entry_type_legal_leave": VersionedRemap("hr_work_entry.work_entry_type_legal_leave", 19),
    "hr_work_entry_contract_enterprise.menu_hr_payroll_root": VersionedRemap("hr_work_entry_enterprise.menu_hr_payroll_root", 19),
}

VERSIONED_DIRECT_RENAMED_FIELDS: dict[tuple[str, str], VersionedRemap] = {
    ("account.move.line", "invoice_line_tax_ids"): VersionedRemap("tax_ids", 13),
    ("account.move", "date_invoice"): VersionedRemap("invoice_date", 13),
    ("account.payment", "payment_date"): VersionedRemap("date", 14),
    ("stock.picking", "move_lines"): VersionedRemap("move_ids", 16),
    ("stock.move.line", "qty_done"): VersionedRemap("quantity", 17),
    ("stock.move.line", "reserved_uom_qty"): VersionedRemap("quantity_product_uom", 17),
    ("stock.move", "quantity_done"): VersionedRemap("quantity", 17),
    ("account.payment", "ref"): VersionedRemap("memo", 18),
    ("purchase.order.line", "product_uom"): VersionedRemap("product_uom_id", 19),
    ("purchase.order.line", "taxes_id"): VersionedRemap("tax_ids", 19),
    ("sale.order.line", "product_uom"): VersionedRemap("product_uom_id", 19),
    ("sale.order.line", "tax_id"): VersionedRemap("tax_ids", 19),
    ("res.users", "groups_id"): VersionedRemap("group_ids", 19),
    ("res.groups", "users"): VersionedRemap("user_ids", 19),
    ("res.partner", "mobile"): VersionedRemap("phone", 19),
    ("stock.picking", "move_ids_without_package"): VersionedRemap("move_ids", 19),
    ("hr.payslip", "contract_id"): VersionedRemap("version_id", 19),
    ("product.template", "uom_po_id"): VersionedRemap("uom_id", 19),
    ("product.product", "uom_po_id"): VersionedRemap("uom_id", 19),
    ("product.template", "detailed_type"): VersionedRemap("type", 18),
    ("product.product", "detailed_type"): VersionedRemap("type", 18),
}

VERSIONED_AMBIGUOUS_RENAMED_FIELDS: dict[str, VersionedRemap] = {
    "payment_date": VersionedRemap("date", 14),
    "invoice_line_tax_ids": VersionedRemap("tax_ids", 13),
    "date_invoice": VersionedRemap("invoice_date", 13),
}

VERSIONED_REMOVED_CORE_FIELDS: dict[tuple[str, str], VersionedRemoval] = {
    ("account.move", "analytic_account_id"): VersionedRemoval(
        "Use analytic_distribution instead of account.move.analytic_account_id; "
        "migrate the business logic to the distribution map.",
        16,
    ),
    ("account.move.line", "analytic_account_id"): VersionedRemoval(
        "Line analytics are stored in analytic_distribution; "
        "replace the old account-id lookup with the appropriate distribution handling.",
        16,
    ),
    ("purchase.order", "analytic_account_id"): VersionedRemoval(
        "Use analytic_distribution instead of purchase.order.analytic_account_id; "
        "migrate the business logic to the distribution map.",
        16,
    ),
    ("purchase.order.line", "analytic_account_id"): VersionedRemoval(
        "Line analytics are stored in analytic_distribution; "
        "replace the old account-id lookup with the appropriate distribution handling.",
        16,
    ),
    ("stock.scrap", "move_id"): VersionedRemoval(
        "Since Odoo 17, 'stock.scrap.move_id' (Many2one) was replaced by 'move_ids' (One2many). "
        "Update '.move_id' accesses to '.move_ids' (accounting for One2many vs Many2one cardinality).",
        17,
    ),
    ("sale.order", "analytic_account_id"): VersionedRemoval(
        "Since Odoo 18, sale.order uses analytic_distribution instead of analytic_account_id; "
        "migrate the business logic to the distribution map.",
        18,
    ),
    ("sale.order.line", "analytic_account_id"): VersionedRemoval(
        "Since Odoo 18, sale.order.line stores analytics in analytic_distribution; "
        "replace the old account-id lookup with the appropriate distribution handling.",
        18,
    ),
    ("stock.move", "move_ids_without_package"): VersionedRemoval(
        "Review stock move grouping/packaging APIs.",
        19,
    ),
    ("stock.rule", "group_propagation_option"): VersionedRemoval(
        "Review procurement group propagation behavior.",
        19,
    ),
    ("stock.rule", "group_id"): VersionedRemoval(
        "Review procurement group assignment behavior.",
        19,
    ),
    ("account.group", "parent_path"): VersionedRemoval(
        "Review account group hierarchy fields.",
        19,
    ),
    ("stock.move", "stock_valuation_layer_ids"): VersionedRemoval(
        "In Odoo 19, 'stock.valuation.layer' was removed and valuation is tracked directly on 'stock.move'. "
        "Remove references to stock_valuation_layer_ids and adapt valuation queries to stock.move / account.move.",
        19,
    ),
    ("product.product", "stock_valuation_layer_ids"): VersionedRemoval(
        "In Odoo 19, 'stock.valuation.layer' was removed; adapt product valuation queries.",
        19,
    ),
    ("product.template", "stock_valuation_layer_ids"): VersionedRemoval(
        "In Odoo 19, 'stock.valuation.layer' was removed; adapt product valuation queries.",
        19,
    ),
    ("account.account", "deprecated"): VersionedRemoval(
        "In Odoo 19, 'account.account.deprecated' was removed in favor of standard archiving ('active'). "
        "Update code checking 'account.deprecated' to check 'not account.active' (or 'active' in domain).",
        19,
    ),
    ("account.account", "allowed_journal_ids"): VersionedRemoval(
        "In Odoo 19, 'account.account.allowed_journal_ids' was removed from core without a direct replacement. "
        "Remove or redesign journal/account constraint logic that relied on allowed_journal_ids.",
        19,
    ),
    ("account.journal", "account_control_ids"): VersionedRemoval(
        "In Odoo 19, 'account.journal.account_control_ids' was removed from core without a direct replacement. "
        "Remove or redesign journal/account constraint logic that relied on account_control_ids.",
        19,
    ),
    ("account.move", "stock_move_id"): VersionedRemoval(
        "In Odoo 19, 'account.move.stock_move_id' (Many2one) was replaced by 'stock_move_ids' (One2many). "
        "Migrate to 'stock_move_ids' (e.g. [Command.link(move.id)] in create/write when move.id is truthy).",
        19,
    ),
    ("uom.uom", "category_id"): VersionedRemoval(
        "In Odoo 19, 'uom.category' and 'uom.uom.category_id' were removed. "
        "To check if two UoMs share a category, use 'uom_a._has_common_reference(uom_b)' (with singleton guards).",
        19,
    ),
}

VERSIONED_UNKNOWN_FIELD_PARAMETERS: dict[str, int] = {
    "oldname": 14,
    "strin": 14,
    "String": 14,
    "password": 16,
    "website_form_blacklisted": 16,
    "states": 17,
    "auto_join": 19,
}

VERSIONED_SQL_LEGACY_FIELD_MAP: dict[tuple[str, str], tuple[tuple[str, str], int]] = {
    ("account_move_line", "invoice_line_tax_ids"): (("account.move.line", "tax_ids"), 13),
    ("account_move", "date_invoice"): (("account.move", "invoice_date"), 13),
    ("account_payment", "payment_date"): (("account.payment", "date"), 14),
    ("stock_move_line", "qty_done"): (("stock.move.line", "quantity"), 17),
    ("stock_move_line", "reserved_uom_qty"): (("stock.move.line", "quantity_product_uom"), 17),
    ("stock_move", "quantity_done"): (("stock.move", "quantity"), 17),
    ("purchase_order_line", "product_uom"): (("purchase.order.line", "product_uom_id"), 19),
    ("sale_order_line", "product_uom"): (("sale.order.line", "product_uom_id"), 19),
    ("mrp_production", "date_planned_start"): (("mrp.production", "date_start"), 17),
}

VERSIONED_SQL_LEGACY_TOKENS: dict[str, int] = {
    "invoice_line_tax_ids": 13,
    "date_invoice": 13,
    "payment_date": 14,
    "qty_done": 17,
    "reserved_uom_qty": 17,
    "quantity_done": 17,
    "product_uom": 19,
    "date_planned_start": 17,
}

VERSIONED_REMOVED_OR_RENAMED_SQL_TABLES: dict[str, VersionedRemoval] = {
    "account_analytic_group": VersionedRemoval("Table 'account_analytic_group' was replaced by 'account_analytic_plan' in Odoo 16+.", 16),
    "ir_property": VersionedRemoval("Table 'ir_property' was removed in Odoo 18+; company-dependent fields are stored as JSONB columns on their model tables.", 18),
    "uom_category": VersionedRemoval("Table 'uom_category' ('uom.category') was removed in Odoo 19.", 19),
    "stock_valuation_layer": VersionedRemoval("Table 'stock_valuation_layer' ('stock.valuation.layer') was removed in Odoo 19; valuation is tracked on 'stock_move'.", 19),
    "hr_contract": VersionedRemoval("Table 'hr_contract' ('hr.contract') was replaced by 'hr_version' ('hr.version') in Odoo 19.", 19),
    "procurement_group": VersionedRemoval("Table 'procurement_group' ('procurement.group') was replaced by 'stock_reference' ('stock.reference') in Odoo 19.", 19),
    "stock_quant_package": VersionedRemoval("Table 'stock_quant_package' ('stock.quant.package') was replaced by 'stock_package' ('stock.package') in Odoo 19.", 19),
}


def get_model_renames(target_version: int = 19) -> dict[str, str]:
    return {
        old: item.target
        for old, item in VERSIONED_MODEL_RENAMES.items()
        if item.since_version <= target_version
    }


def get_related_renames(target_version: int = 19) -> dict[str, str]:
    return {
        old: item.target
        for old, item in VERSIONED_RELATED_RENAMES.items()
        if item.since_version <= target_version
    }


def get_module_remaps(target_version: int = 19) -> dict[str, str]:
    return {
        old: item.target
        for old, item in VERSIONED_MODULE_REMAPS.items()
        if item.since_version <= target_version
    }


def get_asset_bundle_remaps(target_version: int = 19) -> dict[str, str]:
    return {
        old: item.target
        for old, item in VERSIONED_ASSET_BUNDLE_REMAPS.items()
        if item.since_version <= target_version
    }


def get_removed_asset_bundles(target_version: int = 19) -> dict[str, tuple[str, int]]:
    return {
        bundle: (item.remediation, item.since_version)
        for bundle, item in VERSIONED_REMOVED_ASSET_BUNDLES.items()
        if item.since_version <= target_version
    }


def get_view_inherit_remaps(target_version: int = 19) -> dict[str, str]:
    return {
        old: item.target
        for old, item in VERSIONED_VIEW_INHERIT_REMAPS.items()
        if item.since_version <= target_version
    }


def get_xml_ref_remaps(target_version: int = 19) -> dict[str, str]:
    return {
        old: item.target
        for old, item in VERSIONED_XML_REF_REMAPS.items()
        if item.since_version <= target_version
    }


def get_direct_renamed_fields(target_version: int = 19) -> dict[tuple[str, str], str]:
    return {
        key: item.target
        for key, item in VERSIONED_DIRECT_RENAMED_FIELDS.items()
        if item.since_version <= target_version
    }


def get_ambiguous_renamed_fields(target_version: int = 19) -> dict[str, str]:
    return {
        key: item.target
        for key, item in VERSIONED_AMBIGUOUS_RENAMED_FIELDS.items()
        if item.since_version <= target_version
    }


def get_removed_core_fields(target_version: int = 19) -> dict[tuple[str, str], str]:
    return {
        key: item.remediation
        for key, item in VERSIONED_REMOVED_CORE_FIELDS.items()
        if item.since_version <= target_version
    }


def get_unknown_field_parameters(target_version: int = 19) -> frozenset[str]:
    return frozenset(
        param
        for param, since in VERSIONED_UNKNOWN_FIELD_PARAMETERS.items()
        if since <= target_version
    )


def get_sql_legacy_field_map(target_version: int = 19) -> dict[tuple[str, str], tuple[str, str]]:
    return {
        key: replacement
        for key, (replacement, since) in VERSIONED_SQL_LEGACY_FIELD_MAP.items()
        if since <= target_version
    }


def get_sql_legacy_tokens(target_version: int = 19) -> tuple[str, ...]:
    return tuple(
        tok
        for tok, since in VERSIONED_SQL_LEGACY_TOKENS.items()
        if since <= target_version
    )


def get_removed_or_renamed_sql_tables(target_version: int = 19) -> dict[str, str]:
    return {
        tbl: item.remediation
        for tbl, item in VERSIONED_REMOVED_OR_RENAMED_SQL_TABLES.items()
        if item.since_version <= target_version
    }


def remap_field_path(
    path: str,
    model_name: str | None = None,
    target_version: int = 19,
) -> tuple[str, str | None]:
    """Remap known renamed field paths gated by target_version."""
    parts = path.split(".")
    changed = False
    reasons: list[str] = []

    new_parts = list(parts)
    for i, part in enumerate(parts):
        is_root = i == 0
        prev_part = parts[i - 1] if i > 0 else None

        if part == "qty_done" and target_version >= 17:
            is_sml = (model_name in ("stock.move.line", None)) if is_root else True
            if is_sml:
                new_parts[i] = "quantity"
                changed = True
                reasons.append("Renamed 'qty_done' to 'quantity' on stock.move.line")

        elif part == "reserved_uom_qty" and target_version >= 17:
            is_sml = (model_name in ("stock.move.line", None)) if is_root else True
            if is_sml:
                new_parts[i] = "quantity_product_uom"
                changed = True
                reasons.append("Renamed 'reserved_uom_qty' to 'quantity_product_uom' on stock.move.line")

        elif part == "quantity_done" and target_version >= 17:
            is_move = (model_name in ("stock.move", "stock.move.line", None)) if is_root else True
            if is_move:
                new_parts[i] = "quantity"
                changed = True
                reasons.append("Renamed 'quantity_done' to 'quantity' on stock.move")

        elif part == "invoice_line_tax_ids" and target_version >= 13:
            is_aml = (model_name in ("account.move.line", None)) if is_root else True
            if is_aml:
                new_parts[i] = "tax_ids"
                changed = True
                reasons.append("Renamed 'invoice_line_tax_ids' to 'tax_ids' on account.move.line")

        elif part == "date_invoice" and target_version >= 13:
            is_am = (model_name in ("account.move", None)) if is_root else True
            if is_am:
                new_parts[i] = "invoice_date"
                changed = True
                reasons.append("Renamed 'date_invoice' to 'invoice_date' on account.move")

        elif part == "payment_date" and target_version >= 14:
            is_payment = (model_name in ("account.payment", None)) if is_root else True
            if is_payment:
                new_parts[i] = "date"
                changed = True
                reasons.append("Renamed 'payment_date' to 'date' on account.payment")

        elif part == "ref" and target_version >= 18:
            is_payment = (model_name == "account.payment") if is_root else (
                prev_part in ("payment_id", "payment_ids")
            )
            if is_payment:
                new_parts[i] = "memo"
                changed = True
                reasons.append("Renamed 'ref' to 'memo' on account.payment")

        elif part == "contract_id" and target_version >= 19:
            is_payslip = (model_name == "hr.payslip") if is_root else (
                prev_part in ("slip_id", "payslip_id", "payslip_ids")
                or (prev_part is not None and prev_part.endswith(("payslip_id", "payslip_ids", "slip_id", "slip_ids")))
            )
            if is_payslip:
                new_parts[i] = "version_id"
                changed = True
                reasons.append("Renamed 'contract_id' to 'version_id' on hr.payslip")

        elif part == "product_uom" and target_version >= 19:
            is_po_so_line = (
                model_name in ("purchase.order.line", "sale.order.line", "stock.move", "stock.move.line", "account.move.line", None)
                or (model_name is not None and model_name.endswith(".line"))
            ) if is_root else True
            if is_po_so_line:
                new_parts[i] = "product_uom_id"
                changed = True
                reasons.append("Renamed 'product_uom' to 'product_uom_id' on order line")

        elif part == "uom_po_id" and target_version >= 19:
            is_prod = (model_name in ("product.template", "product.product", None)) if is_root else True
            if is_prod:
                new_parts[i] = "uom_id"
                changed = True
                reasons.append("Renamed 'uom_po_id' to 'uom_id' on product in Odoo 19")

        elif part == "detailed_type" and target_version >= 18:
            is_prod = (model_name in ("product.template", "product.product", None)) if is_root else True
            if is_prod:
                new_parts[i] = "type"
                changed = True
                reasons.append("Renamed 'detailed_type' to 'type' on product in Odoo 18+")

        elif part == "users" and target_version >= 19:
            is_grp = (model_name == "res.groups") if is_root else (
                prev_part in ("group_id", "group_ids")
            )
            if is_grp:
                new_parts[i] = "user_ids"
                changed = True
                reasons.append("Renamed 'users' to 'user_ids' on res.groups in Odoo 19")

        elif part == "mobile" and target_version >= 19:
            is_partner = (model_name == "res.partner") if is_root else (
                prev_part in (
                    "partner_id",
                    "customer_id",
                    "partner_shipping_id",
                    "partner_invoice_id",
                    "commercial_partner_id",
                    "beneficiary_id",
                )
                or (prev_part is not None and prev_part.endswith(("partner_id", "customer_id")))
            )
            if is_partner:
                new_parts[i] = "phone"
                changed = True
                reasons.append("Renamed 'mobile' to 'phone' on res.partner in Odoo 19")

    if changed:
        return (".".join(new_parts), "; ".join(reasons))
    return (path, None)


def candidate_xpath_replacements(
    expr: str,
    parent_xmlid: str,
    target_version: int = 19,
) -> list[tuple[str, str]]:
    """Generate ordered candidate XPath expressions gated by target_version."""
    candidates: list[tuple[str, str]] = []

    expr_list = expr
    if target_version >= 18:
        expr_list = re.sub(r"(^|/)tree(?=$|/|\[)", r"\1list", expr)
        if expr_list != expr:
            candidates.append((expr_list, "Rename <tree> step to <list> in XPath expression"))

    if target_version >= 19 and "move_ids_without_package" in expr:
        expr_moves = expr_list.replace(
            "@name='move_ids_without_package'",
            "@name='move_ids'",
        ).replace(
            '@name="move_ids_without_package"',
            '@name="move_ids"',
        )
        if expr_moves != expr and expr_moves != expr_list:
            candidates.append((
                expr_moves,
                "Remap field move_ids_without_package to move_ids and <tree> to <list>",
            ))

    if target_version >= 19 and ("product_uom" in expr_list or "tax_id" in expr_list):
        expr_line = (
            expr_list.replace("@name='product_uom'", "@name='product_uom_id'")
            .replace('@name="product_uom"', '@name="product_uom_id"')
            .replace("@name='tax_id'", "@name='tax_ids'")
            .replace('@name="tax_id"', '@name="tax_ids"')
        )
        if expr_line != expr and expr_line != expr_list:
            candidates.append((
                expr_line,
                "Remap order line XPath field (product_uom -> product_uom_id, tax_id -> tax_ids) and <tree> to <list>",
            ))

    if target_version >= 17 and parent_xmlid == "base.res_config_settings_view_form" and expr.strip() in (
        "//div[hasclass('settings')]",
        '//div[hasclass("settings")]',
    ):
        candidates.append((
            "//form",
            "Remap legacy res.config.settings //div[hasclass('settings')] container to //form",
        ))

    if target_version >= 19 and parent_xmlid == "hr.hr_contract_template_form_view" and expr in (
        "//group[@name='salary']",
        '//group[@name="salary"]',
    ):
        candidates.append((
            "//group[@name='salary_info']",
            "Remap renamed contract salary group 'salary' to 'salary_info'",
        ))

    if "." in parent_xmlid:
        parent_mod = parent_xmlid.split(".")[0]
        prefix_token = f"%({parent_mod}."
        if prefix_token in expr:
            unprefixed = expr.replace(prefix_token, "%(")
            candidates.append((
                unprefixed,
                f"Normalize same-module action button reference in {parent_xmlid}",
            ))

    view_field_renames = (
        ("group_id", "plan_id", ("analytic.", "analytic_"), 16),
        ("qty_done", "quantity", ("stock.", "stock_"), 17),
        ("quantity_done", "quantity", "", 17),
        ("ref", "memo", ("account.", "account_"), 18),
        ("product_uom", "product_uom_id", ("purchase.", "purchase_"), 19),
        ("taxes_id", "tax_ids", ("purchase.", "purchase_"), 19),
        ("contract_id", "version_id", ("hr_payroll.", "hr_payroll_"), 19),
    )
    for old_fname, new_fname, view_prefix, since_ver in view_field_renames:
        if target_version < since_ver:
            continue
        if parent_xmlid.startswith(view_prefix) and (
            f"@name='{old_fname}'" in expr or f'@name="{old_fname}"' in expr
        ):
            remapped_f = expr_list.replace(
                f"@name='{old_fname}'", f"@name='{new_fname}'"
            ).replace(
                f'@name="{old_fname}"', f'@name="{new_fname}"'
            )
            if remapped_f != expr:
                candidates.append((
                    remapped_f,
                    f"Remap renamed view field '{old_fname}' to '{new_fname}' in {parent_xmlid}",
                ))

    if "/field[@name=" in expr_list and not expr_list.startswith("//field[@name="):
        relaxed_desc = re.sub(r"(?<!/)/field(\[@name=)", r"//field\1", expr_list)
        if relaxed_desc != expr_list:
            candidates.append((
                relaxed_desc,
                f"Relax direct child field selector to descendant selector {relaxed_desc}",
            ))

    field_tail_match = re.match(r"^(?:/.+)/(field\[@name=(?:'[^']+'|\"[^\"]+\")\])$", expr)
    if field_tail_match and "/tree" not in expr and "/list" not in expr and "/form" not in expr:
        if "sheet" in expr:
            sheet_field_expr = f"//sheet//{field_tail_match.group(1)}"
            if sheet_field_expr != expr:
                candidates.append((
                    sheet_field_expr,
                    f"Simplify brittle container path to sheet-scoped field selector {sheet_field_expr}",
                ))
        short_field_expr = f"//{field_tail_match.group(1)}"
        if short_field_expr != expr:
            candidates.append((
                short_field_expr,
                f"Simplify brittle container path to direct field selector {short_field_expr}",
            ))

    return candidates
