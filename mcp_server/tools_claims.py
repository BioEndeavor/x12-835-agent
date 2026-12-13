"""Tools about claims: get_claims, find_claim, trace_amount."""

import logging
from decimal import Decimal

from app import cas_codes as cc
from app.models import Claim
from mcp_server import state
from mcp_server.app import mcp
from mcp_server.format import (
    adjustment_lines,
    all_remarks,
    claim_line,
    claim_status,
    describe_adjustment,
    money,
    payment_header,
)

logger = logging.getLogger(__name__)

# CAS01 group code meaning the patient owes the money.
_PATIENT_GROUP = "PR"


def _find_claims(needle: str) -> list[tuple[str, Claim]]:
    """Search the loaded file for claims by id or patient name.

    Args:
        needle: A claim id or part of a patient's name, case-insensitive.

    Returns:
        (trace_number, claim) pairs that match.
    """
    wanted = needle.strip().upper()
    found: list[tuple[str, Claim]] = []
    for payment in state.current().payments:
        for claim in payment.claims:
            name = (claim.patient_name or "").upper()
            if wanted == claim.claim_id.upper() or wanted in name:
                found.append((payment.trace_number, claim))
    return found


@mcp.tool()
def get_claims(trace_no: str) -> str:
    """List the claims on one payment, with every adjustment explained.

    Args:
        trace_no: The payment's TRN02 trace number, as shown by
            list_payments.

    Returns:
        The payment header, then one block per claim with its
        adjustments and remark codes.
    """
    payment = state.payment_or_none(trace_no)
    if isinstance(payment, str):
        return payment

    if not payment.claims:
        return f"{payment_header(payment)}\n  This payment has no claims."

    blocks = [payment_header(payment)]
    for claim in payment.claims:
        blocks.append(claim_line(claim))
        blocks.extend(adjustment_lines(claim))
        remarks = all_remarks(claim)
        if remarks:
            blocks.append(f"    Remark codes: {', '.join(remarks)}")
    return "\n".join(blocks)


@mcp.tool()
def find_claim(query: str) -> str:
    """Find a claim by its claim id or by patient name.

    Use this to answer questions naming a specific claim or patient,
    e.g. "why was LAB1003 denied?" or "what happened to Mr Wilson?".

    Args:
        query: A claim id such as "LAB1003", or part of a patient's
            name such as "WILSON". Case-insensitive.

    Returns:
        Each matching claim with its payment's trace number, amounts,
        adjustments and remark codes. Says plainly when nothing matches.
    """
    try:
        matches = _find_claims(query)
    except ValueError as exc:
        return str(exc)

    if not matches:
        available = [c.claim_id for p in state.current().payments for c in p.claims]
        return (
            f"No claim matches {query!r} in this file. "
            f"Claim ids present: {', '.join(available) or 'none'}."
        )

    blocks = [f"{len(matches)} claim(s) match {query!r}:"]
    for trace_no, claim in matches:
        blocks.append(f"\n  On payment {trace_no}:")
        blocks.append(claim_line(claim))
        blocks.extend(adjustment_lines(claim))
        remarks = all_remarks(claim)
        if remarks:
            blocks.append(f"    Remark codes: {', '.join(remarks)}")
    return "\n".join(blocks)


@mcp.tool()
def trace_amount(claim_id: str) -> str:
    """Show where every unpaid dollar on a claim went.

    Breaks billed-minus-paid down by every CAS adjustment, at claim and
    line level, and states how much of it is the patient's. The parts
    are checked to add up EXACTLY to the unpaid amount, and a mismatch
    is reported rather than hidden.

    Use this to answer "where did the $290 go?".

    Args:
        claim_id: The claim id, e.g. "SPLIT1005".

    Returns:
        A full breakdown with a running total and a balance check.
    """
    try:
        matches = _find_claims(claim_id)
    except ValueError as exc:
        return str(exc)

    exact = [(t, c) for t, c in matches if c.claim_id.upper() == claim_id.strip().upper()]
    if not exact:
        available = [c.claim_id for p in state.current().payments for c in p.claims]
        return (
            f"No claim with id {claim_id!r}. Claim ids present: {', '.join(available) or 'none'}."
        )

    trace_no, claim = exact[0]
    lines = [
        f"Claim {claim.claim_id} on payment {trace_no} ({claim_status(claim)}):",
        f"  Billed (CLP03):  {money(claim.charge_amount)}",
        f"  Paid   (CLP04): -{money(claim.paid_amount)}",
        f"  UNPAID:          {money(claim.unpaid_amount)}",
        "",
        "That unpaid amount is accounted for as:",
    ]

    running = Decimal("0")
    for adjustment in claim.all_adjustments:
        running += adjustment.amount
        flag = " [ACTIONABLE]" if cc.is_actionable(adjustment.reason_code) else ""
        lines.append(
            f"  {money(adjustment.amount):>10}  {adjustment.group_code}-"
            f"{adjustment.reason_code} ({adjustment.level} level): "
            f"{describe_adjustment(adjustment.group_code, adjustment.reason_code)}{flag}"
        )
    if not claim.all_adjustments:
        lines.append("  (no CAS adjustments on this claim)")

    lines.append(f"  {'-' * 10}")
    lines.append(f"  {money(running):>10}  total of the parts")

    difference = claim.unpaid_amount - running
    if difference == 0:
        lines.append("  The parts add up to the unpaid amount exactly.")
    else:
        lines.append(
            f"  WARNING: the parts do not add up. Unpaid is "
            f"{money(claim.unpaid_amount)} but the adjustments total "
            f"{money(running)}, a difference of {money(difference)}. "
            "Some of this claim is unexplained by the file."
        )

    patient_share = sum(
        (a.amount for a in claim.all_adjustments if a.group_code == _PATIENT_GROUP),
        Decimal("0"),
    )
    lines.append("")
    lines.append(f"  Of that, the PATIENT owes {money(patient_share)} (group code PR).")
    lines.append(
        f"  The remaining {money(running - patient_share)} is not billable to the patient."
    )
    # CLP05 should equal the PR total. x12sdk leaves CLP05 empty, so a
    # disagreement is reported rather than silently preferred either way.
    if claim.patient_responsibility != patient_share:
        lines.append(
            f"  NOTE: CLP05 in the file says {money(claim.patient_responsibility)}, "
            f"which disagrees with the PR adjustments totalling {money(patient_share)}."
        )
    return "\n".join(lines)
