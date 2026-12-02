"""Transactional fix engine orchestrating safe patch generation, validation, and atomic writes."""

import ast
import difflib
import os
from pathlib import Path
from typing import Any
import uuid

from odoo_migrator.domain.enums import FixPolicy
from odoo_migrator.domain.finding import Finding
from odoo_migrator.reporting.json_report import is_protected_reference_tree
from odoo_migrator.rules.registry import RuleRegistry
from odoo_migrator.rules.starter_rules import (
    build_starter_evaluator_registry,
    get_starter_rule_registry,
)
from odoo_migrator.rules.engine import RuleEngine
from odoo_migrator.scanners.csv import CsvScanner
from odoo_migrator.scanners.javascript import JavaScriptScanner
from odoo_migrator.scanners.manifest import ManifestScanner
from odoo_migrator.scanners.description import DescriptionScanner
from odoo_migrator.scanners.python import PythonScanner
from odoo_migrator.scanners.scss import ScssScanner
from odoo_migrator.scanners.xml import XmlScanner
from .models import (
    FixAccounting,
    FixResult,
    FixStatus,
    PatchPlan,
    compute_source_digest,
)
from .registry import FixerRegistry
from .rewriters.manifest_version import (
    generate_manifest_dep_remap_patch,
    generate_manifest_pos_assets_bundle_patch,
    generate_manifest_version_patch,
)
from .rewriters.description import generate_description_xml_declaration_patch
from .rewriters.js_rewriters import (
    generate_js_missing_odoo_module_patch,
    generate_js_patch_signature_patch,
)
from .rewriters.py_simple_rewriters import (
    generate_py_field_select_patch,
    generate_py_field_track_visibility_patch,
    generate_py_field_param_bool_string_patch,
    generate_py_model_rename_patch,
    generate_py_name_get_patch,
    generate_py_osv_import_patch,
    generate_py_route_json_patch,
    generate_py_sql_constraints_patch,
    generate_py_api_multi_patch,
    generate_py_decimal_precision_patch,
    generate_py_warning_exception_patch,
    generate_py_tools_email_re_patch,
    generate_py_stock_valuation_layer_patch,
    generate_py_uom_category_field_patch,
    generate_py_method_clear_caches_patch,
    generate_py_payslip_contract_id_patch,
    generate_py_renamed_field_path_patch,
    generate_py_stock_move_line_qty_patch,
    generate_py_purchase_order_line_uom_patch,
    generate_py_stock_quant_apply_inventory_patch,
    generate_py_stock_quant_inventory_move_values_patch,
    generate_py_account_report_get_lines_patch,
    generate_py_create_model_multi_patch,
    generate_py_ir_sequence_get_patch,
    generate_py_payment_ref_memo_patch,
    generate_py_users_groups_id_patch,
    generate_py_account_deprecated_patch,
    generate_py_product_type_storable_patch,
    generate_py_picking_move_ids_patch,
    generate_py_user_has_groups_patch,
    generate_py_company_default_get_patch,
    generate_py_model_flush_patch,
    generate_py_uom_category_compare_patch,
    generate_py_invoice_widget_json_loads_patch,
    generate_py_payment_action_cancel_patch,
    generate_py_sale_line_tax_id_patch,
    generate_py_env_context_assign_patch,
    generate_py_partner_mobile_patch,
    generate_py_move_date_invoice_patch,
    generate_py_account_company_ids_patch,
    generate_py_account_deprecated_domain_patch,
    generate_py_fields_date_datetime_patch,
    generate_py_tools_misc_xlsxwriter_patch,
    generate_csv_duplicate_xmlid_patch,
    generate_py_self_context_patch,
)
from .rewriters.view_mode_tree_list import (
    generate_py_act_view_mode_patch,
    generate_xml_act_view_mode_patch,
    generate_xml_view_type_patch,
)
from .rewriters.xml_attrs_states import (
    generate_xml_attrs_patch,
    generate_xml_legacy_openerp_root_patch,
    generate_xml_list_column_invisible_patch,
    generate_xml_qweb_t_esc_patch,
    generate_xml_states_patch,
)
from .rewriters.xml_chatter_and_cron import (
    generate_xml_chatter_patch,
    generate_xml_cron_numbercall_patch,
    generate_xml_kanban_box_patch,
    generate_xml_search_group_patch,
    generate_xml_view_inherit_remap_patch,
    generate_xml_xpath_remap_patch,
    generate_xml_stock_valuation_layer_patch,
    generate_xml_view_model_patch,
    generate_xml_record_ref_patch,
    generate_xml_view_id_eval_ref_patch,
    generate_xml_uom_category_field_patch,
    generate_xml_res_groups_category_hidden_patch,
    generate_xml_field_groups_id_patch,
    generate_xml_res_groups_users_patch,
    generate_xml_unqualified_view_action_ref_patch,
    generate_xml_cron_doall_patch,
    generate_xml_act_window_target_inline_patch,
    generate_xml_res_groups_category_patch,
    generate_xml_view_field_rename_patch,
    generate_xml_report_tag_patch,
    generate_xml_res_config_settings_patch,
    generate_xml_act_window_shortcut_patch,
    generate_xml_product_type_storable_patch,
    generate_xml_qweb_partner_mobile_patch,
    generate_xml_account_company_ids_patch,
    generate_xml_account_deprecated_domain_patch,
    generate_xml_view_context_active_id_patch,
)
from .rewriters.xml_tree_list import generate_xml_tree_list_patch
from .atomic import (
    atomic_write_text,
    validate_postconditions_for_file,
    validate_xml_postconditions,
)
from .git import check_git_clean


