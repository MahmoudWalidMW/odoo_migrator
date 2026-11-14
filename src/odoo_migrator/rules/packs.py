"""Deterministic migration pack definitions and composition."""

KNOWN_PACKS: frozenset[str] = frozenset({
    "common",
    "16_to_17",
    "17_to_18",
    "18_to_19",
    "target_17",
    "target_18",
    "target_19",
})

SUPPORTED_MIGRATION_PAIRS: frozenset[tuple[int, int]] = frozenset({
    (16, 17),
    (16, 18),
    (16, 19),
    (17, 18),
    (17, 19),
    (18, 19),
})

MIGRATION_PAIR_COVERAGE: dict[tuple[int, int], str] = {
    (16, 17): "partial",
    (16, 18): "partial",
    (16, 19): "verified_full",
    (17, 18): "partial",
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

    Supported transitions:
    - 16 -> 17: common, 16_to_17, target_17
    - 16 -> 18: common, 16_to_17, 17_to_18, target_18
    - 16 -> 19: common, 16_to_17, 17_to_18, 18_to_19, target_19
    - 17 -> 18: common, 17_to_18, target_18
    - 17 -> 19: common, 17_to_18, 18_to_19, target_19
    - 18 -> 19: common, 18_to_19, target_19
    - 19 -> 19: common, target_19
    """
    if (source_version, target_version) not in SUPPORTED_MIGRATION_PAIRS and (source_version, target_version) != (19, 19):
        raise ValueError(f"Unsupported transition: from {source_version} to {target_version}")

    transitions = tuple(f"{version}_to_{version + 1}" for version in range(source_version, target_version))
    return ("common", *transitions, f"target_{target_version}")
