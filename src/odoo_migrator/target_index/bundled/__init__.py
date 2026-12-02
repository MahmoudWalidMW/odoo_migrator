"""Pre-built bundled Odoo Community target metadata indexes (v17, v18, v19)."""

from pathlib import Path

from odoo_migrator.target_index.builder import TargetSourceIndex
from odoo_migrator.target_index.cache import load_index_cache

_BUNDLED_DIR = Path(__file__).resolve().parent
_BUNDLED_MEM_CACHE: dict[int, TargetSourceIndex] = {}


def bundled_community_index_path(target_version: int) -> Path:
    """Return path to bundled gzipped Community index for `target_version`."""
    return _BUNDLED_DIR / f"community-v{int(target_version)}.json.gz"


def has_bundled_community_index(target_version: int) -> bool:
    """Return True if a bundled Community index exists for `target_version`."""
    return bundled_community_index_path(target_version).is_file()


def load_bundled_community_index(target_version: int) -> TargetSourceIndex | None:
    """Load and memoize the bundled Odoo Community TargetSourceIndex for `target_version`."""
    ver = int(target_version)
    if ver in _BUNDLED_MEM_CACHE:
        return _BUNDLED_MEM_CACHE[ver]
    path = bundled_community_index_path(ver)
    if not path.is_file():
        return None
    data = load_index_cache(path)
    if data is None:
        return None
    data.metadata.edition = "community"
    data.metadata.is_complete_target = True
    data.metadata.core_models_indexed = True
    idx = TargetSourceIndex(data)
    _BUNDLED_MEM_CACHE[ver] = idx
    return idx
