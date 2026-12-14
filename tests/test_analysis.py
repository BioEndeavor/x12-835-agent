"""Step 12 tests: the flagging rules and the parse -> analyse graph.

No LLM and no network. Every expected value below was read off
sample_03_mixed.835 with the parser, not assumed:

    PAID1001   paid in full          200.00 / 200.00
    COINS1002  PR-2 coinsurance      300.00 / 240.00, 60.00 patient
    LAB1003    DENIED CO-197         500.00 / 0.00, CARC 197 is actionable
    UNDER1004  CO-45 underpayment    400.00 / 290.00
    SPLIT1005  three-way split       500.00 / 210.00, CARC 97 is actionable
"""

from decimal import Decimal

import pytest

from app.analysis import (
    ACTIONABLE,
    DENIED,
    UNDERPAID,
    claim_flags,
    flag_claims,
    needs_review,
    patient_share,
)
from app.graph_agent import build_graph
from app.samples import load_sample
from tests.conftest import FakeModel, thread


@pytest.fixture(scope="module")
def claims() -> dict[str, object]:
    """Every claim in the mixed sample, by claim id."""
    parsed = load_sample()
    return {claim.claim_id: claim for payment in parsed.payments for claim in payment.claims}


# ------------------------------------------------------------ patient_share


def test_patient_share_totals_the_pr_adjustments(claims: dict) -> None:
    assert patient_share(claims["COINS1002"]) == Decimal("60.00")
    assert patient_share(claims["SPLIT1005"]) == Decimal("60.00")


def test_patient_share_is_zero_when_nothing_is_the_patients(claims: dict) -> None:
    """A CO write-off is never the patient's, however large."""
    assert patient_share(claims["LAB1003"]) == Decimal("0")
    assert patient_share(claims["UNDER1004"]) == Decimal("0")


# -------------------------------------------------------------- claim_flags


def test_a_claim_paid_in_full_is_not_flagged(claims: dict) -> None:
    assert claim_flags(claims["PAID1001"]) == ()


def test_a_denial_is_flagged_denied(claims: dict) -> None:
    assert DENIED in claim_flags(claims["LAB1003"])


def test_a_denial_is_not_also_called_underpaid(claims: dict) -> None:
    """Denied and underpaid are different next steps: appeal vs chase."""
    assert UNDERPAID not in claim_flags(claims["LAB1003"])


def test_an_underpayment_is_flagged_underpaid(claims: dict) -> None:
    assert claim_flags(claims["UNDER1004"]) == (UNDERPAID,)


def test_an_actionable_carc_adds_the_actionable_flag(claims: dict) -> None:
    """CARC 197 is in the ACTIONABLE set: the practice can do something."""
    assert set(claim_flags(claims["LAB1003"])) == {DENIED, ACTIONABLE}


def test_flags_come_back_in_a_fixed_order(claims: dict) -> None:
    """A report reads consistently only if the order is stable."""
    assert claim_flags(claims["LAB1003"]) == (DENIED, ACTIONABLE)
    assert claim_flags(claims["SPLIT1005"]) == (UNDERPAID, ACTIONABLE)


def test_patient_coinsurance_alone_still_counts_as_underpaid(claims: dict) -> None:
    """The payer underpaid relative to the charge; the patient owes 60.00.

    This one is a judgement call: the money is not lost, it is owed by the
    patient. It is flagged so the clerk knows to bill them.
    """
    assert claim_flags(claims["COINS1002"]) == (UNDERPAID,)


# -------------------------------------------------------------- flag_claims


def test_flag_claims_skips_the_claim_that_is_fine() -> None:
    flagged = flag_claims(load_sample())
    assert "PAID1001" not in {claim.claim_id for claim in flagged}
    assert len(flagged) == 4


def test_flag_claims_keeps_file_order() -> None:
    ids = [claim.claim_id for claim in flag_claims(load_sample())]
    assert ids == ["COINS1002", "LAB1003", "UNDER1004", "SPLIT1005"]


def test_flag_claims_carries_the_numbers_and_the_codes() -> None:
    split = next(c for c in flag_claims(load_sample()) if c.claim_id == "SPLIT1005")
    assert split.charge_amount == Decimal("500.00")
    assert split.paid_amount == Decimal("210.00")
    assert split.unpaid_amount == Decimal("290.00")
    assert split.patient_responsibility == Decimal("60.00")
    assert split.reason_codes == ("CO-45", "PR-2", "CO-97")
    assert split.trace_number == "0136505588"


# ------------------------------------------------------------- needs_review


def test_a_denial_always_needs_review() -> None:
    """SPEC F: a denial needs sign-off whatever it is worth."""
    flagged = flag_claims(load_sample())
    denials = tuple(c for c in flagged if DENIED in c.flags)
    assert needs_review(denials, threshold=Decimal("100000")) is True


def test_a_large_unpaid_amount_needs_review() -> None:
    flagged = flag_claims(load_sample())
    split = tuple(c for c in flagged if c.claim_id == "SPLIT1005")
    assert needs_review(split, threshold=Decimal("200")) is True


def test_an_amount_on_the_threshold_does_not_need_review() -> None:
    """SPEC A says "above" the threshold, so 290 does not trip 290."""
    flagged = flag_claims(load_sample())
    split = tuple(c for c in flagged if c.claim_id == "SPLIT1005")
    assert needs_review(split, threshold=Decimal("290")) is False


def test_nothing_flagged_needs_no_review() -> None:
    assert needs_review((), threshold=Decimal("0")) is False


# -------------------------------------------------------------- the graph


def test_the_graph_has_the_two_step_12_nodes() -> None:
    nodes = list(build_graph().get_graph().nodes)
    assert "parse" in nodes
    assert "analyse" in nodes


def test_the_graph_parses_and_analyses_a_sample(fake_model: FakeModel) -> None:
    result = build_graph().invoke(
        {"sample": "sample_03_mixed.835"}, config=thread("analysis-sample")
    )
    assert "error" not in result
    assert len(result["parsed"].payments) == 1
    assert len(result["flagged"]) == 4
    assert result["needs_review"] is True


def test_the_graph_accepts_raw_text_too(fake_model: FakeModel) -> None:
    """Step 16 uploads a file; it will pass text, not a sample name."""
    from app.samples import read_sample

    result = build_graph().invoke(
        {"text": read_sample("sample_03_mixed.835")}, config=thread("analysis-text")
    )
    assert len(result["flagged"]) == 4


def test_bad_input_is_reported_in_the_state_not_raised(fake_model: FakeModel) -> None:
    """A node that raises kills the run. The API needs a 400, not a 500."""
    result = build_graph().invoke(
        {"text": "this is not an 835 file"}, config=thread("analysis-bad")
    )
    assert result["error"]
    assert "flagged" not in result
