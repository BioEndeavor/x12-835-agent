"""Turn parsed dataclasses into plain JSON for the frontend.

The MCP tools return prose because their consumer is a language model. The
frontend is not: it needs numbers it can put in a table and colour by status.
So this module is the second shape of the same data, and the only place that
knows what the UI's JSON looks like.

Money becomes a STRING, not a float. The parser keeps every amount as a
Decimal so reconciliation balances exactly, and json would turn a Decimal
into a float and reintroduce the rounding the Decimal was there to avoid.
The frontend only displays these, so a string is enough.
"""

from decimal import Decimal

from app.analysis import FlaggedClaim
from app.explain import next_step, next_steps
from app.models import Claim, File, Payment
from app.reconcile import reconcile


def _money(amount: Decimal) -> str:
    """Format an amount with two decimal places, as a string."""
    return f"{amount:.2f}"


def adjustment_view(group_code: str, reason_code: str, amount: Decimal, level: str) -> dict:
    """Describe one CAS adjustment for the UI.

    Args:
        group_code: CAS01, e.g. "CO".
        reason_code: The CARC, e.g. "45".
        amount: How much was adjusted.
        level: "claim" or "line".

    Returns:
        A JSON-ready dict.
    """
    return {
        "code": f"{group_code}-{reason_code}",
        "group": group_code,
        "reason": reason_code,
        "amount": _money(amount),
        "level": level,
    }


def claim_view(claim: Claim, flagged: FlaggedClaim | None) -> dict:
    """Describe one claim for the claims table.

    Args:
        claim: The parsed claim.
        flagged: Its analysis, if the rules flagged it. None means nothing is
            wrong with it, which the UI shows as "paid".

    Returns:
        A JSON-ready dict, including its adjustments and next step.
    """
    return {
        "claim_id": claim.claim_id,
        "patient_name": claim.patient_name,
        "status_code": claim.status_code,
        "charged": _money(claim.charge_amount),
        "paid": _money(claim.paid_amount),
        "unpaid": _money(claim.unpaid_amount),
        "patient_responsibility": _money(claim.patient_responsibility),
        "is_denied": claim.is_denied,
        "flags": list(flagged.flags) if flagged else [],
        "next_step": next_step(flagged) if flagged else None,
        "next_steps": [
            {"action": a.action, "amount": _money(a.amount), "codes": list(a.codes)}
            for a in (next_steps(flagged) if flagged else ())
        ],
        "adjustments": [
            adjustment_view(a.group_code, a.reason_code, a.amount, a.level)
            for a in claim.all_adjustments
        ],
        "remark_codes": list(claim.remark_codes),
    }


def payment_view(payment: Payment, flagged: tuple[FlaggedClaim, ...]) -> dict:
    """Describe one payment for a payment card.

    Args:
        payment: The parsed payment.
        flagged: Every flagged claim in the file; the matching ones are
            attached to their claims here.

    Returns:
        A JSON-ready dict, including its reconciliation status.
    """
    by_id = {f.claim_id: f for f in flagged if f.trace_number == payment.trace_number}
    balance = reconcile(payment)
    return {
        "trace_number": payment.trace_number,
        "amount": _money(payment.amount),
        "payment_method": payment.payment_method,
        "payment_date": payment.payment_date,
        "payer": payment.payer.name if payment.payer else None,
        "payee": payment.payee.name if payment.payee else None,
        "claim_count": len(payment.claims),
        "reconciled": balance.balanced,
        "reconcile_difference": _money(balance.difference),
        "provider_adjustments": [
            {
                "reason": pa.reason_code,
                "amount": _money(pa.amount),
                "reference_id": pa.reference_id,
            }
            for pa in payment.provider_adjustments
        ],
        "claims": [claim_view(c, by_id.get(c.claim_id)) for c in payment.claims],
    }


def file_view(parsed: File, flagged: tuple[FlaggedClaim, ...]) -> dict:
    """Describe a whole parsed file for the frontend.

    Args:
        parsed: The parsed 835.
        flagged: What the analysis rules flagged.

    Returns:
        A JSON-ready dict of every payment and claim.
    """
    return {
        "version": parsed.version,
        "payments": [payment_view(p, flagged) for p in parsed.payments],
        "ignored_segments": list(parsed.ignored_segments),
    }
