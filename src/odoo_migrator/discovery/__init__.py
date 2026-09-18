"""Addon discovery, manifest parsing, and file scope classification."""

from odoo_migrator.discovery.addons import (
    DiscoveredModule,
    DiscoveryDiagnostic,
    DiscoveryResult,
    discover_addons,
)
from odoo_migrator.discovery.file_scope import (
    FileClassification,
    classify_file,
)
from odoo_migrator.discovery.manifests import (
    ParsedManifest,
    parse_manifest,
)

__all__ = [
    "DiscoveredModule",
    "DiscoveryDiagnostic",
    "DiscoveryResult",
    "FileClassification",
    "ParsedManifest",
    "classify_file",
    "discover_addons",
    "parse_manifest",
]
