"""Turn flagged claims into a plain-English reason and a next step.

The division of labour here is the whole point of the design:

    the NEXT STEP is decided in Python  - it is consequential and must be
                                          identical every run, and SPEC I
                                          scores it as a label
    the WORDING is written by the model - it only phrases facts it is given,
                                          and never calculates anything

So a wrong explanation is a wording problem; it can never be a wrong number.
"""

from app.analysis import (
    ACTIONABLE,  # noqa: F401 - used by next_step
    DENIED,
    FlaggedClaim,
)
from app.cas_codes import reason_code

# The four actions SPEC F allows.
BILL_PATIENT = "bill patient"
CORRECT_AND_RESUBMIT = "correct and resubmit"
APPEAL = "appeal"
WRITE_OFF = "write off"

# PRODUCT DECISION, NOT AN X12 RULE, AND NOT VERIFIED BY ANYONE QUALIFIED.
# x12.org publishes what each CARC means; it never says what to do about it,
# and we found no source that does. This grouping was proposed by Claude from
# the code descriptions alone and approved by Joash on 2026-12-14, who decided
# 197 (precertification absent) belongs under appeal rather than resubmit.
# Neither of us works in medical billing. A billing lead must review this
# before anyone acts on it, and the four sets are kept here, separate from the
# logic, so that review is a one-line change.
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


def next_step(claim: FlaggedClaim) -> str:
    """Decide the single action a clerk should take on a claim.

    The rules, in order:
      1. Denied: look the CARC up in the tables above. RESUBMIT_CODES means
         CORRECT_AND_RESUBMIT, APPEAL_CODES means APPEAL, anything else
         (including WRITE_OFF_CODES and unknown codes) means WRITE_OFF.
      2. Not denied, but the patient owes something: BILL_PATIENT.
      3. Not denied, no patient share, but an actionable code: APPEAL.
      4. Anything else: WRITE_OFF.

    Args:
        claim: A flagged claim from analyse.

    Returns:
        One of BILL_PATIENT, CORRECT_AND_RESUBMIT, APPEAL or WRITE_OFF.
    """
    codes = set(claim.carc_codes)
    if DENIED in claim.flags:
        if codes & RESUBMIT_CODES:
            return CORRECT_AND_RESUBMIT
        if codes & APPEAL_CODES:
            return APPEAL
        return WRITE_OFF
    if claim.patient_responsibility > 0:
        return BILL_PATIENT
    if claim.flags and ACTIONABLE in claim.flags:
        return APPEAL
    return WRITE_OFF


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
    for display, bare in zip(claim.reason_codes, claim.carc_codes, strict=True):
        described = reason_code(bare)
        text = described.description if described else "not in our code table"
        lines.append(f"  {display}: {text}")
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
            out.append(f"    NEXT STEP: {next_step(claim)}")
        out.append("")
    return "\n".join(out).rstrip()
