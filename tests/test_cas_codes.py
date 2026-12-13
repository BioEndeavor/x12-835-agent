"""Step 2 tests: the code tables are well-formed and lookups are safe."""

import pytest

from app import cas_codes as cc


def test_only_four_group_codes_are_valid_in_5010() -> None:
    """x12.org's group-code page lists exactly these four."""
    assert set(cc.ACTIVE_GROUP_CODES) == {"CO", "PR", "OA", "PI"}
    assert all(not g.discontinued for g in cc.ACTIVE_GROUP_CODES.values())


def test_cr_is_discontinued_not_valid_and_not_unknown() -> None:
    """CR must be rejected as invalid yet still be explainable.

    x12.org notes CR is "not to be used with 005010 and up" and our
    files are 005010. So it is out of the valid set, but we keep its
    description: a file using CR should be reported as discontinued,
    never as an unrecognised code.
    """
    assert cc.TARGET_VERSION == "005010"
    assert cc.is_valid_group_code("CR") is False  # rejected
    cr = cc.group_code("CR")
    assert cr is not None  # but still explainable
    assert cr.discontinued is True
    assert cr.description == "Corrections and Reversal"
    assert "005010" in cr.note
    assert "CR" not in cc.ACTIVE_GROUP_CODES


def test_valid_group_codes_pass_the_validity_check() -> None:
    """The four active codes are accepted; nonsense is not."""
    assert all(cc.is_valid_group_code(c) for c in ("CO", "PR", "OA", "PI"))
    assert cc.is_valid_group_code("ZZ") is False


def test_actionable_is_a_subset_of_the_carc_table() -> None:
    """An actionable code we cannot describe would be useless downstream."""
    missing = cc.ACTIONABLE - set(cc.REASON_CODES)
    assert missing == set(), f"actionable but undescribed: {sorted(missing)}"


def test_actionable_matches_spec_b_exactly() -> None:
    """Pinned to the spec so a later edit cannot widen it unnoticed."""
    assert cc.ACTIONABLE == {
        "16",
        "18",
        "22",
        "27",
        "29",
        "50",
        "96",
        "97",
        "109",
        "197",
        "204",
    }


def test_about_twenty_reason_codes() -> None:
    """Spec B asks for ~20 common CARCs."""
    assert 18 <= len(cc.REASON_CODES) <= 30


@pytest.mark.parametrize("code", sorted(cc.REASON_CODES))
def test_every_reason_code_is_well_formed(code: str) -> None:
    """No blank descriptions, no key/field mismatch, dates present."""
    rc = cc.REASON_CODES[code]
    assert rc.code == code
    assert code.isdigit(), "CARC keys are numeric strings"
    assert rc.description.strip(), f"{code} has an empty description"
    assert len(rc.start) == 10, f"{code} start date looks wrong: {rc.start!r}"


def test_known_descriptions_are_verbatim() -> None:
    """Spot-check against x12.org wording, including the awkward ones."""
    assert cc.REASON_CODES["2"].description == "Coinsurance Amount"
    assert cc.REASON_CODES["29"].description == "The time limit for filing has expired."
    # 97 genuinely has no full stop on the source page.
    assert cc.REASON_CODES["97"].description.endswith("another service/procedure")


def test_lookups_normalise_input() -> None:
    """Real files pad and pass lowercase; callers should not have to care."""
    assert cc.group_code(" co ") is cc.GROUP_CODES["CO"]
    assert cc.group_code("pr") is cc.GROUP_CODES["PR"]
    assert cc.reason_code(" 0097 ") is cc.REASON_CODES["97"]


def test_unknown_codes_return_none_not_an_error() -> None:
    """Hundreds of CARCs exist; the parser must survive ones we lack."""
    assert cc.reason_code("99999") is None
    assert cc.group_code("ZZ") is None


def test_is_actionable() -> None:
    """Actionable vs not, including a code absent from our table."""
    assert cc.is_actionable("197") is True
    assert cc.is_actionable("0197") is True
    assert cc.is_actionable("2") is False  # patient coinsurance, just bill it
    assert cc.is_actionable("99999") is False  # unknown is not actionable


def test_tables_are_immutable() -> None:
    """Code tables are reference data; nothing may rewrite them at runtime."""
    from dataclasses import FrozenInstanceError

    with pytest.raises(FrozenInstanceError):
        cc.REASON_CODES["2"].description = "something else"
