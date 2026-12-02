"""Strict, source-preserving rewriters for MAN19-VERSION-PREFIX-001 and MAN19-DEP-MISSING-001."""

import ast
import re
from typing import Any

from odoo_migrator.domain.finding import Finding
from odoo_migrator.migration_knowledge.versioned_knowledge import (
    get_asset_bundle_remaps,
    get_module_remaps,
)
from odoo_migrator.rules.registry import RuleDefinition
from ..models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest
from .common import ast_pos_to_char_offset as _ast_pos_to_char_offset

# Verified Odoo 19 module merges/renames
_KNOWN_MODULE_REMAPS: dict[str, str] = get_module_remaps(19)


def _compute_migrated_version(version_str: str, target_version: int = 19) -> str | None:
    """Compute migrated version string prefixed with '{target_version}.0.' or None if ambiguous."""
    prefix = f"{target_version}.0."
    if version_str.startswith(prefix):
        return version_str

    # 5-part or 4-part version starting with major.minor.x (e.g. 16.0.1.0.0 or 16.0.1.0)
    match_prefixed = re.match(r"^(?:1[0-9])\.\d+\.(\d+(?:\.\d+){1,3})$", version_str)
    if match_prefixed:
        return f"{prefix}{match_prefixed.group(1)}"

    # 2-part or 3-part semantic version without Odoo major prefix (e.g. 1.0 or 1.0.0)
    match_short = re.match(r"^(\d+\.\d+(?:\.\d+)?)$", version_str)
    if match_short:
        short_ver = match_short.group(1)
        if re.match(r"^1[0-8]\.0$", short_ver):
            return f"{prefix}1.0.0"
        if short_ver.count(".") == 1:
            return f"{prefix}{short_ver}.0"
        return f"{prefix}{short_ver}"

    # Bare Odoo major version string (e.g. '16' or '17')
    if re.match(r"^1[0-8]$", version_str):
        return f"{prefix}1.0.0"

    return None


