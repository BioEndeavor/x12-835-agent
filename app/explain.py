"""Turn flagged claims into a plain-English reason and a next step.

The division of labour here is the whole point of the design:

    the NEXT STEP is decided in Python  - it is consequential and must be
                                          identical every run, and SPEC I
                                          scores it as a label
    the WORDING is written by the model - it only phrases facts it is given,
                                          and never calculates anything

So a wrong explanation is a wording problem; it can never be a wrong number.
"""

from dataclasses import dataclass
from decimal import Decimal

from app.analysis import (
    ACTIONABLE,  # noqa: F401 - used by next_step
    DENIED,
    FlaggedClaim,
)
from app.cas_codes import reason_code

# The four actions SPEC F allows, plus one.
BILL_PATIENT = "bill patient"
CORRECT_AND_RESUBMIT = "correct and resubmit"
APPEAL = "appeal"
WRITE_OFF = "write off"
# QUERY_PAYER is not in SPEC F. It exists because a payer-initiated
# reduction (group PI) or an unexplained other adjustment (OA) is neither
# agreed to nor formally appealable on its face: somebody has to ask the
# payer what it was. Collapsing those into "write off" loses money quietly.
QUERY_PAYER = "query payer"

# Group codes, from app/cas_tables.py. The group code says WHO absorbs the
# money; the CARC says what went wrong. They are different decisions.
PR_GROUP = "PR"
CO_GROUP = "CO"
PI_GROUP = "PI"
OA_GROUP = "OA"

# Which action wins when one claim produces several. The patient balance
# outranks a write-off because it is the only collectable part; a
# resubmission outranks everything because it is cheap and fast.
HEADLINE_ORDER = (CORRECT_AND_RESUBMIT, BILL_PATIENT, APPEAL, QUERY_PAYER, WRITE_OFF)

# These groupings are a product decision, not an X12 rule. x12.org publishes
# what each CARC means but never what to do about it, because X12 standardises
# the message, not the business process - the right action depends on the
# provider's contract with the payer. So the mapping is kept here, separate
# from the logic, where a billing team can change it in one line.
#
#   resubmit  - the SUBMISSION is wrong or incomplete; fix it and send again
#   appeal    - the payer made a COVERAGE decision; argue it with records
#   write off - not winnable: coverage ended, deadline passed, or bundled
RESUBMIT_CODES = frozenset({"16", "18", "22", "109"})
APPEAL_CODES = frozenset({"50", "96", "197", "204"})
WRITE_OFF_CODES = frozenset({"27", "29", "97"})

EXPLAIN_SYSTEM = (
    "You write one or two sentences for a medical billing clerk who does not "
    "read X12, explaining why a claim was not paid in full. You are given the "
    "facts; use only those. Never state a dollar amount, claim id, patient "
    "name or code that is not in the facts, and never calculate anything. Do "
    "not recommend an action - the next step is decided separately and shown "
    "beside your sentence. CO means the payer contract writes the amount off "
    "and it must never be billed to the patient; PR is the patient's share. "
    "Plain English, no jargon, no bullet points."
)


@dataclass(frozen=True)
class Action:
    """One thing a clerk should do, and how much money it is about.

    A claim often needs more than one: part written off, part billed to the
    patient, part worth questioning. Returning a single string loses the rest.

    Attributes:
        action: One of the five actions above.
        amount: The money this action covers.
        codes: The adjustments it came from, as "CO-45" display strings.
    """

    action: str
    amount: Decimal
    codes: tuple[str, ...]


def action_for(group_code: str, carc: str) -> str:
    """Decide what to do about ONE adjustment.

    Order matters and encodes two separate questions. The group code says who
    absorbs the money; the CARC says whether there is anything to argue about.
    A payer-initiated reduction gives you standing to argue, but a CARC in
    WRITE_OFF_CODES means there is no case to make - an expired filing
    deadline is lost however unilateral the reduction was.

    Args:
        group_code: CAS01 - CO, PR, PI or OA.
        carc: The reason code, e.g. "45".

    Returns:
        One of the five actions.
    """
    if group_code == PR_GROUP:
        return BILL_PATIENT
    if carc in RESUBMIT_CODES:
        return CORRECT_AND_RESUBMIT
    if carc in WRITE_OFF_CODES:
        return WRITE_OFF
    if carc in APPEAL_CODES:
        return APPEAL
    if group_code in (PI_GROUP, OA_GROUP):
        return QUERY_PAYER
    return WRITE_OFF