def get_default_fixer_registry() -> FixerRegistry:
    """Return FixerRegistry populated with the allowlisted safe fixers."""
    registry = FixerRegistry()
    registry.register("XML18-VIEW-TREE-LIST-001", generate_xml_tree_list_patch)
    registry.register("MAN19-VERSION-PREFIX-001", generate_manifest_version_patch)
    registry.register("XML18-ACT-VIEW-MODE-TREE-001", generate_xml_act_view_mode_patch)
    registry.register("XML18-VIEW-TYPE-TREE-001", generate_xml_view_type_patch)
    registry.register("PY18-ACT-VIEW-MODE-TREE-001", generate_py_act_view_mode_patch)
    registry.register("PY19-HTTP-ROUTE-JSON-001", generate_py_route_json_patch)
    registry.register("PY16-FIELD-PARAM-SELECT-001", generate_py_field_select_patch)
    registry.register("PY19-FIELD-PARAM-BOOL-STRING-001", generate_py_field_param_bool_string_patch)
    registry.register("XML17-VIEW-STATES-001", generate_xml_states_patch)
    registry.register("XML17-VIEW-ATTRS-001", generate_xml_attrs_patch)
    registry.register("XML18-VIEW-CHATTER-001", generate_xml_chatter_patch)
    registry.register("XML19-CRON-NUMBERCALL-001", generate_xml_cron_numbercall_patch)
    registry.register("XML19-SEARCH-GROUP-001", generate_xml_search_group_patch)
    registry.register("XML19-KANBAN-BOX-001", generate_xml_kanban_box_patch)
    registry.register("PY19-ORM-SQL-CONSTRAINTS-001", generate_py_sql_constraints_patch)
    registry.register("MAN19-DEP-MISSING-001", generate_manifest_dep_remap_patch)
    registry.register("XML19-VIEW-XPATH-BROKEN-001", generate_xml_xpath_remap_patch)
    registry.register("XML19-VIEW-INHERIT-MISSING-001", generate_xml_view_inherit_remap_patch)
    registry.register("PY17-ORM-NAME-GET-001", generate_py_name_get_patch)
    registry.register("PY19-MODEL-INHERIT-MISSING-001", generate_py_model_rename_patch)
    registry.register("PY19-IMPORT-OSV-001", generate_py_osv_import_patch)
    registry.register("PY16-DECO-API-MULTI-001", generate_py_api_multi_patch)
    registry.register("PY19-IMPORT-DECIMAL-PRECISION-001", generate_py_decimal_precision_patch)
    registry.register("PY19-IMPORT-WARNING-EXC-001", generate_py_warning_exception_patch)
    registry.register("PY19-IMPORT-TOOLS-EMAIL-RE-001", generate_py_tools_email_re_patch)
    registry.register("PY19-MODEL-STOCK-VALUATION-LAYER-001", generate_py_stock_valuation_layer_patch)
    registry.register("XML19-VIEW-STOCK-VALUATION-LAYER-001", generate_xml_stock_valuation_layer_patch)
    registry.register("XML19-VIEW-MODEL-RENAMED-001", generate_xml_view_model_patch)
    registry.register("XML19-RECORD-REF-REMAP-001", generate_xml_record_ref_patch)
    registry.register("XML19-DESCRIPTION-XML-DECLARATION-001", generate_description_xml_declaration_patch)
    registry.register("XML19-FIELD-EVAL-BARE-REF-001", generate_xml_view_id_eval_ref_patch)
    registry.register("PY19-FIELD-UOM-CATEGORY-001", generate_py_uom_category_field_patch)
    registry.register("XML19-VIEW-UOM-CATEGORY-001", generate_xml_uom_category_field_patch)
    registry.register("XML19-RES-GROUPS-CATEGORY-HIDDEN-001", generate_xml_res_groups_category_hidden_patch)
    registry.register("XML19-FIELD-GROUPS-ID-001", generate_xml_field_groups_id_patch)
    registry.register("XML19-RES-GROUPS-USERS-001", generate_xml_res_groups_users_patch)
    registry.register("XML19-VIEW-ACTION-REF-QUALIFY-001", generate_xml_unqualified_view_action_ref_patch)
    registry.register("PY19-METHOD-CLEAR-CACHES-001", generate_py_method_clear_caches_patch)
    registry.register("PY19-PAYSLIP-CONTRACT-ID-001", generate_py_payslip_contract_id_patch)
    registry.register("PY19-API-DEPENDS-RENAMED-PATH-001", generate_py_renamed_field_path_patch)
    registry.register("PY17-STOCK-MOVE-LINE-QTY-DONE-001", generate_py_stock_move_line_qty_patch)
    registry.register("PY19-PURCHASE-ORDER-LINE-UOM-001", generate_py_purchase_order_line_uom_patch)
    registry.register("PY19-STOCK-QUANT-APPLY-INVENTORY-001", generate_py_stock_quant_apply_inventory_patch)
    registry.register("PY19-STOCK-QUANT-INVENTORY-MOVE-VALUES-001", generate_py_stock_quant_inventory_move_values_patch)
    registry.register("PY19-ACCOUNT-REPORT-GET-LINES-001", generate_py_account_report_get_lines_patch)
    registry.register("XML19-CRON-DOALL-001", generate_xml_cron_doall_patch)
    registry.register("XML19-REMOVED-GROUP-FIELDS-001", generate_xml_res_groups_category_patch)
    registry.register("XML19-VIEW-FIELD-RENAME-001", generate_xml_view_field_rename_patch)
    registry.register("XML19-ACT-WINDOW-TARGET-INLINE-001", generate_xml_act_window_target_inline_patch)
    registry.register("XML19-RES-CONFIG-SETTINGS-001", generate_xml_res_config_settings_patch)
    registry.register("XML19-REPORT-TAG-001", generate_xml_report_tag_patch)
    registry.register("PY19-CREATE-MODEL-MULTI-001", generate_py_create_model_multi_patch)
    registry.register("PY19-IR-SEQUENCE-GET-001", generate_py_ir_sequence_get_patch)
    registry.register("PY19-PAYMENT-REF-MEMO-001", generate_py_payment_ref_memo_patch)
    registry.register("PY19-USERS-GROUPS-ID-001", generate_py_users_groups_id_patch)
    registry.register("PY19-ACCOUNT-DEPRECATED-001", generate_py_account_deprecated_patch)
    registry.register("PY19-PRODUCT-TYPE-STORABLE-001", generate_py_product_type_storable_patch)
    registry.register("PY19-PICKING-MOVE-IDS-001", generate_py_picking_move_ids_patch)
    registry.register("PY19-USER-HAS-GROUPS-001", generate_py_user_has_groups_patch)
    registry.register("PY19-COMPANY-DEFAULT-GET-001", generate_py_company_default_get_patch)
    registry.register("PY19-MODEL-FLUSH-001", generate_py_model_flush_patch)
    registry.register("PY19-UOM-CATEGORY-COMPARE-001", generate_py_uom_category_compare_patch)
    registry.register("PY19-INVOICE-WIDGET-JSON-LOADS-001", generate_py_invoice_widget_json_loads_patch)
    registry.register("PY19-PAYMENT-ACTION-CANCEL-001", generate_py_payment_action_cancel_patch)
    registry.register("PY19-SALE-LINE-TAX-ID-001", generate_py_sale_line_tax_id_patch)
    registry.register("PY19-ENV-CONTEXT-ASSIGN-001", generate_py_env_context_assign_patch)
    registry.register("PY19-PARTNER-MOBILE-001", generate_py_partner_mobile_patch)
    registry.register("PY19-MOVE-DATE-INVOICE-001", generate_py_move_date_invoice_patch)
    registry.register("PY19-SELF-CONTEXT-001", generate_py_self_context_patch)
    registry.register("CSV19-ACL-DUPLICATE-ID-001", generate_csv_duplicate_xmlid_patch)
    registry.register("XML19-QWEB-PARTNER-MOBILE-001", generate_xml_qweb_partner_mobile_patch)
    registry.register("XML19-PRODUCT-TYPE-STORABLE-001", generate_xml_product_type_storable_patch)
    registry.register("XML19-ACT-WINDOW-SHORTCUT-001", generate_xml_act_window_shortcut_patch)
    registry.register("PY16-FIELD-TRACK-VISIBILITY-001", generate_py_field_track_visibility_patch)
    registry.register("XML16-LEGACY-OPENERP-ROOT-001", generate_xml_legacy_openerp_root_patch)
    registry.register("XML17-LIST-COLUMN-INVISIBLE-001", generate_xml_list_column_invisible_patch)
    registry.register("XML17-QWEB-T-ESC-001", generate_xml_qweb_t_esc_patch)
    registry.register("JS17-MISSING-ODOO-MODULE-001", generate_js_missing_odoo_module_patch)
    registry.register("JS17-PATCH-SIGNATURE-001", generate_js_patch_signature_patch)
    registry.register("MAN17-POS-ASSETS-BUNDLE-001", generate_manifest_pos_assets_bundle_patch)
    registry.register("XML18-ACCOUNT-COMPANY-IDS-001", generate_xml_account_company_ids_patch)
    registry.register("PY18-ACCOUNT-COMPANY-IDS-001", generate_py_account_company_ids_patch)
    registry.register("XML19-ACCOUNT-DEPRECATED-DOMAIN-001", generate_xml_account_deprecated_domain_patch)
    registry.register("PY19-ACCOUNT-DEPRECATED-DOMAIN-001", generate_py_account_deprecated_domain_patch)
    registry.register("PY19-FIELDS-DATE-DATETIME-001", generate_py_fields_date_datetime_patch)
    registry.register("PY19-IMPORT-TOOLS-MISC-XLSXWRITER-001", generate_py_tools_misc_xlsxwriter_patch)
    registry.register("XML19-VIEW-CONTEXT-ACTIVE-ID-001", generate_xml_view_context_active_id_patch)
    return registry


