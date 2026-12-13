"""Turning parsed 835 objects into text a language model can read.

Shared by every tool so one claim is described the same way everywhere.
Formatting is deliberately plain and labelled: "billed 500.00, paid
0.00" is harder to misread than a nested object, and every figure the
model repeats traces back to a line it was handed.
"""

from decimal import Decimal

from app import cas_codes as cc
from app.models import Claim, Payment


def money(value: Decimal) -> str:
    """Format an amount with exactly two decimals, always."""
    return f"{value:.2f}"


def claim_status(claim: Claim) -> str:
    """One word for how a claim was adjudicated."""
    if claim.is_denied:
        return "DENIED"
    if claim.unpaid_amount == 0:
        return "paid in full"
    return "partially paid"


def claim_line(claim: Claim) -> str:
    """One readable line summarising a claim."""
    patient = claim.patient_name or "patient not named in file"
    return (
        f"  {claim.claim_id}: {claim_status(claim)}. Patient {patient}. "
        f"Billed {money(claim.charge_amount)}, "
        f"paid {money(claim.paid_amount)}, "
        f"unpaid {money(claim.unpaid_amount)}."
    )


def describe_adjustment(group_code: str, reason_code: str) -> str:
    """Plain-English meaning of one group/reason pair."""
    reason = cc.reason_code(reason_code)
    meaning = reason.description if reason else "reason code not in our table"
    group = cc.group_code(group_code)
    who = group.description if group else "group code not in our table"
    return f"{meaning} ({who})"


def adjustment_lines(claim: Claim) -> list[str]:
    """Readable lines for every adjustment on a claim, with meanings."""
    lines: list[str] = []
    for adjustment in claim.all_adjustments:
        flag = " [ACTIONABLE]" if cc.is_actionable(adjustment.reason_code) else ""
        lines.append(
            f"    {adjustment.level}-level {adjustment.group_code}-"
            f"{adjustment.reason_code} {money(adjustment.amount)}: "
            f"{describe_adjustment(adjustment.group_code, adjustment.reason_code)}{flag}"
        )
    return lines


def payment_header(payment: Payment) -> str:
    """One readable block describing a payment."""
    payer = payment.payer.name if payment.payer else "payer not named in file"
    payee = payment.payee.name if payment.payee else "payee not named in file"
    method = payment.payment_method or "not stated"
    # Phrased as a clause, not "date <value>": the absent case has to read
    # as a sentence too, because this text is consumed by a model.
    date = f"paid {payment.payment_date}" if payment.payment_date else "no payment date in file"
    return (
        f"Trace number {payment.trace_number}: {money(payment.amount)} "
        f"from {payer} to {payee}. "
        f"Method {method}, {date}. "
        f"{payment.claim_count} claim(s)."
    )


def all_remarks(claim: Claim) -> list[str]:
    """Remark codes from the claim and all its service lines."""
    return list(claim.remark_codes) + [
        code for line in claim.service_lines for code in line.remark_codes
    ]
