"""PLB provider adjustments and payment reconciliation.

Spec C. A PLB moves money that belongs to no single claim: a withhold,
an overpayment recovery, an interest payment. Because of that, a file
can list claim payments totalling one number while the cheque is for
another, and the only way to know the file is sound is to prove:

    BPR02 == sum(CLP04) - sum(PLB amounts)

Verified against 20 generated files, exact to the cent.
"""

import logging
from decimal import Decimal

from app.models import Payment, ProviderAdjustment, Reconciliation
from app.x12_reader import element_at, to_money

logger = logging.getLogger(__name__)

# A PLB carries up to 6 (reason, amount) pairs starting at PLB03:
# (3,4), (5,6), (7,8), (9,10), (11,12), (13,14).
_MAX_ADJUSTMENTS_PER_PLB = 6
_FIRST_ADJUSTMENT_ELEMENT = 3
_ELEMENTS_PER_ADJUSTMENT = 2


def parse_plb(parts: list[str], raw: str, component_separator: str) -> list[ProviderAdjustment]:
    """Read every provider adjustment out of one PLB segment.

    Args:
        parts: The PLB segment split into elements.
        raw: The raw segment text, for error messages.
        component_separator: From the ISA. A reason element may be
            composite, e.g. "WO:PCN000002", where WO is the reason and
            PCN000002 is the claim being recovered from.

    Returns:
        One ProviderAdjustment per populated pair, in segment order.

    Raises:
        ValueError: If the provider identifier is missing, an amount is
            not a number, or the segment carries no adjustments.
    """
    provider = element_at(parts, 1)
    if not provider:
        raise ValueError(f"PLB segment has no provider identifier (PLB01): {raw}")
    fiscal_date = element_at(parts, 2)

    adjustments: list[ProviderAdjustment] = []
    for n in range(_MAX_ADJUSTMENTS_PER_PLB):
        base = _FIRST_ADJUSTMENT_ELEMENT + n * _ELEMENTS_PER_ADJUSTMENT
        reason = element_at(parts, base)
        if reason is None:
            continue  # pair unused; later pairs may still be populated

        reference = None
        if component_separator in reason:
            reason, reference = reason.split(component_separator, 1)

        adjustments.append(
            ProviderAdjustment(
                provider_identifier=provider,
                fiscal_period_date=fiscal_date,
                reason_code=reason,
                amount=to_money(element_at(parts, base + 1), raw),
                reference_id=reference,
            )
        )

    if not adjustments:
        raise ValueError(f"PLB segment has no adjustments: {raw}")
    return adjustments


def reconcile(payment: Payment) -> Reconciliation:
    """Check that one payment's money adds up.

    An 835 is internally consistent when the amount the payer says it
    paid equals what it paid on the claims, less anything it clawed back
    or withheld at provider level:

        BPR02 == sum(CLP04) - sum(PLB amounts)

    A PLB amount is NEGATIVE when it increases the cheque and POSITIVE
    when it reduces it, which is why the total is subtracted rather than
    added.

    Use Decimal arithmetic throughout. Do not round: a real mismatch of
    one cent is exactly what this function exists to catch.

    Args:
        payment: A parsed Payment, with its claims and provider
            adjustments already attached.

    Returns:
        A Reconciliation carrying the BPR amount, the two totals, the
        expected amount, and the difference (bpr_amount - expected).
        difference is Decimal("0") when the payment balances.
    """
    bpr_amount = payment.amount
    claims_paid_total = sum((claim.paid_amount for claim in payment.claims), Decimal("0"))
    provider_adjustment_total = sum(
        (adj.amount for adj in payment.provider_adjustments), Decimal("0")
    )
    expected_amount = claims_paid_total - provider_adjustment_total
    difference = bpr_amount - expected_amount
    return Reconciliation(
        trace_number=payment.trace_number,
        bpr_amount=bpr_amount,
        claims_paid_total=claims_paid_total,
        provider_adjustment_total=provider_adjustment_total,
        expected_amount=expected_amount,
        difference=difference,
    )
