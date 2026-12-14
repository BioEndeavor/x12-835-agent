"""The one hard-coded tool the Step 10 custom agent can call.

Step 10 writes this schema by hand on purpose, so the shape an Anthropic
tool definition takes is visible: a name, a description the model reads to
decide whether to call it, and a JSON Schema for the arguments. Step 11
replaces all of this with tools loaded from the MCP server.

The description matters as much as the code: it is the only thing the model
has when choosing between tools.
"""

import logging
from typing import Any

from anthropic.types import ToolParam

from app.models import Claim, File
from app.samples import DEFAULT_SAMPLE, load_sample

logger = logging.getLogger(__name__)

FIND_CLAIM = "find_claim"

FIND_CLAIM_TOOL: ToolParam = {
    "name": FIND_CLAIM,
    "description": (
        "Look up a claim in the loaded 835 remittance file by its claim id "
        "(for example LAB1003) or by the patient's name (for example Wilson). "
        "Returns whether the claim was paid, partially paid or denied, the "
        "billed and paid amounts, and every adjustment with its reason code. "
        "Use this whenever a question names a claim or a patient."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "A claim id or part of a patient's name.",
            }
        },
        "required": ["query"],
    },
}

TOOLS: list[ToolParam] = [FIND_CLAIM_TOOL]


def _describe(claim: Claim, trace_number: str) -> str:
    """Render one claim as text for the model to read."""
    lines = [
        f"Claim {claim.claim_id} on payment {trace_number}:",
        f"  Patient: {claim.patient_name or 'not named in file'}",
        f"  Status: {'DENIED' if claim.is_denied else 'paid or partially paid'}",
        f"  Billed {claim.charge_amount:.2f}, paid {claim.paid_amount:.2f}, "
        f"unpaid {claim.unpaid_amount:.2f}",
    ]
    for adjustment in claim.all_adjustments:
        lines.append(
            f"  {adjustment.group_code}-{adjustment.reason_code} "
            f"{adjustment.amount:.2f} ({adjustment.level} level)"
        )
    return "\n".join(lines)


def find_claim(query: str, parsed: File | None = None) -> str:
    """Find claims whose id or patient name contains the query.

    Args:
        query: A claim id or part of a patient's name. Case insensitive.
        parsed: An already-parsed file. Defaults to the bundled sample, so
            the Step 10 demo runs with no setup.

    Returns:
        A description of every matching claim, or a message naming the
        claim ids that do exist when nothing matches. Never raises: the
        caller is a language model, which can act on a sentence but not
        on a traceback.
    """
    file = parsed if parsed is not None else load_sample(DEFAULT_SAMPLE)
    needle = query.strip().lower()
    matches = [
        (payment.trace_number, claim)
        for payment in file.payments
        for claim in payment.claims
        if needle in claim.claim_id.lower()
        or (claim.patient_name and needle in claim.patient_name.lower())
    ]
    if not matches:
        known = ", ".join(c.claim_id for p in file.payments for c in p.claims)
        return f"No claim matches {query!r}. Claim ids in this file: {known}."
    return "\n\n".join(_describe(claim, trace) for trace, claim in matches)


def run_tool(name: str, tool_input: dict[str, Any]) -> tuple[str, bool]:
    """Run the tool the model asked for and report the outcome.

    This is the dispatch step of the agent loop: the model names a tool,
    and this turns that name plus its arguments into text to send back.

    Args:
        name: The tool name from the model's tool_use block.
        tool_input: The arguments from that block, already decoded.

    Returns:
        A pair of (text to return to the model, is_error). is_error marks
        a tool_result as failed so the model can try something else rather
        than treating the message as a finding.

    Note:
        An unknown tool name, or missing arguments, must come back as an
        error string - never an exception. A raised exception ends the
        loop; an error string lets the model recover on the next turn.
    """
    if name != FIND_CLAIM:
        return f"Unknown tool {name!r}. This agent only has the {FIND_CLAIM} tool.", True
    query = tool_input.get("query")
    if not isinstance(query, str):
        return (
            f"Tool {name!r} requires a string 'query' argument: "
            "a claim id or part of a patient's name.",
            True,
        )
    try:
        return find_claim(query), False
    except Exception as e:
        logger.exception("Error running find_claim tool")
        return f"Error running tool {name!r}: {e}", True
