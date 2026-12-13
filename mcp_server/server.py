"""MCP server for 835 remittance files.

Spec D, Step 8: load_sample, list_payments, get_claims. The remaining
tools, resources and the prompt arrive in Step 9.

Uses MCP Python SDK 1.x: `from mcp.server.fastmcp import FastMCP`.
NOT mcp 2.x - langchain-mcp-adapters 0.3.2 requires mcp<2 and the two
agents in Steps 11 and 13 both load their tools from this server.

WHY TOOLS RETURN FORMATTED TEXT, NOT RAW JSON: the consumer is a
language model. Text with labelled amounts ("billed 500.00, paid 0.00")
is harder to misread than a nested object, and every number the model
repeats then traces back to a line it was given. Spec F requires every
number in an answer to come from a tool result.

Run it:
    python -m mcp_server.server

Inspect it:
    npx @modelcontextprotocol/inspector .venv/bin/python -m mcp_server.server
"""

import logging
import sys
from decimal import Decimal

from mcp.server.fastmcp import FastMCP

from app import cas_codes as cc
from app.models import Claim, Payment
from app.reconcile import reconcile
from app.samples import DEFAULT_SAMPLE, list_samples
from mcp_server import state

logger = logging.getLogger(__name__)

mcp = FastMCP(
    "x12-835-agent",
    instructions=(
        "Tools for reading an X12 835 remittance advice. Load a file first "
        "with load_sample, then use list_payments to see the payments and "
        "get_claims to see the claims on one of them. Every amount these "
        "tools report comes from the file itself: never state a figure that "
        "a tool has not given you."
    ),
)


def _money(value: Decimal) -> str:
    """Format an amount for a model to read, always two decimals."""
    return f"{value:.2f}"


def _claim_line(claim: Claim) -> str:
    """One readable line summarising a claim."""
    if claim.is_denied:
        status = "DENIED"
    elif claim.unpaid_amount == 0:
        status = "paid in full"
    else:
        status = "partially paid"
    patient = claim.patient_name or "patient not named in file"
    return (
        f"  {claim.claim_id}: {status}. Patient {patient}. "
        f"Billed {_money(claim.charge_amount)}, "
        f"paid {_money(claim.paid_amount)}, "
        f"unpaid {_money(claim.unpaid_amount)}."
    )


def _adjustment_lines(claim: Claim) -> list[str]:
    """Readable lines for every adjustment on a claim, with meanings."""
    lines: list[str] = []
    for adjustment in claim.all_adjustments:
        reason = cc.reason_code(adjustment.reason_code)
        meaning = reason.description if reason else "reason code not in our table"
        group = cc.group_code(adjustment.group_code)
        who = group.description if group else "group code not in our table"
        flag = " [ACTIONABLE]" if cc.is_actionable(adjustment.reason_code) else ""
        lines.append(
            f"    {adjustment.level}-level {adjustment.group_code}-"
            f"{adjustment.reason_code} {_money(adjustment.amount)}: "
            f"{meaning} ({who}){flag}"
        )
    return lines


def _payment_header(payment: Payment) -> str:
    """One readable block describing a payment."""
    payer = payment.payer.name if payment.payer else "payer not named in file"
    payee = payment.payee.name if payment.payee else "payee not named in file"
    date = payment.payment_date or "no payment date in file"
    return (
        f"Trace number {payment.trace_number}: {_money(payment.amount)} "
        f"from {payer} to {payee}. "
        f"Method {payment.payment_method or 'not stated'}, date {date}. "
        f"{payment.claim_count} claim(s)."
    )


@mcp.tool()
def load_sample(name: str = DEFAULT_SAMPLE) -> str:
    """Load one of the bundled sample 835 files so the other tools can read it.

    Args:
        name: Sample filename. Defaults to the mixed sample, which
            contains a paid claim, patient coinsurance, a denial and an
            underpayment.

    Returns:
        A confirmation naming the file and how many payments it holds.
    """
    try:
        parsed = state.load_sample_file(name)
    except ValueError as exc:
        return f"Could not load {name!r}: {exc}"
    return (
        f"Loaded {name}: {len(parsed.payments)} payment(s), "
        f"{sum(p.claim_count for p in parsed.payments)} claim(s). "
        f"X12 version {parsed.version}."
    )


@mcp.tool()
def list_sample_files() -> str:
    """List the sample 835 files available to load.

    Returns:
        One filename per line.
    """
    available = list_samples()
    if not available:
        return "No sample files are available."
    return "Available samples:\n" + "\n".join(f"  {n}" for n in available)


@mcp.tool()
def list_payments() -> str:
    """List every payment in the loaded 835 file.

    Each payment is one ST/SE transaction: a single cheque or EFT, with
    its trace number, amount, payer, payee and claim count, plus whether
    its money reconciles.

    Returns:
        One block per payment, or a readable error if nothing is loaded.
    """
    try:
        parsed = state.current()
    except ValueError as exc:
        return str(exc)

    blocks = [f"File {state.source_name()}: {len(parsed.payments)} payment(s)."]
    for payment in parsed.payments:
        check = reconcile(payment)
        blocks.append(
            f"\n{_payment_header(payment)}\n"
            f"  Reconciliation: {'balances' if check.balanced else 'DOES NOT BALANCE'}"
            f" (BPR {_money(check.bpr_amount)} = claims "
            f"{_money(check.claims_paid_total)} - provider adjustments "
            f"{_money(check.provider_adjustment_total)})."
        )
    return "\n".join(blocks)


@mcp.tool()
def get_claims(trace_no: str) -> str:
    """List the claims on one payment, with every adjustment explained.

    Args:
        trace_no: The payment's TRN02 trace number, as shown by
            list_payments.

    Returns:
        The payment header, then one block per claim with its
        adjustments and remark codes, or a readable error.
    """
    try:
        parsed = state.current()
    except ValueError as exc:
        return str(exc)

    payment = parsed.payment_by_trace(trace_no)
    if payment is None:
        known = ", ".join(p.trace_number for p in parsed.payments) or "none"
        return f"No payment with trace number {trace_no!r}. Trace numbers in this file: {known}."

    if not payment.claims:
        return f"{_payment_header(payment)}\n  This payment has no claims."

    blocks = [_payment_header(payment)]
    for claim in payment.claims:
        blocks.append(_claim_line(claim))
        blocks.extend(_adjustment_lines(claim))
        remarks = list(claim.remark_codes) + [
            code for line in claim.service_lines for code in line.remark_codes
        ]
        if remarks:
            blocks.append(f"    Remark codes: {', '.join(remarks)}")
    return "\n".join(blocks)


def main() -> None:
    """Run the server over stdio, which is how MCP clients launch it.

    Logging goes to STDERR explicitly. Under stdio transport stdout IS
    the protocol channel, so a single print() or a stdout log handler
    corrupts the JSON-RPC stream and the client disconnects.
    """
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
