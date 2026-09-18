"""Odoo target source index components."""

from odoo_migrator.target_index.builder import (
    TargetSourceIndex,
    build_target_index,
)
from odoo_migrator.target_index.cache import (
    compute_tree_fingerprint,
    is_cache_valid,
    load_index_cache,
    save_index_cache,
)
from odoo_migrator.target_index.manifest_indexer import (
    find_target_modules,
    index_target_modules,
)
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
from odoo_migrator.target_index.python_indexer import index_python_file
from odoo_migrator.target_index.xml_indexer import index_xml_file

__all__ = [
    "InheritanceCertainty",
    "SourceOrigin",
    "TargetAssetInfo",
    "TargetFieldInfo",
    "TargetIndexData",
    "TargetIndexMetadata",
    "TargetLocation",
    "TargetMethodInfo",
    "TargetModelInfo",
    "TargetModuleInfo",
    "TargetSourceIndex",
    "TargetViewInfo",
    "TargetXmlIdInfo",
    "build_target_index",
    "compute_tree_fingerprint",
    "find_target_modules",
    "index_python_file",
    "index_target_modules",
    "index_xml_file",
    "is_cache_valid",
    "load_index_cache",
    "save_index_cache",
]
