"""Deterministic migration pack definitions and composition."""

KNOWN_PACKS: frozenset[str] = frozenset({
    "common",
    "14_to_15",
    "15_to_16",
    "16_to_17",
    "17_to_18",
    "18_to_19",
    "target_17",
    "target_18",
    "target_19",
})

SUPPORTED_SOURCE_VERSIONS: tuple[int, ...] = (14, 15, 16, 17, 18)
SUPPORTED_TARGET_VERSIONS: tuple[int, ...] = (17, 18, 19)

SUPPORTED_MIGRATION_PAIRS: frozenset[tuple[int, int]] = frozenset(
    (src, dst)
    for src in SUPPORTED_SOURCE_VERSIONS
    for dst in SUPPORTED_TARGET_VERSIONS
    if src < dst
)

MIGRATION_PAIR_COVERAGE: dict[tuple[int, int], str] = {
    (14, 17): "verified_full",
    (14, 18): "verified_full",
    (14, 19): "verified_full",
    (15, 17): "verified_full",
    (15, 18): "verified_full",
    (15, 19): "verified_full",
    (16, 17): "verified_full",
    (16, 18): "verified_full",
    (16, 19): "verified_full",
    (17, 18): "verified_full",
    (17, 19): "verified_full",
    (18, 19): "verified_full",
}


def get_migration_pair_coverage(source_version: int, target_version: int) -> str:
    """Return 'verified_full', 'partial', or 'unsupported' for a migration pair."""
    return MIGRATION_PAIR_COVERAGE.get((source_version, target_version), "unsupported")


def validate_pack_name(pack_name: str) -> None:
    """Validate that a pack name is known."""
    if pack_name not in KNOWN_PACKS:
        raise ValueError(f"Unknown pack ID: {pack_name}. Known packs: {sorted(KNOWN_PACKS)}")


def compose_packs(source_version: int, target_version: int) -> tuple[str, ...]:
    """
    Compose deterministic transition packs for a source to target version migration.

    Supports any transition (source_version -> target_version) in SUPPORTED_MIGRATION_PAIRS
    as well as same-version target hygiene checks (19 -> 19).
    """
    if (source_version, target_version) not in SUPPORTED_MIGRATION_PAIRS and not (
        source_version == 19 and target_version == 19
    ):
        raise ValueError(f"Unsupported transition: from {source_version} to {target_version}")

    transitions = tuple(f"{version}_to_{version + 1}" for version in range(source_version, target_version))
    return ("common", *transitions, f"target_{target_version}")
