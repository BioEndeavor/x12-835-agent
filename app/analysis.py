"""Decide which claims a human should look at. Plain Python, no LLM.

SPEC F puts parse and analyse before any model call, and this is the analyse
half. Keeping it out of the graph means the flagging rules are unit-testable
and deterministic: the same file always produces the same flags, which is
what the Step 18 evals score against.

A claim is flagged for one or more of three reasons, and they are not
exclusive - a denial can also be actionable.
"""

from dataclasses import dataclass, field
from decimal import Decimal

from app.cas_codes import is_actionable  # noqa: F401 - used by claim_flags
from app.models import Adjustment, Claim, File

# The flags a claim can carry. Strings, because they end up in a report a
# person reads, not only in code.
DENIED = "denied"
UNDERPAID = "underpaid"
ACTIONABLE = "actionable"


@dataclass(frozen=True)
class FlaggedClaim:
    """One claim worth a person's attention, with why.

    Attributes:
        claim_id: CLP01, the practice's own claim number.
        trace_number: TRN02 of the payment it arrived on.
        patient_name: From NM1*QC, if the file named one.
        charge_amount: CLP03, what was billed.
        paid_amount: CLP04, what the payer paid.
        unpaid_amount: Billed minus paid.
        patient_responsibility: Total of the PR-group adjustments.
        flags: Why it was flagged: any of DENIED, UNDERPAID, ACTIONABLE.
        reason_codes: Every CARC on the claim, as "CO-45" strings, for display.
        carc_codes: The same codes bare, e.g. ("45", "2"), for lookups.
        adjustments: Every CAS adjustment with its amount, so a next step
            can be worked out per adjustment rather than per claim. One
            claim often needs several different actions.
    """

    claim_id: str
    trace_number: str
    patient_name: str | None
    charge_amount: Decimal
    paid_amount: Decimal
    unpaid_amount: Decimal
    patient_responsibility: Decimal
    flags: tuple[str, ...]
    reason_codes: tuple[str, ...] = field(default=())
    carc_codes: tuple[str, ...] = field(default=())
    adjustments: tuple[Adjustment, ...] = field(default=())


def patient_share(claim: Claim) -> Decimal:
    """Total the PR-group adjustments on a claim.

    CLP05 is meant to hold this, but x12sdk writes 0.00 even when PR
    adjustments exist, so the adjustments are the reliable source.

    Args:
        claim: The claim to total.

    Returns:
        The sum of every PR adjustment, claim and line level. Decimal, so it
        can be compared against money without rounding error.
    """
    return sum(
        (adj.amount for adj in claim.all_adjustments if adj.group_code == "PR"),
        Decimal("0"),
    )


def claim_flags(claim: Claim) -> tuple[str, ...]:
    """Decide why, if at all, a claim needs attention.

    The three rules, which may all apply at once:
      DENIED     - CLP02 says denied. Read the status, not the paid amount:
                   a reversal and a zero-dollar claim also pay nothing.
      UNDERPAID  - money is unpaid but the claim was not denied outright.
      ACTIONABLE - at least one CARC is in the ACTIONABLE set, meaning the
                   practice can do something about it rather than write it off.

    Args:
        claim: The claim to judge.

    Returns:
        The flags that apply, in the order DENIED, UNDERPAID, ACTIONABLE.
        An empty tuple means the claim is fine and needs no attention.
    """
    flags: list[str] = []
    if claim.is_denied:
        flags.append(DENIED)
    if claim.unpaid_amount > Decimal("0") and not claim.is_denied:
        flags.append(UNDERPAID)
    if any(is_actionable(adj.reason_code) for adj in claim.all_adjustments):
        flags.append(ACTIONABLE)
    return tuple(flags)


def flag_claims(parsed: File) -> tuple[FlaggedClaim, ...]:
    """Walk a parsed file and describe every claim that needs attention.

    Args:
        parsed: The file to analyse.

    Returns:
        One FlaggedClaim per flagged claim, in file order. Claims with no
        flags are left out.
    """
    flagged: list[FlaggedClaim] = []
    for payment in parsed.payments:
        for claim in payment.claims:
            flags = claim_flags(claim)
            if not flags:
                continue
            flagged.append(
                FlaggedClaim(
                    claim_id=claim.claim_id,
                    trace_number=payment.trace_number,
                    patient_name=claim.patient_name,
                    charge_amount=claim.charge_amount,
                    paid_amount=claim.paid_amount,
                    unpaid_amount=claim.unpaid_amount,
                    patient_responsibility=patient_share(claim),
                    flags=flags,
                    reason_codes=tuple(
                        f"{adj.group_code}-{adj.reason_code}" for adj in claim.all_adjustments
                    ),
                    carc_codes=tuple(adj.reason_code for adj in claim.all_adjustments),
                    adjustments=claim.all_adjustments,
                )
            )
    return tuple(flagged)


def needs_review(flagged: tuple[FlaggedClaim, ...], threshold: Decimal) -> bool:
    """Say whether a human must sign off before the agent goes further.

    SPEC F: a denial, or an unpaid amount over REVIEW_THRESHOLD, needs human
    review. Step 14 turns a True here into a LangGraph interrupt().

    Args:
        flagged: The claims analyse flagged.
        threshold: REVIEW_THRESHOLD, in dollars.

    Returns:
        True if any flagged claim is denied, or has an unpaid amount strictly
        greater than the threshold.
    """
    for claim in flagged:
        if DENIED in claim.flags or claim.unpaid_amount > threshold:
            return True
    return False
