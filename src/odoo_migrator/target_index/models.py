"""Typed domain and data models for Odoo target source index."""

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any


class SourceOrigin(StrEnum):
    """Origin root for target source."""
    COMMUNITY = "community"
    ENTERPRISE = "enterprise"


class InheritanceCertainty(StrEnum):
    """Confidence level of model/field/method inheritance resolution."""
    DIRECTLY_DECLARED = "directly_declared"
    STATICALLY_INHERITED = "statically_inherited"
    UNKNOWN = "unknown"


class IndexCoverage(StrEnum):
    """Coverage completeness of the target source index for absence claims."""
    COMPLETE_FOR_QUERY = "complete_for_query"
    INCOMPLETE = "incomplete"
    UNKNOWN = "unknown"


@dataclass
class TargetLocation:
    """Source file location for an indexed item."""
    origin: SourceOrigin
    module: str
    file_path: str  # Relative to origin root
    line: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "origin": str(self.origin.value),
            "module": self.module,
            "file_path": self.file_path,
            "line": self.line,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TargetLocation":
        return cls(
            origin=SourceOrigin(data["origin"]),
            module=data["module"],
            file_path=data["file_path"],
            line=data.get("line", 0),
        )


@dataclass
class TargetModuleInfo:
    name: str
    origin: SourceOrigin
    manifest_path: str
    depends: list[str] = field(default_factory=list)
    installable: bool = True
    auto_install: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "origin": str(self.origin.value),
            "manifest_path": self.manifest_path,
            "depends": self.depends,
            "installable": self.installable,
            "auto_install": self.auto_install,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TargetModuleInfo":
        return cls(
            name=data["name"],
            origin=SourceOrigin(data["origin"]),
            manifest_path=data["manifest_path"],
            depends=list(data.get("depends", [])),
            installable=data.get("installable", True),
            auto_install=data.get("auto_install", False),
        )


@dataclass
class TargetModelInfo:
    name: str
    class_name: str
    inherits_raw: list[str] = field(default_factory=list)
    delegates: dict[str, str] = field(default_factory=dict)
    location: TargetLocation = field(default_factory=lambda: TargetLocation(SourceOrigin.COMMUNITY, "", ""))
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "class_name": self.class_name,
            "inherits_raw": self.inherits_raw,
            "delegates": self.delegates,
            "location": self.location.to_dict(),
            "description": self.description,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TargetModelInfo":
        return cls(
            name=data["name"],
            class_name=data["class_name"],
            inherits_raw=list(data.get("inherits_raw", [])),
            delegates=dict(data.get("delegates", {})),
            location=TargetLocation.from_dict(data["location"]),
            description=data.get("description", ""),
        )


@dataclass
class TargetFieldInfo:
    name: str
    field_type: str
    model_name: str
    class_name: str
    location: TargetLocation
    comodel: str | None = None
    related: str | None = None
    string: str | None = None
    required: bool | None = None
    readonly: bool | None = None
    kwargs: dict[str, Any] = field(default_factory=dict)
    certainty: InheritanceCertainty = InheritanceCertainty.DIRECTLY_DECLARED

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "field_type": self.field_type,
            "model_name": self.model_name,
            "class_name": self.class_name,
            "location": self.location.to_dict(),
            "comodel": self.comodel,
            "related": self.related,
            "string": self.string,
            "required": self.required,
            "readonly": self.readonly,
            "kwargs": self.kwargs,
            "certainty": str(self.certainty.value),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TargetFieldInfo":
        return cls(
            name=data["name"],
            field_type=data["field_type"],
            model_name=data["model_name"],
            class_name=data["class_name"],
            location=TargetLocation.from_dict(data["location"]),
            comodel=data.get("comodel"),
            related=data.get("related"),
            string=data.get("string"),
            required=data.get("required"),
            readonly=data.get("readonly"),
            kwargs=dict(data.get("kwargs", {})),
            certainty=InheritanceCertainty(data.get("certainty", InheritanceCertainty.DIRECTLY_DECLARED.value)),
        )


