"""Deterministic migration pack definitions and composition."""

KNOWN_PACKS: frozenset[str] = frozenset({
    "common",
    "16_to_17",
    "17_to_18",
    "18_to_19",
    "target_19",
})

SUPPORTED_MIGRATION_PAIRS: frozenset[tuple[int, int]] = frozenset({
    (16, 19),
    (17, 19),
    (18, 19),
})


def validate_pack_name(pack_name: str) -> None:
    """Validate that a pack name is known."""
    if pack_name not in KNOWN_PACKS:
        raise ValueError(f"Unknown pack ID: {pack_name}. Known packs: {sorted(KNOWN_PACKS)}")


def compose_packs(source_version: int, target_version: int) -> tuple[str, ...]:
    """
    Compose deterministic transition packs for a source to target version migration.
    
    Supported transitions currently target Odoo 19:
    - 16 -> 19: common, 16_to_17, 17_to_18, 18_to_19, target_19
    - 17 -> 19: common, 17_to_18, 18_to_19, target_19
    - 18 -> 19: common, 18_to_19, target_19
    - 19 -> 19: common, target_19
    """
    if target_version != 19 or source_version not in {16, 17, 18, 19}:
        raise ValueError(f"Unsupported transition: from {source_version} to {target_version}")

    transitions = tuple(f"{version}_to_{version + 1}" for version in range(source_version, 19))
    return ("common", *transitions, "target_19")
