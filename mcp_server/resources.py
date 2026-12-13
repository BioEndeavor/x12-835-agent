"""Resources and the explain_remittance prompt.

A RESOURCE is read by URI, like a file: the client decides when to pull
it in. A TOOL is called by the model when it wants something. Rule of
thumb: resource = noun, tool = verb. The code tables are nouns, so they
are resources; looking one code up is a verb, so explain_code is a tool.
"""

import logging

from app import cas_codes as cc
from app.reconcile import reconcile
from app.segments import REQUIRED_SEGMENTS, SEGMENTS
from mcp_server import state
from mcp_server.app import mcp
from mcp_server.format import adjustment_lines, claim_line, payment_header

logger = logging.getLogger(__name__)


@mcp.resource("cas-codes://reference", mime_type="text/plain")
def cas_codes_reference() -> str:
    """The full CARC and group code tables this project knows.

    Returns:
        Group codes then reason codes, with sources.
    """
    lines = [
        "X12 CLAIM ADJUSTMENT CODES",
        "Source: https://x12.org/codes, retrieved 2026-12-13.",
        "X12 work products are copyrighted; see app/cas_tables.py.",
        "",
        f"GROUP CODES (who absorbs the adjustment) - valid in {cc.TARGET_VERSION}:",
    ]
    for code, group in cc.ACTIVE_GROUP_CODES.items():
        lines.append(f"  {code}  {group.description}")
    lines.append("")
    lines.append("DISCONTINUED GROUP CODES:")
    for code, group in cc.DISCONTINUED_GROUP_CODES.items():
        lines.append(f"  {code}  {group.description} - {group.note}")
    lines.append("")
    lines.append(f"REASON CODES (CARC) - {len(cc.REASON_CODES)} of the hundreds X12 defines:")
    for code in sorted(cc.REASON_CODES, key=int):
        reason = cc.REASON_CODES[code]
        flag = " [ACTIONABLE]" if code in cc.ACTIONABLE else ""
        lines.append(f"  {code:>4}  {reason.description}{flag}")
    lines.append("")
    lines.append(
        "ACTIONABLE means the payer's decision may change if the practice "
        "acts. Any code not listed above is unknown to us: do not guess."
    )
    return "\n".join(lines)


@mcp.resource("x12-segments://reference", mime_type="text/plain")
def segments_reference() -> str:
    """Segment and element meanings for the 835 segments we parse.

    Returns:
        Each segment with its official name and every element in order.
    """
    lines = [
        "X12 835 SEGMENT REFERENCE",
        "Derived from x12sdk==3.2.0, x12sdk.v5010.segments,",
        "implementation guide 005010X221A1.",
        "",
    ]
    for segment_id in REQUIRED_SEGMENTS:
        info = SEGMENTS[segment_id]
        lines.append(f"{segment_id} - {info.name}")
        for position, element in enumerate(info.elements, start=1):
            ref = f"{segment_id}{position:02d}"
            codes = info.code_values.get(ref)
            suffix = f"   values: {', '.join(sorted(codes))}" if codes else ""
            lines.append(f"  {ref}  {element}{suffix}")
        lines.append("")
    return "\n".join(lines)


@mcp.resource("remittance://{trace_no}", mime_type="text/plain")
def remittance(trace_no: str) -> str:
    """One payment and all its claims, as a readable document.

    Args:
        trace_no: The payment's TRN02 trace number.

    Returns:
        The payment, its reconciliation, and every claim with its
        adjustments.
    """
    payment = state.payment_or_none(trace_no)
    if isinstance(payment, str):
        return payment

    check = reconcile(payment)
    blocks = [payment_header(payment), f"  {check.describe()}", "", "CLAIMS:"]
    for claim in payment.claims:
        blocks.append(claim_line(claim))
        blocks.extend(adjustment_lines(claim))
    return "\n".join(blocks)


@mcp.prompt()
def explain_remittance(trace_no: str = "") -> str:
    """Ask for a plain-English explanation of a remittance, with next steps.

    Args:
        trace_no: Optional trace number. Left empty, the prompt covers
            every payment in the loaded file.

    Returns:
        The prompt text for the model.
    """
    scope = f"payment {trace_no}" if trace_no else "every payment in the loaded file"
    return (
        f"Explain {scope} from this 835 remittance advice to a medical billing "
        "clerk who does not read X12.\n\n"
        "For each claim, state:\n"
        "  1. What the payer did: paid in full, partially paid, or denied.\n"
        "  2. Why, in plain English, using the adjustment reason codes.\n"
        "  3. The single next step: bill the patient, correct and resubmit, "
        "appeal, or write off.\n\n"
        "Rules you must follow:\n"
        "  - Use the tools. Every amount, name, claim id and date in your "
        "answer must come from a tool result. Never state a figure a tool "
        "has not given you.\n"
        "  - If the file does not contain something, say so plainly rather "
        "than estimating it.\n"
        "  - Group codes decide who you talk to: CO is written off under "
        "contract and must NOT be billed to the patient; PR is the patient's "
        "share and should be billed to them.\n"
        "  - Call explain_segment if asked what a segment or element means. "
        "Do not recall element positions from memory.\n"
        "  - Start with the claims that have money at stake."
    )