class FixEngine:
    """
    Orchestrates safe automated migrations.
    Enforces the mandatory sequence:
    git clean -> eligibility -> read -> patch -> in-memory trial -> postvalidation -> atomic write -> rescan.
    """

    def __init__(
        self,
        fixer_registry: FixerRegistry | None = None,
        rule_registry: RuleRegistry | None = None,
        target_index: Any = None,
        project_context: dict[str, Any] | None = None,
        source_version: int = 16,
        target_version: int = 19,
    ) -> None:
        self.fixers = fixer_registry or get_default_fixer_registry()
        self.rules = rule_registry or get_starter_rule_registry()
        self.target_index = target_index
        self.project_context = project_context or {}
        self.source_version = int(source_version)
        self.target_version = int(target_version)
        self._rescan_engine: RuleEngine | None = None
        self._last_rescan_error: str | None = None

    def propose(
        self,
        finding: Finding,
        original_content: str | None = None,
    ) -> tuple[FixResult, PatchPlan | None]:
        """
        Compute a proposed patch without modifying any source files.
        Returns: (FixResult, PatchPlan if applicable)
        """
        rule = self.rules.get(finding.rule_id)
        if not rule:
            return FixResult(
                rule_id=finding.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_NOT_ALLOWLISTED,
                reason=f"Unknown rule ID '{finding.rule_id}'.",
                finding_id=finding.id,
            ), None

        if not rule.applies(self.source_version, self.target_version):
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_UNSAFE,
                reason=(
                    f"Rule '{rule.rule_id}' ({rule.from_min}..{rule.from_max} -> {rule.to_min}..{rule.to_max}) "
                    f"is not applicable to migration {self.source_version} -> {self.target_version}."
                ),
                finding_id=finding.id,
            ), None

        # Eligibility check against allowlist and lifecycle
        rejection = self.fixers.check_eligibility(rule)
        if rejection:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=rejection.status,
                reason=rejection.reason,
                finding_id=finding.id,
            ), None

        from odoo_migrator.domain.enums import FixPolicy, FixRisk
        if finding.fix_policy is not FixPolicy.SAFE_AUTO:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_UNSAFE,
                reason=f"Finding fix_policy '{finding.fix_policy.value}' does not permit automated fixes.",
                finding_id=finding.id,
            ), None

        if finding.fix_risk is not FixRisk.MECHANICAL:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_UNSAFE,
                reason=f"Finding fix_risk '{finding.fix_risk.value}' is not MECHANICAL.",
                finding_id=finding.id,
            ), None

        # Read content if not supplied
        if original_content is None:
            try:
                original_content = Path(finding.file_path).read_text(encoding="utf-8")
            except Exception as e:
                return FixResult(
                    rule_id=rule.rule_id,
                    file_path=finding.file_path,
                    status=FixStatus.FAILED_WRITE,
                    reason=f"Cannot read file '{finding.file_path}': {e}",
                    finding_id=finding.id,
                ), None

        fixer_fn = self.fixers.get(rule.rule_id)
        if not fixer_fn:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_NOT_ALLOWLISTED,
                reason=f"No fixer function registered for rule '{rule.rule_id}'.",
                finding_id=finding.id,
            ), None

        fixer_ctx = {
            **self.project_context,
            "target_index": self.target_index,
            "source_version": self.source_version,
            "target_version": self.target_version,
        }
        plan_or_result = fixer_fn(finding, rule, original_content, fixer_ctx)
        if isinstance(plan_or_result, FixResult):
            return plan_or_result, None

        patch_plan: PatchPlan = plan_or_result

        # Validate trial patch in memory
        try:
            candidate_text = patch_plan.apply_in_memory(original_content)
        except Exception as e:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.FAILED_VALIDATION,
                reason=f"In-memory patch application failed: {e}",
                finding_id=finding.id,
            ), None

        # Validate postconditions
        if finding.file_path.endswith(".xml"):
            valid, reason = validate_xml_postconditions(candidate_text, original_content, finding.file_path)
        else:
            valid, reason = validate_postconditions_for_file(candidate_text, original_content, finding.file_path)
        if not valid:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.FAILED_VALIDATION,
                reason=reason,
                finding_id=finding.id,
            ), None

        # Rescan in-memory candidate to verify finding disappears
        self._last_rescan_error = None
        is_cleared = self._verify_rescan_cleared(finding, candidate_text, original_content=original_content)
        if not is_cleared:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.FAILED_VALIDATION,
                reason=self._last_rescan_error or "Rescan of transformed content still reproduces the original finding.",
                finding_id=finding.id,
            ), None

        # Compute diff
        rel_label = finding.file_path.lstrip("/")
        diff_lines = list(
            difflib.unified_diff(
                original_content.splitlines(keepends=True),
                candidate_text.splitlines(keepends=True),
                fromfile=f"a/{rel_label}",
                tofile=f"b/{rel_label}",
            )
        )
        diff_text = "".join(diff_lines)

        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.APPLIED,
            reason="Safe patch computed and validated successfully.",
            changed=True,
            finding_id=finding.id,
            original_digest=patch_plan.source_digest,
            diff=diff_text,
        ), patch_plan

    def apply(
        self,
        finding: Finding,
        allow_dirty: bool = False,
        backup_dir: Path | str | None = None,
        _prechecked_git_clean: tuple[bool, str] | None = None,
    ) -> FixResult:
        """
        Apply a safe patch atomically to disk following strict validation.
        Rolls back completely if any validation or write step fails.
        """
        # Git working tree clean check
        if _prechecked_git_clean is not None:
            is_clean, git_reason = _prechecked_git_clean
        else:
            is_clean, git_reason = check_git_clean(finding.file_path, allow_dirty=allow_dirty)
        if not is_clean:
            return FixResult(
                rule_id=finding.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_UNSAFE,
                reason=git_reason,
                finding_id=finding.id,
            )

        # Read current content
        path = Path(finding.file_path)
        if not path.exists():
            return FixResult(
                rule_id=finding.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_STALE,
                reason=f"File '{finding.file_path}' does not exist on disk.",
                finding_id=finding.id,
            )

        try:
            current_content = path.read_text(encoding="utf-8")
        except Exception as e:
            return FixResult(
                rule_id=finding.rule_id,
                file_path=finding.file_path,
                status=FixStatus.FAILED_WRITE,
                reason=f"Failed to read '{finding.file_path}': {e}",
                finding_id=finding.id,
            )

        # Propose and validate patch
        prop_result, patch_plan = self.propose(finding, original_content=current_content)
        if patch_plan is None:
            return prop_result

        # Transform candidate content
        candidate_content = patch_plan.apply_in_memory(current_content)

        # Optional backup
        if backup_dir:
            try:
                b_dir = Path(backup_dir)
                if is_protected_reference_tree(b_dir):
                    raise PermissionError(f"Refusing to write backup inside protected reference tree: {b_dir}")
                b_dir.mkdir(parents=True, exist_ok=True)
                b_file = b_dir / f"{uuid.uuid4().hex}-{path.name}.orig"
                with b_file.open("xb") as bf:
                    bf.write(current_content.encode("utf-8"))
            except Exception as e:
                return FixResult(
                    rule_id=finding.rule_id,
                    file_path=finding.file_path,
                    status=FixStatus.FAILED_WRITE,
                    reason=f"Backup creation failed: {e}",
                    finding_id=finding.id,
                )

        # Atomic replacement
        try:
            atomic_write_text(path, candidate_content)
        except Exception as e:
            return FixResult(
                rule_id=finding.rule_id,
                file_path=finding.file_path,
                status=FixStatus.FAILED_WRITE,
                reason=str(e),
                finding_id=finding.id,
            )

        return FixResult(
            rule_id=finding.rule_id,
            file_path=finding.file_path,
            status=FixStatus.APPLIED,
            reason="Safely applied patch and verified postconditions.",
            changed=True,
            finding_id=finding.id,
            original_digest=patch_plan.source_digest,
            diff=prop_result.diff,
        )

    def _scan_findings_for_text(
        self,
        finding: Finding,
        text: str,
        only_rule_ids: set[str] | frozenset[str] | None = None,
    ) -> list[Finding]:
        scope_str = str(finding.scope.value if hasattr(finding.scope, "value") else finding.scope)
        mod_name = (finding.metadata or {}).get("module") or "custom"
        file_name = Path(finding.file_path).name
        if file_name in ("__manifest__.py", "__openerp__.py"):
            data = ast.literal_eval(text)
            if not isinstance(data, dict):
                raise ValueError("Manifest is not a dict")
            obs_list = ManifestScanner.scan(
                data,
                module=mod_name,
                file=finding.file_path,
                scope=scope_str,
            )
        elif finding.file_path.endswith(".py"):
            obs_list = PythonScanner.scan_text(
                text,
                module=mod_name,
                file=finding.file_path,
                scope=scope_str,
            )
        elif finding.file_path.endswith((".js", ".ts")):
            obs_list = JavaScriptScanner.scan_text(
                text,
                module=mod_name,
                file=finding.file_path,
                scope=scope_str,
            )
        elif finding.file_path.endswith((".scss", ".css")):
            obs_list = ScssScanner.scan_text(
                text,
                module=mod_name,
                file=finding.file_path,
                scope=scope_str,
            )
        elif finding.file_path.replace("\\", "/").endswith("static/description/index.html"):
            obs_list = DescriptionScanner.scan_text(
                text,
                module=mod_name,
                file=finding.file_path,
                scope=scope_str,
            )
        elif finding.file_path.endswith(".csv"):
            obs_list = CsvScanner.scan_text(
                text,
                module=mod_name,
                file=finding.file_path,
                scope=scope_str,
            )
        else:
            obs_list = XmlScanner.scan_text(
                text,
                module=mod_name,
                file=finding.file_path,
                scope=scope_str,
            )
        if self._rescan_engine is None:
            self._rescan_engine = RuleEngine(self.rules, evaluators=build_starter_evaluator_registry())
        return self._rescan_engine.evaluate(
            obs_list,
            self.target_index,
            source_version=self.source_version,
            target_version=self.target_version,
            project_context=self.project_context,
            only_rule_ids=only_rule_ids,
        )

    def _verify_rescan_cleared(
        self,
        finding: Finding,
        candidate_text: str,
        original_content: str | None = None,
    ) -> bool:
        """Rescan candidate text to ensure the target finding is resolved and no parse errors arose."""
        self._last_rescan_error = None
        target_rule_only = {finding.rule_id}
        try:
            new_findings = self._scan_findings_for_text(finding, candidate_text, only_rule_ids=target_rule_only)
            if original_content is not None and (
                original_content.count("\n") != candidate_text.count("\n")
                or finding.rule_id in {"MAN19-DEP-MISSING-001", "CSV19-ACL-DUPLICATE-ID-001"}
            ):
                old_findings = self._scan_findings_for_text(finding, original_content, only_rule_ids=target_rule_only)
                old_rule_count = sum(1 for f in old_findings if f.rule_id == finding.rule_id)
                new_rule_count = sum(1 for f in new_findings if f.rule_id == finding.rule_id)
                return new_rule_count < old_rule_count
            for nf in new_findings:
                if nf.rule_id == finding.rule_id and nf.start_line == finding.start_line:
                    if finding.fix_policy is FixPolicy.SAFE_AUTO and nf.fix_policy is FixPolicy.MANUAL:
                        continue
                    return False
            return True
        except Exception as exc:
            self._last_rescan_error = f"Rescan of transformed content failed: {exc}"
            return False

    def run(
        self,
        findings: list[Finding],
        safe: bool = False,
        propose: bool = False,
        allow_dirty: bool = False,
        backup_dir: Path | str | None = None,
    ) -> tuple[list[FixResult], FixAccounting]:
        """
        Execute batch fixing across findings with per-finding accounting.
        """
        accounting = FixAccounting(findings_detected=len(findings))
        results: list[FixResult] = []

        if safe and not propose:
            # Apply in bottom-up line order per file so multi-line edits do not shift earlier lines
            exec_findings = sorted(
                findings,
                key=lambda f: (f.file_path, -f.start_line, f.rule_id, f.fingerprint),
            )
            git_clean_cache: dict[Path, tuple[bool, str]] = {}
            prechecked_by_path: dict[str, tuple[bool, str]] = {
                fp: check_git_clean(fp, allow_dirty=allow_dirty, clean_cache=git_clean_cache)
                for fp in dict.fromkeys(f.file_path for f in exec_findings)
            }
            results_by_key: list[tuple[tuple[str, int, str, str], FixResult]] = []
            for finding in exec_findings:
                res = self.apply(
                    finding,
                    allow_dirty=allow_dirty,
                    backup_dir=backup_dir,
                    _prechecked_git_clean=prechecked_by_path[finding.file_path],
                )
                accounting.record(res)
                results_by_key.append(
                    ((finding.file_path, finding.start_line, finding.rule_id, finding.fingerprint), res)
                )
            results_by_key.sort(key=lambda item: item[0])
            results = [item[1] for item in results_by_key]
            return results, accounting

        # Deterministic sorting of findings: by file, line, rule
        sorted_findings = sorted(
            findings,
            key=lambda f: (f.file_path, f.start_line, f.rule_id, f.fingerprint),
        )

        # Process per file
        for finding in sorted_findings:
            if propose:
                res, plan = self.propose(finding)
                results.append(res)
                if res.status is FixStatus.APPLIED:
                    accounting.patches_proposed += 1
                    accounting.patches_validated += 1
            else:
                # Neither safe nor propose specified
                results.append(
                    FixResult(
                        rule_id=finding.rule_id,
                        file_path=finding.file_path,
                        status=FixStatus.SKIPPED_UNSAFE,
                        reason="Automated fix requires either '--safe' or '--propose' flag.",
                        finding_id=finding.id,
                    )
                )

        return results, accounting
