"""Phase 5 Safe Fixers package."""

from .models import (
    FixAccounting,
    FixResult,
    FixStatus,
    PatchPlan,
    SourceEdit,
    compute_source_digest,
)
from .registry import FixerRegistry, SAFE_FIX_ALLOWLIST
from .engine import FixEngine, get_default_fixer_registry

__all__ = [
    "FixAccounting",
    "FixEngine",
    "FixResult",
    "FixStatus",
    "FixerRegistry",
    "PatchPlan",
    "SAFE_FIX_ALLOWLIST",
    "SourceEdit",
    "compute_source_digest",
    "get_default_fixer_registry",
]
