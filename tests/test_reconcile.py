"""Step 6 tests: PLB provider adjustments and reconcile().

The parse_plb tests pass already. The reconcile tests are the target
for the implementation in app/reconcile.py.
"""

from decimal import Decimal

import pytest
from x12sdk.generate import generate_835

from app import parser
from app.models import Reconciliation
from app.reconcile import parse_plb, reconcile

# A payment that balances exactly:
#   claims paid 250.00 + 150.00 = 400.00
#   PLB         -25.00  (negative: INCREASES the cheque)
#   BPR         400.00 - (-25.00) = 425.00
BALANCED = (
    "ISA*00*          *00*          *30*PAYER          *30*PROVIDER       "
    "*260101*1200*^*00501*000000001*0*T*:~\n"
    "GS*HP*PAYER*PROVIDER*20260101*1200*1*X*005010X221A1~\n"
    "ST*835*0001~\n"
    "BPR*I*425.00*C*CHK~\n"
    "TRN*1*TRACE-BAL*999~\n"
    "N1*PR*BIG PAYER~\n"
    "LX*1~\n"
    "CLP*C-1*1*300.00*250.00*50.00*CH*AAA~\n"
    "SVC*HC:99213*300.00*250.00**1~\n"
    "CAS*PR*2*50.00~\n"
    "CLP*C-2*1*200.00*150.00*0*CH*BBB~\n"
    "SVC*HC:99214*200.00*150.00**1~\n"
    "CAS*CO*45*50.00~\n"
    "PLB*1234567890*20251231*L6*-25.00~\n"
    "SE*12*0001~\n"
    "GE*1*1~\n"
    "IEA*1*000000001~"
)

# The same file with BPR overstated by 10.00. Nothing else changes.
UNBALANCED = BALANCED.replace("BPR*I*425.00*C*CHK", "BPR*I*435.00*C*CHK")

# No PLB at all: BPR must simply equal the claim payments.
NO_PLB = BALANCED.replace("PLB*1234567890*20251231*L6*-25.00~\n", "").replace(
    "BPR*I*425.00*C*CHK", "BPR*I*400.00*C*CHK"
)


# ---------------------------------------------------------------- parse_plb


def test_parse_plb_reads_a_simple_adjustment() -> None:
    parts = ["PLB", "1234567890", "20251231", "L6", "-19.86"]
    adjustments = parse_plb(parts, "PLB*1234567890*20251231*L6*-19.86", ":")
    assert len(adjustments) == 1
    a = adjustments[0]
    assert a.provider_identifier == "1234567890"
    assert a.fiscal_period_date == "20251231"
    assert a.reason_code == "L6"
    assert a.amount == Decimal("-19.86")
    assert a.reference_id is None


def test_parse_plb_splits_a_composite_reason() -> None:
    """A composite reason: WO recovering against claim PCN000002."""
    parts = ["PLB", "199", "20251231", "WO:PCN000002", "61.14"]
    a = parse_plb(parts, "raw", ":")[0]
    assert a.reason_code == "WO"
    assert a.reference_id == "PCN000002"
    assert a.amount == Decimal("61.14")


def test_parse_plb_reads_several_pairs() -> None:
    parts = ["PLB", "199", "20251231", "L6", "-10.00", "WO", "25.00", "CS", "-5.00"]
    adjustments = parse_plb(parts, "raw", ":")
    assert [a.reason_code for a in adjustments] == ["L6", "WO", "CS"]
    assert sum(a.amount for a in adjustments) == Decimal("10.00")


def test_parse_plb_rejects_a_missing_provider_id() -> None:
    with pytest.raises(ValueError, match="no provider identifier"):
        parse_plb(["PLB", "", "20251231", "L6", "-1.00"], "raw", ":")


def test_parse_plb_rejects_an_empty_segment() -> None:
    with pytest.raises(ValueError, match="no adjustments"):
        parse_plb(["PLB", "199", "20251231"], "raw", ":")


def test_plb_is_attached_to_the_payment() -> None:
    p = parser.parse(BALANCED).payments[0]
    assert len(p.provider_adjustments) == 1
    assert p.provider_adjustments[0].amount == Decimal("-25.00")


