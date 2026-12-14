"""Tools about the file and its payments: load, list, get, reconcile."""

import logging

from app.reconcile import reconcile
from app.samples import DEFAULT_SAMPLE, list_samples
from mcp_server import state
from mcp_server.app import mcp
from mcp_server.format import money, payment_header

logger = logging.getLogger(__name__)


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
def load_text(text: str, source: str = "uploaded file") -> str:
    """Load a raw 835 file supplied by the caller, not by the model.

    This is the API's channel into the server: FastAPI holds each session's
    uploaded text and passes it in here when it starts a server for that
    session. It is deliberately hidden from the model's tool list, because
    the model has no business choosing which file it is looking at, and
    because a whole 835 as a tool argument would be sent through the model
    for no reason.

    Args:
        text: The raw 835 contents.
        source: A label for error messages, e.g. the uploaded filename.

    Returns:
        A confirmation naming the source and how many payments it holds.
    """
    try:
        parsed = state.load_text(text, source)
    except ValueError as exc:
        return f"Could not load {source!r}: {exc}"
    return (
        f"Loaded {source}: {len(parsed.payments)} payment(s), "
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
            f"\n{payment_header(payment)}\n"
            f"  Reconciliation: {'balances' if check.balanced else 'DOES NOT BALANCE'}"
            f" (BPR {money(check.bpr_amount)} = claims "
            f"{money(check.claims_paid_total)} - provider adjustments "
            f"{money(check.provider_adjustment_total)})."
        )
    return "\n".join(blocks)


@mcp.tool()
def get_payment(trace_no: str) -> str:
    """Who paid, how much, by what method, and when, for one payment.

    Answers questions like "who paid?" and "when was it paid?".

    Args:
        trace_no: The payment's TRN02 trace number.

    Returns:
        Payer and payee with their addresses and identifiers, the
        amount, the payment method and the payment date, plus any
        provider-level adjustments. States plainly when the file does
        not contain a value rather than leaving it blank.
    """
    payment = state.payment_or_none(trace_no)
    if isinstance(payment, str):
        return payment

    payer, payee = payment.payer, payment.payee
    lines = [
        payment_header(payment),
        f"  Amount paid (BPR02): {money(payment.amount)}",
        f"  Payment method (BPR04): {payment.payment_method or 'not stated in file'}",
        f"  Payment date: {payment.payment_date or 'NOT PRESENT in this file'}",
        f"  Credit/debit (BPR03): {payment.credit_debit or 'not stated in file'}",
    ]
    if payer:
        where = ", ".join(x for x in (payer.city, payer.state, payer.postal_code) if x)
        lines.append(f"  Payer (N1*PR): {payer.name}" + (f" - {where}" if where else ""))
    else:
        lines.append("  Payer: not named in this file")
    if payee:
        ident = f" (id {payee.identifier})" if payee.identifier else ""
        lines.append(f"  Payee (N1*PE): {payee.name}{ident}")
    else:
        lines.append("  Payee: not named in this file")

    if payment.provider_adjustments:
        lines.append("  Provider-level adjustments (PLB):")
        for adjustment in payment.provider_adjustments:
            against = f" against claim {adjustment.reference_id}" if adjustment.reference_id else ""
            lines.append(f"    {adjustment.reason_code} {money(adjustment.amount)}{against}")
    else:
        lines.append("  Provider-level adjustments (PLB): none")
    return "\n".join(lines)


@mcp.tool(name="reconcile")
def reconcile_payment(trace_no: str) -> str:
    """Check that a payment's money adds up: BPR02 == claims paid - PLB.

    Use this to answer "does this payment balance?". A mismatch means
    either the payer's file is wrong or the file is incomplete.

    Args:
        trace_no: The payment's TRN02 trace number.

    Returns:
        Every figure in the check, and the verdict.
    """
    payment = state.payment_or_none(trace_no)
    if isinstance(payment, str):
        return payment

    check = reconcile(payment)
    return (
        f"{check.describe()}\n"
        f"  BPR02 (payer says paid):      {money(check.bpr_amount)}\n"
        f"  Sum of claim payments (CLP04): {money(check.claims_paid_total)}\n"
        f"  Sum of provider adjustments:   {money(check.provider_adjustment_total)}\n"
        f"  Expected (claims - PLB):       {money(check.expected_amount)}\n"
        f"  Difference:                    {money(check.difference)}"
    )