def next_steps(claim: FlaggedClaim) -> tuple[Action, ...]:
    """Work out every action a claim needs, with the money each covers.

    Adjustments that call for the same action are summed, so a claim with two
    separate contractual write-offs reports one write-off, not two.

    Args:
        claim: A flagged claim from analyse.

    Returns:
        One Action per distinct action, in HEADLINE_ORDER. A flagged claim
        with no adjustments at all returns a single write-off for the unpaid
        amount: it was flagged for a reason, and silence is not an answer.
    """
    totals: dict[str, Decimal] = {}
    codes: dict[str, list[str]] = {}
    for adj in claim.adjustments:
        action = action_for(adj.group_code, adj.reason_code)
        totals[action] = totals.get(action, Decimal("0")) + adj.amount
        codes.setdefault(action, []).append(f"{adj.group_code}-{adj.reason_code}")

    if not totals:
        return (Action(WRITE_OFF, claim.unpaid_amount, ()),)

    return tuple(
        Action(action, totals[action], tuple(codes[action]))
        for action in HEADLINE_ORDER
        if action in totals
    )


def next_step(claim: FlaggedClaim) -> str:
    """Name the single action a clerk should start with.

    The headline, for a table cell that has room for one word. The full
    picture is next_steps(); this is the first of them, by HEADLINE_ORDER.

    Args:
        claim: A flagged claim from analyse.

    Returns:
        One of the five actions.
    """
    return next_steps(claim)[0].action


def claim_facts(claim: FlaggedClaim) -> str:
    """Write the facts about one claim for the model to phrase.

    Every figure the model is allowed to use appears here, and the code
    descriptions are the verbatim x12.org text, so the model never has to
    recall what a CARC means.

    Args:
        claim: A flagged claim from analyse.

    Returns:
        A short labelled block of facts. No instructions, no opinions.
    """
    lines = [
        f"Claim {claim.claim_id} on payment {claim.trace_number}",
        f"Patient: {claim.patient_name or 'not named in the file'}",
        f"Billed {claim.charge_amount:.2f}, paid {claim.paid_amount:.2f}, "
        f"unpaid {claim.unpaid_amount:.2f}",
        f"Status: {'denied' if DENIED in claim.flags else 'paid in part'}",
        f"The patient owes {claim.patient_responsibility:.2f}",
        "Adjustments:",
    ]
    for adj in claim.adjustments:
        described = reason_code(adj.reason_code)
        text = described.description if described else "not in our code table"
        lines.append(f"  {adj.group_code}-{adj.reason_code} {adj.amount:.2f}: {text}")
    if not claim.adjustments:
        lines.append("  none in the file")
    return "\n".join(lines)


def group_by_payment(flagged: tuple[FlaggedClaim, ...]) -> dict[str, list[FlaggedClaim]]:
    """Group flagged claims by the payment they arrived on.

    SPEC F asks for explanations grouped per payment, because a clerk works
    one remittance at a time.

    Args:
        flagged: The claims analyse flagged, in file order.

    Returns:
        Trace number -> its flagged claims, keeping file order within each.
    """
    grouped: dict[str, list[FlaggedClaim]] = {}
    for claim in flagged:
        grouped.setdefault(claim.trace_number, []).append(claim)
    return grouped


def format_explanations(flagged: tuple[FlaggedClaim, ...], explanations: dict[str, str]) -> str:
    """Render the finished explanations as text a person can read.

    Args:
        flagged: The flagged claims.
        explanations: Claim id -> the model's sentence.

    Returns:
        One block per payment, one entry per claim.
    """
    out: list[str] = []
    for trace, claims in group_by_payment(flagged).items():
        out.append(f"Payment {trace}:")
        for claim in claims:
            out.append(f"  {claim.claim_id} ({claim.unpaid_amount:.2f} unpaid)")
            out.append(f"    {explanations.get(claim.claim_id, 'no explanation generated')}")
            for action in next_steps(claim):
                codes = f" ({', '.join(action.codes)})" if action.codes else ""
                out.append(f"    NEXT STEP: {action.action} {action.amount:.2f}{codes}")
        out.append("")
    return "\n".join(out).rstrip()
