"""Step 7 tests: the sample files parse, balance and cover spec C's cases."""

from decimal import Decimal

import pytest

from app import samples
from app.reconcile import reconcile


def test_three_samples_exist() -> None:
    """Spec C asks for 3 sample files."""
    assert samples.list_samples() == [
        "sample_01_basic.835",
        "sample_02_multi_payment.835",
        "sample_03_mixed.835",
    ]


@pytest.mark.parametrize("name", samples.list_samples())
def test_every_sample_parses_and_balances(name: str) -> None:
    """A sample that does not parse or balance is a broken fixture."""
    parsed = samples.load_sample(name)
    assert parsed.version == "005010X221A1"
    assert parsed.payments, f"{name} has no payments"
    assert parsed.ignored_segments == (), f"{name} has unhandled segments"
    for payment in parsed.payments:
        result = reconcile(payment)
        assert result.balanced, f"{name}: {result.describe()}"


def test_unknown_sample_name_lists_the_alternatives() -> None:
    """The error reaches users through an MCP tool, so it must help."""
    with pytest.raises(ValueError, match="unknown sample"):
        samples.read_sample("nope.835")
    try:
        samples.read_sample("nope.835")
    except ValueError as exc:
        assert "sample_03_mixed.835" in str(exc)


def test_multi_payment_sample_has_two_payments() -> None:
    """Exercises ST/SE grouping on a real file, not just a fixture string."""
    parsed = samples.load_sample("sample_02_multi_payment.835")
    assert len(parsed.payments) == 2
    assert [p.payer.name for p in parsed.payments] == ["FIRST PAYER", "SECOND PAYER"]


def test_mixed_sample_covers_the_four_spec_c_cases() -> None:
    """Paid in full, PR-2 coinsurance, CO-197 denial, CO-45 underpayment."""
    claims = {c.claim_id: c for c in samples.load_sample().payments[0].claims}

    paid = claims["PAID1001"]
    assert paid.unpaid_amount == Decimal("0.00")
    assert paid.all_adjustments == ()

    coins = claims["COINS1002"]
    assert [(a.group_code, a.reason_code) for a in coins.all_adjustments] == [("PR", "2")]

    denied = claims["LAB1003"]
    assert denied.is_denied is True
    assert denied.paid_amount == Decimal("0.00")
    assert [(a.group_code, a.reason_code) for a in denied.all_adjustments] == [("CO", "197")]

    under = claims["UNDER1004"]
    assert under.is_denied is False
    assert [(a.group_code, a.reason_code) for a in under.all_adjustments] == [("CO", "45")]


def test_mixed_sample_has_a_payment_date() -> None:
    """x12sdk never emits BPR16 or DTM, so the sample is post-edited.

    Without this the parser's payment_date path is never exercised by a
    real file.
    """
    assert samples.load_sample().payments[0].payment_date == "20261130"


def test_mixed_sample_has_a_remark_code() -> None:
    """Likewise LQ: never generated, so added to the denied claim."""
    claims = {c.claim_id: c for c in samples.load_sample().payments[0].claims}
    line = claims["LAB1003"].service_lines[0]
    assert line.remark_codes == ("N130",)


def test_mixed_sample_has_a_provider_adjustment() -> None:
    """A PLB, including the composite reason form."""
    adjustments = samples.load_sample().payments[0].provider_adjustments
    assert len(adjustments) == 1
    assert adjustments[0].reason_code == "L6"
    assert adjustments[0].amount == Decimal("-25.00")


def test_samples_are_reproducible() -> None:
    """Fixed seeds: regenerating must produce identical bytes.

    This is what makes the files safe to commit and safe to diff.
    """
    from scripts.generate_samples import build_samples

    for name, text in build_samples().items():
        assert samples.read_sample(name) == text, f"{name} is stale; regenerate it"


# ------------------------------------------- the $290 question and the gap


def test_split_claim_accounts_for_every_dollar() -> None:
    """SPLIT1005 answers SPEC F's "where did the $290 go?".

    It is billed 500.00 and paid 210.00, so 290.00 is unpaid. That 290
    is split across THREE adjustments at TWO different group codes.

    Assert that:
      - the claim's unpaid_amount is 290.00
      - it has exactly 3 adjustments
      - their amounts SUM to exactly 290.00
    The last one is the real point: if the parts do not add up to the
    whole, trace_amount() in Step 9 will give a wrong answer.

    Get the claim with:
        claims = {c.claim_id: c for c in samples.load_sample().payments[0].claims}
        claim = claims["SPLIT1005"]
    """
    claims = {c.claim_id: c for c in samples.load_sample().payments[0].claims}
    claim = claims["SPLIT1005"]

    assert claim.charge_amount == Decimal("500.00")
    assert claim.paid_amount == Decimal("210.00")
    assert claim.unpaid_amount == Decimal("290.00")

    adjustments = claim.all_adjustments
    assert len(adjustments) == 3

    # The parts must equal the whole, exactly. This is what makes
    # trace_amount() in Step 9 able to say where every dollar went.
    assert sum((a.amount for a in adjustments), Decimal("0")) == Decimal("290.00")

    # Two different group codes, so the answer is not "it all went to
    # one place" - CO is written off, PR is billed to the patient.
    assert {a.group_code for a in adjustments} == {"CO", "PR"}
    assert [(a.group_code, a.reason_code, a.amount) for a in adjustments] == [
        ("CO", "45", Decimal("200.00")),
        ("PR", "2", Decimal("60.00")),
        ("CO", "97", Decimal("30.00")),
    ]


def test_no_sample_contains_a_denial_except_the_mixed_one() -> None:
    """Proves the recorded gap: generate_835() never emits a denial.

    Verified across 40 generated files - every CLP02 is "1". Only
    sample_03_mixed.835 has a denial, because it was built from explicit
    ClaimSpecs with status="4".

    Loop over every sample, every payment, every claim, and assert that
    is_denied is True ONLY for claims in sample_03_mixed.835.

    This test is documentation: it fails loudly if a future x12sdk
    starts generating denials, which would mean the hand-built sample
    is no longer needed.
    """
    denials_by_sample: dict[str, list[str]] = {}
    for name in samples.list_samples():
        denied = [
            claim.claim_id
            for payment in samples.load_sample(name).payments
            for claim in payment.claims
            if claim.is_denied
        ]
        if denied:
            denials_by_sample[name] = denied

    assert denials_by_sample == {"sample_03_mixed.835": ["LAB1003"]}, (
        f"only the hand-specified sample should contain a denial; got {denials_by_sample}"
    )
