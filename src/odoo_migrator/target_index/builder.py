"""Target source index builder and query interface."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from odoo_migrator.target_index.cache import (
    compute_tree_fingerprint,
    is_cache_valid,
    load_index_cache,
    save_index_cache,
)
from odoo_migrator.target_index.manifest_indexer import index_target_modules
from odoo_migrator.target_index.models import (
    IndexCoverage,
    InheritanceCertainty,
    SourceOrigin,
    TargetAssetInfo,
    TargetFieldInfo,
    FieldPathResolution,
    TargetIndexData,
    TargetIndexMetadata,
    TargetMethodInfo,
    TargetModelInfo,
    TargetModuleInfo,
    TargetViewInfo,
    TargetXmlIdInfo,
)
from odoo_migrator.target_index.python_indexer import index_python_file
from odoo_migrator.target_index.xml_indexer import index_xml_file


class TargetSourceIndex:
    """High-level query API over indexed target Odoo source code."""

    def __init__(self, data: TargetIndexData):
        self.data = data

    @property
    def metadata(self) -> TargetIndexMetadata:
        return self.data.metadata

    @property
    def modules(self) -> dict[str, TargetModuleInfo]:
        """Canonical module mapping."""
        return self.data.modules

    @property
    def all_module_providers(self) -> dict[str, list[TargetModuleInfo]]:
        """All module providers across roots, preserving duplicate definitions."""
        return self.data.all_module_providers

    @property
    def models(self) -> dict[str, list[TargetModelInfo]]:
        return self.data.models

    @property
    def xmlids(self) -> dict[str, TargetXmlIdInfo]:
        return self.data.xmlids

    @property
    def views(self) -> dict[str, TargetViewInfo]:
        return self.data.views

    @property
    def diagnostics(self) -> list[dict[str, Any]]:
        return self.data.diagnostics

    # --- Query API ---

    def has_module(self, module_name: str) -> bool:
        return module_name in self.data.all_module_providers or module_name in self.data.modules

    def module_providers(self, module_name: str) -> list[TargetModuleInfo]:
        """Return all provider definitions for a module name (preserving duplicates)."""
        if module_name in self.data.all_module_providers:
            return list(self.data.all_module_providers[module_name])
        if module_name in self.data.modules:
            return [self.data.modules[module_name]]
        return []

    def get_module(self, module_name: str) -> TargetModuleInfo | None:
        """Return the canonical module definition according to configured source priority."""
        return self.data.modules.get(module_name)

    def module_dependencies(self, module_name: str) -> list[str]:
        return list(self.data.module_dependencies.get(module_name, []))

    def module_dependency_closure(self, module_name: str) -> set[str]:
        """Return the module and all statically declared target dependencies."""
        closure: set[str] = set()
        pending = [module_name]
        while pending:
            current = pending.pop()
            if current in closure:
                continue
            closure.add(current)
            pending.extend(self.module_dependencies(current))
        return closure

    def effective_field_definitions(
        self,
        module_name: str,
        model_name: str,
        field_name: str,
    ) -> tuple[list[TargetFieldInfo], InheritanceCertainty]:
        """Resolve a field only from providers visible through an addon's dependencies."""
        allowed_modules = self.module_dependency_closure(module_name)
        definitions = self.field_definitions(model_name, field_name)
        visible = [item for item in definitions if item.location.module in allowed_modules]
        if visible:
            certainty = max(
                (item.certainty for item in visible),
                key=lambda value: 1 if value is InheritanceCertainty.STATICALLY_INHERITED else 2,
            )
            return visible, certainty
        if module_name not in self.data.modules and module_name not in self.data.module_dependencies:
            return [], InheritanceCertainty.UNKNOWN
        return [], InheritanceCertainty.DIRECTLY_DECLARED

    def has_model(self, model_name: str) -> bool:
        return model_name in self.data.models

    def model_providers(self, model_name: str) -> list[TargetModelInfo]:
        """Return all declarations / extensions defining or inheriting this model across all providers."""
        return list(self.data.models.get(model_name, []))

    def _collect_ancestor_models(
        self, model_name: str, visited: set[str] | None = None
    ) -> tuple[list[str], bool]:
        """
        Recursively collect static ancestor models via _inherit and _inherits.
        Returns (list_of_ancestors, is_complete).
        """
        if visited is None:
            visited = set()

        if model_name in visited:
            return [], True
        visited.add(model_name)

        if model_name not in self.data.models:
            return [], False

        ancestors: list[str] = []
        is_complete = True

        for model_def in self.data.models[model_name]:
            for parent in model_def.inherits_raw:
                if parent == "<unknown>":
                    is_complete = False
                    continue
                if parent != model_name:
                    ancestors.append(parent)
                    sub_ancestors, sub_complete = self._collect_ancestor_models(parent, visited)
                    ancestors.extend(sub_ancestors)
                    if not sub_complete:
                        is_complete = False

            for delegate_parent in model_def.delegates.keys():
                ancestors.append(delegate_parent)
                sub_ancestors, sub_complete = self._collect_ancestor_models(delegate_parent, visited)
                ancestors.extend(sub_ancestors)
                if not sub_complete:
                    is_complete = False

        return list(dict.fromkeys(ancestors)), is_complete

    def field_definitions(self, model_name: str, field_name: str) -> list[TargetFieldInfo]:
        """Return all definitions of a field for a model across direct and inherited models."""
        # Direct
        direct = self.data.fields.get(model_name, {}).get(field_name, [])
        if direct:
            return list(direct)

        # Inherited
        ancestors, _ = self._collect_ancestor_models(model_name)
        inherited_defs: list[TargetFieldInfo] = []
        for anc in ancestors:
            anc_defs = self.data.fields.get(anc, {}).get(field_name, [])
            for d in anc_defs:
                inherited_defs.append(
                    TargetFieldInfo(
                        name=d.name,
                        field_type=d.field_type,
                        model_name=model_name,
                        class_name=d.class_name,
                        location=d.location,
                        comodel=d.comodel,
                        related=d.related,
                        string=d.string,
                        required=d.required,
                        readonly=d.readonly,
                        kwargs=d.kwargs,
                        certainty=InheritanceCertainty.STATICALLY_INHERITED,
                    )
                )
        return inherited_defs

    def model_has_field(
        self, model_name: str, field_name: str
    ) -> tuple[bool, InheritanceCertainty, list[TargetFieldInfo]]:
        """
        Check if a model has a field.
        Returns: (exists, certainty, definitions)
        Certainty distinguishes DIRECTLY_DECLARED, STATICALLY_INHERITED, UNKNOWN.
        """
        if model_name not in self.data.models:
            return False, InheritanceCertainty.UNKNOWN, []

        direct = self.data.fields.get(model_name, {}).get(field_name, [])
        if direct:
            return True, InheritanceCertainty.DIRECTLY_DECLARED, list(direct)

        ancestors, is_complete = self._collect_ancestor_models(model_name)
        inherited_defs = self.field_definitions(model_name, field_name)
        if inherited_defs:
            return True, InheritanceCertainty.STATICALLY_INHERITED, inherited_defs

        if not is_complete:
            return False, InheritanceCertainty.UNKNOWN, []

        return False, InheritanceCertainty.DIRECTLY_DECLARED, []

    def resolve_field_path(self, model_name: str, path: str) -> FieldPathResolution:
        """Resolve each dotted path segment using target field comodel metadata.

        This intentionally returns ``unknown`` whenever a segment or comodel cannot
        be proven from the indexed source; callers must not turn that state into an
        absence claim.
        """
        parts = tuple(segment for segment in path.split(".") if segment)
        if not model_name or not parts:
            return FieldPathResolution("unknown", model_name, path, reason="Model or path is empty.")

        current_model = model_name
        resolved_models: list[str] = []
        for index, field_name in enumerate(parts):
            exists, certainty, definitions = self.model_has_field(current_model, field_name)
            if not exists:
                status = "unknown" if certainty is InheritanceCertainty.UNKNOWN else "missing"
                return FieldPathResolution(
                    status,
                    model_name,
                    path,
                    tuple(resolved_models),
                    failed_model=current_model,
                    failed_field=field_name,
                    reason=(
                        "Inheritance or target coverage is incomplete."
                        if status == "unknown"
                        else "Field is absent from the target model."
                    ),
                )
            resolved_models.append(current_model)
            if index == len(parts) - 1:
                return FieldPathResolution("resolved", model_name, path, tuple(resolved_models))

            comodels = {item.comodel for item in definitions if item.comodel}
            if len(comodels) != 1:
                return FieldPathResolution(
                    "unknown",
                    model_name,
                    path,
                    tuple(resolved_models),
                    failed_model=current_model,
                    failed_field=field_name,
                    reason="Relational comodel is missing or ambiguous.",
                )
            current_model = next(iter(comodels))

        return FieldPathResolution("unknown", model_name, path, tuple(resolved_models), reason="Path could not be resolved.")

    def method_definitions(self, model_name: str, method_name: str) -> list[TargetMethodInfo]:
        """Return all declarations of a method across direct and inherited models."""
        direct = self.data.methods.get(model_name, {}).get(method_name, [])
        if direct:
            return list(direct)

        ancestors, _ = self._collect_ancestor_models(model_name)
        inherited_defs: list[TargetMethodInfo] = []
        for anc in ancestors:
            anc_defs = self.data.methods.get(anc, {}).get(method_name, [])
            for m in anc_defs:
                inherited_defs.append(
                    TargetMethodInfo(
                        name=m.name,
                        model_name=model_name,
                        class_name=m.class_name,
                        location=m.location,
                        parameters=m.parameters,
                        decorators=m.decorators,
                        is_async=m.is_async,
                        certainty=InheritanceCertainty.STATICALLY_INHERITED,
                    )
                )
        return inherited_defs

    def method_signatures(self, model_name: str, method_name: str) -> list[list[str]]:
        """Return parameter lists for all discovered declarations of this method."""
        defs = self.method_definitions(model_name, method_name)
        return [d.parameters for d in defs]

    def model_has_method(
        self, model_name: str, method_name: str
    ) -> tuple[bool, InheritanceCertainty, list[TargetMethodInfo]]:
        """Check if a model has a method. Returns (exists, certainty, definitions)."""
        if model_name not in self.data.models:
            return False, InheritanceCertainty.UNKNOWN, []

        direct = self.data.methods.get(model_name, {}).get(method_name, [])
        if direct:
            return True, InheritanceCertainty.DIRECTLY_DECLARED, list(direct)

        ancestors, is_complete = self._collect_ancestor_models(model_name)
        inherited_defs = self.method_definitions(model_name, method_name)
        if inherited_defs:
            return True, InheritanceCertainty.STATICALLY_INHERITED, inherited_defs

        if not is_complete:
            return False, InheritanceCertainty.UNKNOWN, []

        return False, InheritanceCertainty.DIRECTLY_DECLARED, []

    def has_xmlid(self, xmlid: str) -> bool:
        return xmlid in self.data.xmlids

    def get_xmlid(self, xmlid: str) -> TargetXmlIdInfo | None:
        return self.data.xmlids.get(xmlid)

    def get_view(self, xmlid: str) -> TargetViewInfo | None:
        return self.data.views.get(xmlid)

    def get_view_parent(self, xmlid: str) -> TargetViewInfo | None:
        """Return the direct target parent view for an inherited view."""
        view = self.get_view(xmlid)
        if not view or not view.inherit_id:
            return None
        return self.get_view(view.inherit_id)

    def get_view_arch(self, xmlid: str) -> str | None:
        view = self.get_view(xmlid)
        if view:
            return view.arch
        return None

    def get_assets_for_bundle(self, bundle_name: str) -> list[TargetAssetInfo]:
        return [a for a in self.data.assets if a.bundle == bundle_name]

    def check_module_coverage(self) -> IndexCoverage:
        """
        Check if the target index is complete enough for global module absence claims.
        Only returns COMPLETE_FOR_QUERY if is_complete_target is True and no read errors occurred.
        """
        if not self.metadata.is_complete_target:
            return IndexCoverage.INCOMPLETE

        for diag in self.data.diagnostics:
            if diag.get("code") == "TARGET_MODULE_READ_ERROR":
                return IndexCoverage.INCOMPLETE

        return IndexCoverage.COMPLETE_FOR_QUERY

    def check_model_coverage(self) -> IndexCoverage:
        """
        Check if the target index is complete enough for global model absence claims.
        Only returns COMPLETE_FOR_QUERY if:
        1. The index is marked as having complete target coverage (is_complete_target).
        2. Models were actually indexed (or community_root is populated).
        3. No Python syntax or module read errors occurred during indexing.
        """
        if not self.metadata.is_complete_target:
            return IndexCoverage.INCOMPLETE

        if not self.metadata.community_root and not self.data.models:
            return IndexCoverage.INCOMPLETE

        for diag in self.data.diagnostics:
            if diag.get("code") in ("TARGET_PYTHON_SYNTAX_ERROR", "TARGET_MODULE_READ_ERROR"):
                return IndexCoverage.INCOMPLETE

        return IndexCoverage.COMPLETE_FOR_QUERY

    def check_module_xml_coverage(self, module_name: str) -> IndexCoverage:
        """
        Check if the target index is complete for XML claims in module_name.
        Returns COMPLETE_FOR_QUERY only if:
        1. The module exists in the target index.
        2. XML data was indexed (or community_root is populated).
        3. No XML syntax or read errors occurred when indexing this module.
        """
        if not self.has_module(module_name):
            return IndexCoverage.UNKNOWN

        if not self.metadata.community_root and not self.data.xmlids:
            return IndexCoverage.INCOMPLETE

        for diag in self.data.diagnostics:
            if diag.get("module") == module_name and diag.get("code") in (
                "TARGET_XML_SYNTAX_ERROR",
                "TARGET_MODULE_READ_ERROR",
            ):
                return IndexCoverage.INCOMPLETE

        return IndexCoverage.COMPLETE_FOR_QUERY


