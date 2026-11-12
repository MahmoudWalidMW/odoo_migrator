"""Fixer registry with explicit allowlist enforcement."""

from typing import Any, Callable
from odoo_migrator.domain.finding import Finding
from odoo_migrator.domain.enums import FixPolicy, FixRisk
from odoo_migrator.rules.registry import RuleDefinition, RuleLifecycle
from .models import FixResult, FixStatus, PatchPlan

# Safe-Fix Allowlist: Strictly mechanical, deterministic, postcondition-validated rules
SAFE_FIX_ALLOWLIST: frozenset[str] = frozenset({
    "XML19-DESCRIPTION-XML-DECLARATION-001",
    "XML19-RES-GROUPS-USERS-001",
    "XML19-VIEW-ACTION-REF-QUALIFY-001",
    "XML18-VIEW-TREE-LIST-001",
    "MAN19-VERSION-PREFIX-001",
    "XML18-ACT-VIEW-MODE-TREE-001",
    "XML18-VIEW-TYPE-TREE-001",
    "PY18-ACT-VIEW-MODE-TREE-001",
    "PY19-HTTP-ROUTE-JSON-001",
    "PY16-FIELD-PARAM-SELECT-001",
    "PY19-FIELD-PARAM-BOOL-STRING-001",
    "XML17-VIEW-STATES-001",
    "XML17-VIEW-ATTRS-001",
    "XML18-VIEW-CHATTER-001",
    "XML19-CRON-NUMBERCALL-001",
    "XML19-SEARCH-GROUP-001",
    "XML19-KANBAN-BOX-001",
    "PY19-ORM-SQL-CONSTRAINTS-001",
    "MAN19-DEP-MISSING-001",
    "XML19-VIEW-XPATH-BROKEN-001",
    "XML19-VIEW-INHERIT-MISSING-001",
    "PY17-ORM-NAME-GET-001",
    "PY19-MODEL-INHERIT-MISSING-001",
    "PY19-IMPORT-OSV-001",
    "PY16-DECO-API-MULTI-001",
    "PY19-IMPORT-DECIMAL-PRECISION-001",
    "PY19-IMPORT-WARNING-EXC-001",
    "PY19-IMPORT-TOOLS-EMAIL-RE-001",
    "PY19-MODEL-STOCK-VALUATION-LAYER-001",
    "XML19-VIEW-STOCK-VALUATION-LAYER-001",
    "XML19-VIEW-MODEL-RENAMED-001",
    "XML19-RECORD-REF-REMAP-001",
    "XML19-FIELD-EVAL-BARE-REF-001",
    "PY19-FIELD-UOM-CATEGORY-001",
    "XML19-VIEW-UOM-CATEGORY-001",
    "XML19-RES-GROUPS-CATEGORY-HIDDEN-001",
    "XML19-FIELD-GROUPS-ID-001",
    "PY19-METHOD-CLEAR-CACHES-001",
    "PY19-PAYSLIP-CONTRACT-ID-001",
    "PY19-API-DEPENDS-RENAMED-PATH-001",
    "PY17-STOCK-MOVE-LINE-QTY-DONE-001",
    "PY19-PURCHASE-ORDER-LINE-UOM-001",
    "PY19-STOCK-QUANT-APPLY-INVENTORY-001",
    "PY19-STOCK-QUANT-INVENTORY-MOVE-VALUES-001",
    "PY19-ACCOUNT-REPORT-GET-LINES-001",
    "MAN19-DEP-COMODEL-001",
    "XML19-CRON-DOALL-001",
    "XML19-REMOVED-GROUP-FIELDS-001",
    "XML19-VIEW-FIELD-RENAME-001",
    "XML19-ACT-WINDOW-TARGET-INLINE-001",
    "XML19-RES-CONFIG-SETTINGS-001",
    "XML19-REPORT-TAG-001",
    "PY19-CREATE-MODEL-MULTI-001",
    "PY19-IR-SEQUENCE-GET-001",
})

FixerFn = Callable[[Finding, RuleDefinition, str, dict[str, Any]], PatchPlan | FixResult]


class FixerRegistry:
    """
    Deterministic registry mapping rule IDs to fixer functions.
    Enforces that only allowlisted, PROMOTED rules with SAFE_AUTO policy are eligible.
    """

    def __init__(self) -> None:
        self._fixers: dict[str, FixerFn] = {}

    def register(self, rule_id: str, fixer: FixerFn) -> None:
        """Register a fixer function for an allowlisted rule ID."""
        if rule_id not in SAFE_FIX_ALLOWLIST:
            raise ValueError(f"Rule '{rule_id}' is not permitted in the safe-fix allowlist: {sorted(SAFE_FIX_ALLOWLIST)}")
        self._fixers[rule_id] = fixer

    def get(self, rule_id: str) -> FixerFn | None:
        return self._fixers.get(rule_id)

    def is_allowlisted(self, rule_id: str) -> bool:
        return rule_id in SAFE_FIX_ALLOWLIST and rule_id in self._fixers

    def allowlisted_rule_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._fixers.keys()))

    def check_eligibility(self, rule: RuleDefinition) -> FixResult | None:
        """
        Verify rule eligibility against lifecycle, fix_policy, fix_risk, and allowlist.
        Returns a rejection FixResult if ineligible, or None if eligible.
        """
        if rule.lifecycle is not RuleLifecycle.PROMOTED:
            return FixResult(
                rule_id=rule.rule_id,
                file_path="",
                status=FixStatus.SKIPPED_UNSAFE,
                reason=f"Rule lifecycle '{rule.lifecycle.value}' is not PROMOTED.",
            )

        if rule.fix_policy is not FixPolicy.SAFE_AUTO:
            return FixResult(
                rule_id=rule.rule_id,
                file_path="",
                status=FixStatus.SKIPPED_UNSAFE,
                reason=f"Rule fix_policy '{rule.fix_policy.value}' does not permit automated fixes.",
            )

        if rule.fix_risk is not FixRisk.MECHANICAL:
            return FixResult(
                rule_id=rule.rule_id,
                file_path="",
                status=FixStatus.SKIPPED_UNSAFE,
                reason=f"Rule fix_risk '{rule.fix_risk.value}' is not MECHANICAL.",
            )

        if rule.rule_id not in SAFE_FIX_ALLOWLIST:
            return FixResult(
                rule_id=rule.rule_id,
                file_path="",
                status=FixStatus.SKIPPED_NOT_ALLOWLISTED,
                reason=f"Rule '{rule.rule_id}' is not in the Phase 5 safe-fix allowlist.",
            )

        if rule.rule_id not in self._fixers:
            return FixResult(
                rule_id=rule.rule_id,
                file_path="",
                status=FixStatus.SKIPPED_NOT_ALLOWLISTED,
                reason=f"No fixer implementation registered for allowlisted rule '{rule.rule_id}'.",
            )

        return None