@dataclass(frozen=True)
class FieldPathResolution:
    """Result of resolving a dotted field path through target comodels."""

    status: str
    start_model: str
    path: str
    resolved_models: tuple[str, ...] = ()
    failed_model: str | None = None
    failed_field: str | None = None
    reason: str = ""

    @property
    def is_resolved(self) -> bool:
        return self.status == "resolved"


@dataclass
class TargetMethodInfo:
    name: str
    model_name: str
    class_name: str
    location: TargetLocation
    parameters: list[str] = field(default_factory=list)
    decorators: list[str] = field(default_factory=list)
    is_async: bool = False
    certainty: InheritanceCertainty = InheritanceCertainty.DIRECTLY_DECLARED

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "model_name": self.model_name,
            "class_name": self.class_name,
            "location": self.location.to_dict(),
            "parameters": self.parameters,
            "decorators": self.decorators,
            "is_async": self.is_async,
            "certainty": str(self.certainty.value),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TargetMethodInfo":
        return cls(
            name=data["name"],
            model_name=data["model_name"],
            class_name=data["class_name"],
            location=TargetLocation.from_dict(data["location"]),
            parameters=list(data.get("parameters", [])),
            decorators=list(data.get("decorators", [])),
            is_async=data.get("is_async", False),
            certainty=InheritanceCertainty(data.get("certainty", InheritanceCertainty.DIRECTLY_DECLARED.value)),
        )


@dataclass
class TargetXmlIdInfo:
    xmlid: str
    module: str
    name: str
    model: str
    location: TargetLocation
    is_view: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "xmlid": self.xmlid,
            "module": self.module,
            "name": self.name,
            "model": self.model,
            "location": self.location.to_dict(),
            "is_view": self.is_view,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TargetXmlIdInfo":
        return cls(
            xmlid=data["xmlid"],
            module=data["module"],
            name=data["name"],
            model=data["model"],
            location=TargetLocation.from_dict(data["location"]),
            is_view=data.get("is_view", False),
        )


@dataclass
class TargetViewInfo:
    xmlid: str
    name: str
    model: str
    location: TargetLocation
    inherit_id: str | None = None
    priority: int = 16
    arch: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "xmlid": self.xmlid,
            "name": self.name,
            "model": self.model,
            "inherit_id": self.inherit_id,
            "priority": self.priority,
            "arch": self.arch,
            "location": self.location.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TargetViewInfo":
        return cls(
            xmlid=data["xmlid"],
            name=data["name"],
            model=data["model"],
            inherit_id=data.get("inherit_id"),
            priority=data.get("priority", 16),
            arch=data.get("arch", ""),
            location=TargetLocation.from_dict(data["location"]),
        )