def generate_manifest_version_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Generate a source-preserving PatchPlan updating the manifest 'version' prefix to '19.0.'."""
    try:
        tree = ast.parse(original_text)
        manifest_val = ast.literal_eval(original_text)
    except Exception as exc:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason=f"Manifest cannot be parsed as a valid Python literal dict: {exc}",
            finding_id=finding.id,
        )

    if not isinstance(manifest_val, dict):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason="Manifest root expression is not a dictionary.",
            finding_id=finding.id,
        )

    target_version = int(context.get("target_version", 19))
    expected_prefix = f"{target_version}.0."

    # Find the top-level ast.Dict
    dict_node: ast.Dict | None = None
    for node in tree.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Dict):
            dict_node = node.value
            break

    if dict_node is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Could not locate top-level dictionary AST node in manifest.",
            finding_id=finding.id,
        )

    version_val_node: ast.Constant | None = None
    for key_node, val_node in zip(dict_node.keys, dict_node.values):
        if isinstance(key_node, ast.Constant) and key_node.value == "version":
            if isinstance(val_node, ast.Constant) and isinstance(val_node.value, str):
                version_val_node = val_node
                break

    if version_val_node is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No string literal 'version' key found in manifest dictionary.",
            finding_id=finding.id,
        )

    current_version = version_val_node.value
    if current_version.startswith(expected_prefix):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_ALREADY_FIXED,
            reason=f"Manifest version '{current_version}' already starts with '{expected_prefix}'.",
            finding_id=finding.id,
        )

    new_version = _compute_migrated_version(current_version, target_version=target_version)
    if not new_version:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Cannot deterministically migrate non-standard version string '{current_version}'.",
            finding_id=finding.id,
        )

    if (
        version_val_node.lineno is None
        or version_val_node.col_offset is None
        or version_val_node.end_lineno is None
        or version_val_node.end_col_offset is None
    ):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Version AST node lacks exact source span coordinates.",
            finding_id=finding.id,
        )

    lines = original_text.splitlines(keepends=True)
    start_char = _ast_pos_to_char_offset(lines, version_val_node.lineno, version_val_node.col_offset)
    end_char = _ast_pos_to_char_offset(lines, version_val_node.end_lineno, version_val_node.end_col_offset)
    raw_literal = original_text[start_char:end_char]

    if len(raw_literal) < 2 or raw_literal[0] not in ("'", '"') or raw_literal[-1] != raw_literal[0]:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Unexpected quote style on version literal: {raw_literal!r}",
            finding_id=finding.id,
        )

    quote_char = raw_literal[0]
    replacement = f"{quote_char}{new_version}{quote_char}"

    edit = SourceEdit(
        start_byte=start_char,
        end_byte=end_char,
        replacement=replacement,
        description=f"Update manifest version from '{current_version}' to '{new_version}'",
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("manifest_version_has_target_prefix",),
        required_validators=("manifest_literal_eval", "rescan_clears_finding"),
        metadata={"old_version": current_version, "new_version": new_version},
    )


def generate_manifest_comodel_dependency_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Add the provider module reported by MAN19-DEP-COMODEL to manifest depends."""
    dependency = finding.target_context.get("dependency")
    if not isinstance(dependency, str) or not dependency:
        for evidence in finding.evidence:
            dependency = (evidence.metadata or {}).get("dependency")
            if isinstance(dependency, str) and dependency:
                break
    if not isinstance(dependency, str) or not dependency:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_AMBIGUOUS,
                         "Missing provider dependency in finding evidence.", finding_id=finding.id)
    try:
        tree = ast.parse(original_text)
        manifest = ast.literal_eval(original_text)
    except Exception as exc:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_UNSAFE,
                         f"Manifest cannot be parsed as a Python literal: {exc}", finding_id=finding.id)
    if not isinstance(manifest, dict):
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_UNSAFE,
                         "Manifest root is not a dictionary.", finding_id=finding.id)
    dict_node = next((n.value for n in tree.body if isinstance(n, ast.Expr) and isinstance(n.value, ast.Dict)), None)
    if dict_node is None:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_AMBIGUOUS,
                         "Could not locate manifest dictionary.", finding_id=finding.id)
    deps_node = None
    deps_value = manifest.get("depends", [])
    for key_node, value_node in zip(dict_node.keys, dict_node.values):
        if isinstance(key_node, ast.Constant) and key_node.value == "depends":
            deps_node = value_node
            break
    if deps_node is None or not isinstance(deps_node, (ast.List, ast.Tuple, ast.Set)):
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_AMBIGUOUS,
                         "Manifest depends is not a literal list/tuple/set.", finding_id=finding.id)
    if dependency in deps_value:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_ALREADY_FIXED,
                         f"Dependency '{dependency}' is already declared.", finding_id=finding.id)
    if deps_node.end_lineno is None or deps_node.end_col_offset is None:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_AMBIGUOUS,
                         "Manifest depends node lacks exact source coordinates.", finding_id=finding.id)
    lines = original_text.splitlines(keepends=True)
    close = _ast_pos_to_char_offset(lines, deps_node.end_lineno, deps_node.end_col_offset) - 1
    raw = original_text[_ast_pos_to_char_offset(lines, deps_node.lineno, deps_node.col_offset):close + 1]
    quote = '"' if '"' in raw and "'" not in raw else "'"
    literal = f"{quote}{dependency}{quote}"
    if len(raw.splitlines()) == 1:
        body = raw[:-1].rstrip()
        if raw.strip() in ("[]", "()", "set()"):
            replacement = literal
        elif body.endswith(","):
            replacement = f" {literal}"
        else:
            replacement = f", {literal}"
        edit_start = close
        edit_end = close
    else:
        indent = re.match(r"\s*", lines[deps_node.end_lineno - 1]).group(0)
        # Check if the last element already has a trailing comma before any comment
        separator = ","
        if deps_node.elts:
            last_elt = deps_node.elts[-1]
            if last_elt.end_lineno is not None and last_elt.end_col_offset is not None:
                last_end = _ast_pos_to_char_offset(lines, last_elt.end_lineno, last_elt.end_col_offset)
                span_after = original_text[last_end:close]
                first_code = span_after.split("#")[0]
                if "," in first_code:
                    separator = ""
        elif raw.strip() in ("[]", "()", "set()"):
            separator = ""
        replacement = f"{separator}\n{indent}{literal},"
        edit_start = close
        edit_end = close
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(SourceEdit(edit_start, edit_end, replacement, f"Add '{dependency}' to manifest depends"),),
        expected_postconditions=("manifest_declares_provider_dependency",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_manifest_dep_remap_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Remap or deduplicate known merged/renamed Odoo 19 module dependencies in __manifest__.py."""
    missing_dep = (finding.metadata or {}).get("dependency") or (finding.metadata or {}).get("key")
    if not missing_dep:
        for ev in finding.evidence:
            if isinstance(ev.metadata, dict) and ev.metadata.get("dependency"):
                missing_dep = ev.metadata["dependency"]
                break

    target_version = int(context.get("target_version", 19))
    module_remaps = get_module_remaps(target_version)
    if not missing_dep or missing_dep not in module_remaps:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Dependency '{missing_dep}' has no known automatic Odoo {target_version} module remapping; requires manual review.",
            finding_id=finding.id,
        )

    replacement_dep = module_remaps[missing_dep]
    target_index = context.get("target_index")
    if target_index is not None and not target_index.has_module(replacement_dep):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Mapped target module '{replacement_dep}' is not present in the target index.",
            finding_id=finding.id,
        )

    try:
        tree = ast.parse(original_text)
        manifest_val = ast.literal_eval(original_text)
    except Exception as exc:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason=f"Manifest cannot be parsed as a valid Python literal dict: {exc}",
            finding_id=finding.id,
        )

    if not isinstance(manifest_val, dict):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason="Manifest root expression is not a dictionary.",
            finding_id=finding.id,
        )

    dict_node: ast.Dict | None = None
    for node in tree.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Dict):
            dict_node = node.value
            break

    if dict_node is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Could not locate top-level dictionary AST node in manifest.",
            finding_id=finding.id,
        )

    depends_node: ast.List | ast.Tuple | None = None
    for key_node, val_node in zip(dict_node.keys, dict_node.values):
        if isinstance(key_node, ast.Constant) and key_node.value == "depends":
            if isinstance(val_node, (ast.List, ast.Tuple)):
                depends_node = val_node
                break

    if depends_node is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No list/tuple 'depends' key found in manifest dictionary.",
            finding_id=finding.id,
        )

    target_elt: ast.Constant | None = None
    existing_deps: set[str] = set()
    for elt in depends_node.elts:
        if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
            existing_deps.add(elt.value)
            if elt.value == missing_dep and target_elt is None:
                target_elt = elt

    if target_elt is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_ALREADY_FIXED,
            reason=f"Dependency '{missing_dep}' is no longer present in manifest depends.",
            finding_id=finding.id,
        )

    if (
        target_elt.lineno is None
        or target_elt.col_offset is None
        or target_elt.end_lineno is None
        or target_elt.end_col_offset is None
    ):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Dependency AST node lacks exact source span coordinates.",
            finding_id=finding.id,
        )

    lines = original_text.splitlines(keepends=True)
    start_char = _ast_pos_to_char_offset(lines, target_elt.lineno, target_elt.col_offset)
    end_char = _ast_pos_to_char_offset(lines, target_elt.end_lineno, target_elt.end_col_offset)
    raw_literal = original_text[start_char:end_char]
    quote_char = raw_literal[0] if raw_literal and raw_literal[0] in ("'", '"') else "'"

    if replacement_dep not in existing_deps:
        edit = SourceEdit(
            start_byte=start_char,
            end_byte=end_char,
            replacement=f"{quote_char}{replacement_dep}{quote_char}",
            description=f"Remap dependency '{missing_dep}' to '{replacement_dep}'",
        )
    else:
        # Replacement dependency already exists in 'depends': remove the redundant entry cleanly
        line_idx = target_elt.lineno - 1
        line_text = lines[line_idx]
        line_start = sum(len(l) for l in lines[:line_idx])
        stripped_line = line_text.strip()
        if stripped_line in (f"'{missing_dep}',", f'"{missing_dep}",', f"'{missing_dep}'", f'"{missing_dep}"'):
            edit = SourceEdit(
                start_byte=line_start,
                end_byte=line_start + len(line_text),
                replacement="",
                description=f"Remove redundant merged dependency '{missing_dep}' ('{replacement_dep}' already present)",
            )
        else:
            rm_end = end_char
            while rm_end < len(original_text) and original_text[rm_end] in (" ", "\t"):
                rm_end += 1
            if rm_end < len(original_text) and original_text[rm_end] == ",":
                rm_end += 1
                while rm_end < len(original_text) and original_text[rm_end] in (" ", "\t"):
                    rm_end += 1
            else:
                rm_start = start_char
                while rm_start > 0 and original_text[rm_start - 1] in (" ", "\t"):
                    rm_start -= 1
                if rm_start > 0 and original_text[rm_start - 1] == ",":
                    start_char = rm_start - 1
            edit = SourceEdit(
                start_byte=start_char,
                end_byte=rm_end,
                replacement="",
                description=f"Remove redundant merged dependency '{missing_dep}' ('{replacement_dep}' already present)",
            )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("manifest_dep_remapped",),
        required_validators=("manifest_literal_eval", "rescan_clears_finding"),
    )


def generate_manifest_pos_assets_bundle_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Rename legacy 'point_of_sale.assets' key in __manifest__.py['assets'] to 'point_of_sale._assets_pos'."""
    target_version = int(context.get("target_version", 19))
    bundle_remaps = get_asset_bundle_remaps(target_version)
    old_bundle = (finding.target_context or {}).get("old_bundle") or "point_of_sale.assets"
    new_bundle = bundle_remaps.get(old_bundle)
    if not new_bundle:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"No automatic bundle remap configured for '{old_bundle}' in Odoo {target_version}.",
            finding_id=finding.id,
        )

    try:
        tree = ast.parse(original_text)
        manifest_val = ast.literal_eval(original_text)
    except Exception as exc:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason=f"Manifest cannot be parsed as a valid Python literal dict: {exc}",
            finding_id=finding.id,
        )

    if not isinstance(manifest_val, dict):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason="Manifest root expression is not a dictionary.",
            finding_id=finding.id,
        )

    dict_node = next(
        (n.value for n in tree.body if isinstance(n, ast.Expr) and isinstance(n.value, ast.Dict)),
        None,
    )
    if dict_node is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Could not locate top-level dictionary AST node in manifest.",
            finding_id=finding.id,
        )

    assets_node: ast.Dict | None = None
    for k_node, v_node in zip(dict_node.keys, dict_node.values):
        if isinstance(k_node, ast.Constant) and k_node.value == "assets" and isinstance(v_node, ast.Dict):
            assets_node = v_node
            break

    if assets_node is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No dictionary 'assets' key found in manifest.",
            finding_id=finding.id,
        )

    existing_bundles = {
        k.value for k in assets_node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)
    }
    if old_bundle not in existing_bundles:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_ALREADY_FIXED,
            reason=f"Asset bundle '{old_bundle}' is no longer present in manifest 'assets'.",
            finding_id=finding.id,
        )
    if new_bundle in existing_bundles:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Manifest 'assets' already declares '{new_bundle}'; merge '{old_bundle}' entries manually.",
            finding_id=finding.id,
        )

    target_key_node = next(
        (k for k in assets_node.keys if isinstance(k, ast.Constant) and k.value == old_bundle),
        None,
    )
    if (
        target_key_node is None
        or target_key_node.lineno is None
        or target_key_node.col_offset is None
        or target_key_node.end_lineno is None
        or target_key_node.end_col_offset is None
    ):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Asset bundle key AST node lacks exact source coordinates.",
            finding_id=finding.id,
        )

    lines = original_text.splitlines(keepends=True)
    start_char = _ast_pos_to_char_offset(lines, target_key_node.lineno, target_key_node.col_offset)
    end_char = _ast_pos_to_char_offset(lines, target_key_node.end_lineno, target_key_node.end_col_offset)
    raw_literal = original_text[start_char:end_char]
    quote_char = raw_literal[0] if raw_literal and raw_literal[0] in ("'", '"') else "'"

    edit = SourceEdit(
        start_byte=start_char,
        end_byte=end_char,
        replacement=f"{quote_char}{new_bundle}{quote_char}",
        description=f"Rename POS asset bundle '{old_bundle}' to '{new_bundle}'",
    )
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("manifest_pos_assets_bundle_renamed",),
        required_validators=("manifest_literal_eval", "rescan_clears_finding"),
    )
