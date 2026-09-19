"""Domain enumerations for odoo-migrator."""

from enum import StrEnum


class Impact(StrEnum):
    """Impact severity of a migration finding."""
    BLOCKER = "blocker"
    RUNTIME = "runtime"
    BEHAVIOR = "behavior"
    SECURITY = "security"
    DEPRECATION = "deprecation"
    COMPATIBILITY = "compatibility"
    COSMETIC = "cosmetic"

    @property
    def rank(self) -> int:
        """Lower number indicates higher urgency/severity."""
        order = {
            Impact.BLOCKER: 1,
            Impact.RUNTIME: 2,
            Impact.BEHAVIOR: 3,
            Impact.SECURITY: 4,
            Impact.COMPATIBILITY: 5,
            Impact.DEPRECATION: 6,
            Impact.COSMETIC: 7,
        }
        return order.get(self, 99)


class Confidence(StrEnum):
    """Confidence level of a finding's detection accuracy."""
    CONFIRMED = "confirmed"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

    @property
    def rank(self) -> int:
        """Lower number indicates higher confidence."""
        order = {
            Confidence.CONFIRMED: 1,
            Confidence.HIGH: 2,
            Confidence.MEDIUM: 3,
            Confidence.LOW: 4,
        }
        return order.get(self, 99)


class Scope(StrEnum):
    """Categorization of the file/addon scope where a finding occurred."""
    RUNTIME = "runtime"
    UPGRADE = "upgrade"
    FRESH_INSTALL = "fresh_install"
    TEST = "test"
    DEMO = "demo"
    VENDOR = "vendor"
    DESCRIPTION = "description"
    GENERATED = "generated"
    UNKNOWN = "unknown"


class FixRisk(StrEnum):
    """Risk tier associated with fixing this finding automatically."""
    MECHANICAL = "mechanical"
    CONTEXTUAL = "contextual"
    SEMANTIC = "semantic"
    FORBIDDEN = "forbidden"


class FixPolicy(StrEnum):
    """Automation policy for applying a fix."""
    AUTOMATIC = "automatic"
    SAFE_AUTO = "safe_auto"
    PROPOSE = "propose"
    MANUAL = "manual"
    NONE = "none"


class FindingStatus(StrEnum):
    """Lifecycle status of a finding."""
    DETECTED = "detected"
    PROPOSED = "proposed"
    APPLIED = "applied"
    VALIDATED = "validated"
    REJECTED = "rejected"
    WAIVED = "waived"


class EvidenceType(StrEnum):
    """Type of evidence backing a finding."""
    TARGET_SOURCE = "target_source"
    AST = "ast"
    XML = "xml"
    MANIFEST = "manifest"
    HEURISTIC = "heuristic"
    TRACEBACK = "traceback"
    ASSET = "asset"
    MANUAL = "manual"