def build_target_index(
    community_root: Path | str,
    enterprise_root: Path | str | None = None,
    cache_path: Path | str | None = None,
    source_priority: list[SourceOrigin] | None = None,
    force_rebuild: bool = False,
    is_complete_target: bool = False,
    target_version: int = 19,
    edition: str = "auto",
) -> TargetSourceIndex:
    """
    Build or load from cache the TargetSourceIndex for local Odoo source trees.
    Scans every module provider across Community and Enterprise roots.
    """
    norm_edition = (edition or "auto").strip().lower()
    c_path = Path(community_root).resolve()
    e_path = None if norm_edition == "community" else (Path(enterprise_root).resolve() if enterprise_root else None)

    # Provenance hardening:
    # - In explicit Community-only mode (`edition == 'community'`), target completeness requires a valid Community root.
    # - In auto/enterprise mode, target completeness requires BOTH Community and Enterprise roots on disk.
    if norm_edition == "community":
        if not c_path.exists():
            is_complete_target = False
    else:
        if is_complete_target and (enterprise_root is None or e_path is None or not e_path.exists() or not c_path.exists()):
            is_complete_target = False

    c_fp, c_strat = compute_tree_fingerprint(c_path)
    e_fp, e_strat = (compute_tree_fingerprint(e_path) if e_path else ("", "none"))

    # Try cache
    if cache_path and not force_rebuild:
        cached = load_index_cache(cache_path)
        if (
            cached
            and cached.metadata.target_version == int(target_version)
            and is_cache_valid(cached, c_fp, e_fp if e_path else None)
            and (norm_edition != "community" or not cached.metadata.enterprise_fingerprint)
        ):
            if norm_edition == "community":
                cached.metadata.edition = "community"
                cached.metadata.is_complete_target = bool(is_complete_target and cached.metadata.core_models_indexed)
            elif cached.metadata.is_complete_target and (e_path is None or not e_path.exists()):
                cached.metadata.is_complete_target = False
            return TargetSourceIndex(cached)

    # Rebuild index
    (
        canonical_modules,
        all_module_providers,
        assets,
        module_deps,
        diagnostics,
    ) = index_target_modules(c_path, e_path, source_priority=source_priority)

    models: dict[str, list[TargetModelInfo]] = {}
    fields: dict[str, dict[str, list[TargetFieldInfo]]] = {}
    methods: dict[str, dict[str, list[TargetMethodInfo]]] = {}
    xmlids: dict[str, TargetXmlIdInfo] = {}
    views: dict[str, TargetViewInfo] = {}

    # Scan files for EVERY module provider across roots
    for mod_name, providers in all_module_providers.items():
        for mod_info in providers:
            origin = mod_info.origin
            root_dir = c_path if origin == SourceOrigin.COMMUNITY else e_path
            if not root_dir or not root_dir.exists():
                continue

            manifest_file = root_dir / mod_info.manifest_path
            module_dir = manifest_file.parent

            # Scan Python files in module
            try:
                for py_file in module_dir.rglob("*.py"):
                    rel_parts = py_file.relative_to(module_dir).parts
                    if any(p in ("tests", "test", "__pycache__") for p in rel_parts):
                        continue
                    if py_file.name.startswith("test_") or py_file.name == "tests.py":
                        continue

                    rel_to_root = str(py_file.relative_to(root_dir)).replace("\\", "/")
                    index_python_file(
                        file_path=py_file,
                        rel_path=rel_to_root,
                        module_name=mod_name,
                        origin=origin,
                        models=models,
                        fields=fields,
                        methods=methods,
                        diagnostics=diagnostics,
                    )
            except OSError as e:
                diagnostics.append({
                    "code": "TARGET_MODULE_READ_ERROR",
                    "module": mod_name,
                    "message": f"Failed reading python files: {e}",
                })

            # Scan XML files in module
            try:
                for xml_file in module_dir.rglob("*.xml"):
                    rel_parts = xml_file.relative_to(module_dir).parts
                    if any(p in ("tests", "test", "demo", "__pycache__", ".git") for p in rel_parts):
                        continue

                    rel_to_root = str(xml_file.relative_to(root_dir)).replace("\\", "/")
                    index_xml_file(
                        file_path=xml_file,
                        rel_path=rel_to_root,
                        module_name=mod_name,
                        origin=origin,
                        xmlids=xmlids,
                        views=views,
                        diagnostics=diagnostics,
                    )
            except OSError as e:
                diagnostics.append({
                    "code": "TARGET_MODULE_READ_ERROR",
                    "module": mod_name,
                    "message": f"Failed reading xml files: {e}",
                })

    core_models_indexed = (c_path / "base").is_dir() or (c_path / "odoo" / "addons" / "base").is_dir() or (c_path.parent / "odoo" / "addons" / "base").is_dir()
    if norm_edition == "community" and is_complete_target and not core_models_indexed:
        is_complete_target = False
    if not core_models_indexed:
        diagnostics.append({
            "code": "TARGET_CORE_ADDONS_NOT_INDEXED",
            "level": "warning",
            "message": "Community target root does not contain the core base addon; data-record field absence claims are disabled.",
            "community_root": str(c_path),
        })

    meta = TargetIndexMetadata(
        schema_version=1,
        target_version=int(target_version),
        community_root=str(c_path),
        community_fingerprint=c_fp,
        enterprise_root=str(e_path) if e_path else None,
        enterprise_fingerprint=e_fp if e_path else None,
        built_at=datetime.now(timezone.utc).isoformat(),
        fingerprint_strategy=c_strat,
        is_complete_target=is_complete_target,
        core_models_indexed=core_models_indexed,
        edition=norm_edition,
    )

    data = TargetIndexData(
        metadata=meta,
        modules=canonical_modules,
        all_module_providers=all_module_providers,
        models=models,
        fields=fields,
        methods=methods,
        xmlids=xmlids,
        views=views,
        assets=assets,
        module_dependencies=module_deps,
        diagnostics=diagnostics,
    )

    if cache_path:
        save_index_cache(data, cache_path)

    return TargetSourceIndex(data)
