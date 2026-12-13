"""Step 3 tests: the segment reference is complete and explains honestly."""

import pytest

from app import segments as sg


def test_all_twenty_spec_b_segments_are_covered() -> None:
    """Spec B names 20 segments; none may be missing."""
    assert len(sg.REQUIRED_SEGMENTS) == 20
    assert set(sg.SEGMENTS) == set(sg.REQUIRED_SEGMENTS)


@pytest.mark.parametrize("segment_id", sg.REQUIRED_SEGMENTS)
def test_each_segment_has_a_name_and_elements(segment_id: str) -> None:
    """A segment with no elements would mean we misread the model."""
    info = sg.SEGMENTS[segment_id]
    assert info.segment_id == segment_id
    assert info.name.strip(), f"{segment_id} has no name"
    assert info.elements, f"{segment_id} has no elements"
    assert all(e.strip() for e in info.elements)


def test_element_positions_are_one_based() -> None:
    """BPR01 is the first element, not the segment id."""
    bpr = sg.SEGMENTS["BPR"]
    assert bpr.element_name(1) == "Transaction Handling Code"
    assert bpr.element_name(2) == "Total Actual Provider Payment Amount"
    assert bpr.element_name(0) is None  # no element zero
    assert bpr.element_name(999) is None  # past the end


def test_cas_has_room_for_six_adjustments() -> None:
    """Spec C: up to 6 adjustments per CAS, each reason/amount/quantity.

    1 group code + 6 x 3 = 19 elements. Guards our parser's assumption.
    """
    assert len(sg.SEGMENTS["CAS"].elements) == 19
    assert sg.SEGMENTS["CAS"].element_name(1) == "Adjustment Group Code"


def test_code_values_are_extracted() -> None:
    """Payment method and credit/debit codes must be explainable."""
    bpr = sg.SEGMENTS["BPR"]
    assert bpr.code_values["BPR04"]["CHK"] == "Check"
    assert bpr.code_values["BPR03"]["C"] == "Credit"


def test_explain_segment_labels_elements_and_decodes_values() -> None:
    """The whole point: raw segment in, plain English out."""
    out = sg.explain_segment("BPR*I*9848.21*C*CHK")
    assert "BPR - Financial Information" in out
    assert "BPR02 = '9848.21'  (Total Actual Provider Payment Amount)" in out
    assert "-> Check" in out  # code value decoded


def test_explain_segment_tolerates_terminator_and_empty_elements() -> None:
    """Real 835s end segments with ~ and leave elements blank."""
    out = sg.explain_segment("CLP*PCN1*1*100.00*80.00**CH~")
    assert "CLP05 = ''" in out  # empty element still labelled
    assert "Patient Responsibility Amount" in out


def test_explain_segment_admits_what_it_does_not_know() -> None:
    """An unknown segment is reported, never invented."""
    out = sg.explain_segment("ZZZ*foo*bar")
    assert "not in our reference" in out
    assert "unknown element" in out


def test_explain_segment_marks_extra_elements_unknown() -> None:
    """More elements than the model defines must not be guessed at."""
    out = sg.explain_segment("LX*1*surplus*extra")
    assert "unknown element" in out


def test_explain_segment_honours_a_custom_separator() -> None:
    """The delimiter comes from the ISA and is not always '*'."""
    out = sg.explain_segment("BPR|I|9848.21", element_separator="|")
    assert "BPR01 = 'I'" in out


def test_explain_segment_rejects_empty_input() -> None:
    """Bad input raises a clear error, per the coding standards."""
    with pytest.raises(ValueError, match="empty segment"):
        sg.explain_segment("   ")
    with pytest.raises(ValueError, match="empty segment"):
        sg.explain_segment("~")


def test_segment_info_is_case_insensitive_and_safe() -> None:
    """Lookups normalise; unknown segments return None, never raise."""
    assert sg.segment_info("bpr") is sg.SEGMENTS["BPR"]
    assert sg.segment_info(" Clp ") is sg.SEGMENTS["CLP"]
    assert sg.segment_info("ZZZ") is None