@dataclass
class TargetAssetInfo:
    bundle: str
    module: str
    path_or_pattern: str
    location: TargetLocation

    def to_dict(self) -> dict[str, Any]:
        return {
            "bundle": self.bundle,
            "module": self.module,
            "path_or_pattern": self.path_or_pattern,
            "location": self.location.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TargetAssetInfo":
        return cls(
            bundle=data["bundle"],
            module=data["module"],
            path_or_pattern=data["path_or_pattern"],
            location=TargetLocation.from_dict(data["location"]),
        )


@dataclass
class TargetIndexMetadata:
    schema_version: int = 1
    target_version: int = 19
    community_root: str = ""
    community_fingerprint: str = ""
    enterprise_root: str | None = None
    enterprise_fingerprint: str | None = None
    built_at: str = ""
    fingerprint_strategy: str = "git_head"
    is_complete_target: bool = False
    core_models_indexed: bool = False
    edition: str = "auto"

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "target_version": self.target_version,
            "community_root": self.community_root,
            "community_fingerprint": self.community_fingerprint,
            "enterprise_root": self.enterprise_root,
            "enterprise_fingerprint": self.enterprise_fingerprint,
            "built_at": self.built_at,
            "fingerprint_strategy": self.fingerprint_strategy,
            "is_complete_target": self.is_complete_target,
            "core_models_indexed": self.core_models_indexed,
            "edition": self.edition,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TargetIndexMetadata":
        return cls(
            schema_version=data.get("schema_version", 1),
            target_version=data.get("target_version", 19),
            community_root=data.get("community_root", ""),
            community_fingerprint=data.get("community_fingerprint", ""),
            enterprise_root=data.get("enterprise_root"),
            enterprise_fingerprint=data.get("enterprise_fingerprint"),
            built_at=data.get("built_at", ""),
            fingerprint_strategy=data.get("fingerprint_strategy", "git_head"),
            is_complete_target=data.get("is_complete_target", False),
            core_models_indexed=data.get("core_models_indexed", False),
            edition=data.get("edition", "auto"),
        )


@dataclass
class TargetIndexData:
    metadata: TargetIndexMetadata = field(default_factory=TargetIndexMetadata)
    modules: dict[str, TargetModuleInfo] = field(default_factory=dict)
    all_module_providers: dict[str, list[TargetModuleInfo]] = field(default_factory=dict)
    models: dict[str, list[TargetModelInfo]] = field(default_factory=dict)
    fields: dict[str, dict[str, list[TargetFieldInfo]]] = field(default_factory=dict)
    methods: dict[str, dict[str, list[TargetMethodInfo]]] = field(default_factory=dict)
    xmlids: dict[str, TargetXmlIdInfo] = field(default_factory=dict)
    views: dict[str, TargetViewInfo] = field(default_factory=dict)
    assets: list[TargetAssetInfo] = field(default_factory=list)
    module_dependencies: dict[str, list[str]] = field(default_factory=dict)
    diagnostics: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "metadata": self.metadata.to_dict(),
            "modules": {k: v.to_dict() for k, v in sorted(self.modules.items())},
            "all_module_providers": {
                k: [m.to_dict() for m in v]
                for k, v in sorted(self.all_module_providers.items())
            },
            "models": {
                k: [m.to_dict() for m in v] for k, v in sorted(self.models.items())
            },
            "fields": {
                m: {
                    f: [item.to_dict() for item in flist]
                    for f, flist in sorted(fdict.items())
                }
                for m, fdict in sorted(self.fields.items())
            },
            "methods": {
                m: {
                    meth: [item.to_dict() for item in mlist]
                    for meth, mlist in sorted(mdict.items())
                }
                for m, mdict in sorted(self.methods.items())
            },
            "xmlids": {k: v.to_dict() for k, v in sorted(self.xmlids.items())},
            "views": {k: v.to_dict() for k, v in sorted(self.views.items())},
            "assets": [a.to_dict() for a in self.assets],
            "module_dependencies": {
                k: sorted(v) for k, v in sorted(self.module_dependencies.items())
            },
            "diagnostics": self.diagnostics,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TargetIndexData":
        canonical_modules = {
            k: TargetModuleInfo.from_dict(v)
            for k, v in data.get("modules", {}).items()
        }

        all_mod_providers: dict[str, list[TargetModuleInfo]] = {}
        if "all_module_providers" in data:
            for k, v in data["all_module_providers"].items():
                all_mod_providers[k] = [TargetModuleInfo.from_dict(item) for item in v]
        else:
            all_mod_providers = {k: [v] for k, v in canonical_modules.items()}

        idx = cls(
            metadata=TargetIndexMetadata.from_dict(data.get("metadata", {})),
            modules=canonical_modules,
            all_module_providers=all_mod_providers,
            models={
                k: [TargetModelInfo.from_dict(m) for m in v]
                for k, v in data.get("models", {}).items()
            },
            fields={
                m: {
                    f: [TargetFieldInfo.from_dict(item) for item in flist]
                    for f, flist in fdict.items()
                }
                for m, fdict in data.get("fields", {}).items()
            },
            methods={
                m: {
                    meth: [TargetMethodInfo.from_dict(item) for item in mlist]
                    for meth, mlist in mdict.items()
                }
                for m, mdict in data.get("methods", {}).items()
            },
            xmlids={
                k: TargetXmlIdInfo.from_dict(v)
                for k, v in data.get("xmlids", {}).items()
            },
            views={
                k: TargetViewInfo.from_dict(v)
                for k, v in data.get("views", {}).items()
            },
            assets=[
                TargetAssetInfo.from_dict(a)
                for a in data.get("assets", [])
            ],
            module_dependencies=dict(data.get("module_dependencies", {})),
            diagnostics=list(data.get("diagnostics", [])),
        )
        return idx