# ---------------------------------------------------------------- reconcile
# These tests are the target for reconcile(), which Joash is writing.
# strict=True means that once it works, these turn into FAILURES telling
# you to delete the marker. Remove TODO_JOASH from each test as you go.
TODO_JOASH = pytest.mark.xfail(
    raises=NotImplementedError,
    strict=True,
    reason="reconcile() not implemented yet (Step 6)",
)

# These are the tests to make pass.


@TODO_JOASH
def test_reconcile_returns_a_reconciliation() -> None:
    result = reconcile(parser.parse(BALANCED).payments[0])
    assert isinstance(result, Reconciliation)
    assert result.trace_number == "TRACE-BAL"


@TODO_JOASH
def test_reconcile_balances_a_correct_file() -> None:
    """Claims 400.00 - PLB (-25.00) = 425.00, which is the BPR."""
    result = reconcile(parser.parse(BALANCED).payments[0])
    assert result.bpr_amount == Decimal("425.00")
    assert result.claims_paid_total == Decimal("400.00")
    assert result.provider_adjustment_total == Decimal("-25.00")
    assert result.expected_amount == Decimal("425.00")
    assert result.difference == Decimal("0")
    assert result.balanced is True


@TODO_JOASH
def test_reconcile_detects_an_overstated_bpr() -> None:
    """BPR claims 435.00 but the file only accounts for 425.00."""
    result = reconcile(parser.parse(UNBALANCED).payments[0])
    assert result.balanced is False
    assert result.expected_amount == Decimal("425.00")
    assert result.difference == Decimal("10.00")


@TODO_JOASH
def test_reconcile_works_without_any_plb() -> None:
    """No PLB means the total is zero, not a crash."""
    result = reconcile(parser.parse(NO_PLB).payments[0])
    assert result.provider_adjustment_total == Decimal("0")
    assert result.expected_amount == Decimal("400.00")
    assert result.balanced is True


@TODO_JOASH
def test_reconcile_uses_decimal_not_float() -> None:
    """Money must stay exact; see Step 4."""
    result = reconcile(parser.parse(BALANCED).payments[0])
    for value in (
        result.bpr_amount,
        result.claims_paid_total,
        result.provider_adjustment_total,
        result.expected_amount,
        result.difference,
    ):
        assert isinstance(value, Decimal), f"{value!r} is {type(value).__name__}"


@TODO_JOASH
def test_reconcile_does_not_round_away_one_cent() -> None:
    """A one-cent mismatch is exactly what this function must catch."""
    one_cent_off = BALANCED.replace("BPR*I*425.00*C*CHK", "BPR*I*425.01*C*CHK")
    result = reconcile(parser.parse(one_cent_off).payments[0])
    assert result.balanced is False
    assert result.difference == Decimal("0.01")


@TODO_JOASH
def test_reconcile_counts_claim_payments_only_not_adjustments() -> None:
    """CLP04 is the sum; CAS amounts must NOT be added in.

    BALANCED has 100.00 of CAS adjustments across its two claims. If
    those leaked into claims_paid_total it would read 500.00.
    """
    result = reconcile(parser.parse(BALANCED).payments[0])
    assert result.claims_paid_total == Decimal("400.00")


@TODO_JOASH
@pytest.mark.parametrize("seed", [0, 1, 2, 3, 5, 7, 11, 13])
@TODO_JOASH
def test_generated_files_all_balance(seed: int) -> None:
    """Spec C: report a mismatch. Real x12sdk files must balance."""
    payment = parser.parse(generate_835(seed=seed, claims=3)).payments[0]
    result = reconcile(payment)
    assert result.balanced, result.describe()


@TODO_JOASH
def test_describe_reads_well_both_ways() -> None:
    """The string goes to a human and to an LLM, so it must be clear."""
    good = reconcile(parser.parse(BALANCED).payments[0]).describe()
    assert "balances" in good
    assert "TRACE-BAL" in good

    bad = reconcile(parser.parse(UNBALANCED).payments[0]).describe()
    assert "DOES NOT BALANCE" in bad
    assert "10.00" in bad
