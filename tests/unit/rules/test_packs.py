"""Tests for migration pack definitions and deterministic composition."""

import pytest

from odoo_migrator.rules.packs import KNOWN_PACKS, compose_packs, validate_pack_name


def test_known_packs_set():
    expected = {
        "common",
        "14_to_15",
        "15_to_16",
        "16_to_17",
        "17_to_18",
        "18_to_19",
        "target_17",
        "target_18",
        "target_19",
    }
    assert KNOWN_PACKS == expected


def test_compose_packs_14_and_15_transitions():
    assert compose_packs(14, 17) == ("common", "14_to_15", "15_to_16", "16_to_17", "target_17")
    assert compose_packs(14, 19) == ("common", "14_to_15", "15_to_16", "16_to_17", "17_to_18", "18_to_19", "target_19")
    assert compose_packs(15, 17) == ("common", "15_to_16", "16_to_17", "target_17")
    assert compose_packs(15, 18) == ("common", "15_to_16", "16_to_17", "17_to_18", "target_18")
    assert compose_packs(15, 19) == ("common", "15_to_16", "16_to_17", "17_to_18", "18_to_19", "target_19")


def test_compose_packs_16_to_17():
    assert compose_packs(16, 17) == ("common", "16_to_17", "target_17")


def test_compose_packs_16_to_18():
    assert compose_packs(16, 18) == ("common", "16_to_17", "17_to_18", "target_18")


def test_compose_packs_16_to_19():
    packs = compose_packs(16, 19)
    assert packs == ("common", "16_to_17", "17_to_18", "18_to_19", "target_19")


def test_compose_packs_17_to_19():
    packs = compose_packs(17, 19)
    assert packs == ("common", "17_to_18", "18_to_19", "target_19")


def test_compose_packs_18_to_19():
    packs = compose_packs(18, 19)
    assert packs == ("common", "18_to_19", "target_19")


def test_compose_packs_19_to_19():
    packs = compose_packs(19, 19)
    assert packs == ("common", "target_19")


def test_compose_packs_unsupported_transitions():
    with pytest.raises(ValueError, match="Unsupported transition"):
        compose_packs(13, 19)

    with pytest.raises(ValueError, match="Unsupported transition"):
        compose_packs(14, 16)

    with pytest.raises(ValueError, match="Unsupported transition"):
        compose_packs(20, 19)

    with pytest.raises(ValueError, match="Unsupported transition"):
        compose_packs(16, 20)


def test_validate_pack_name():
    for pack in KNOWN_PACKS:
        validate_pack_name(pack)

    with pytest.raises(ValueError, match="Unknown pack ID"):
        validate_pack_name("unknown_pack_xyz")
