"""The human-in-the-loop gate.

interrupt() pauses the graph and a checkpointer holds the state until a
person answers. Verified against the LangGraph interrupts doc and the
installed langgraph==1.3.3 on 2026-12-14:

  - interrupt(value) raises; its argument is surfaced on __interrupt__
  - the graph resumes with Command(resume=x), and interrupt() returns x
  - resume must reuse the same thread_id
  - THE NODE RESTARTS FROM ITS FIRST LINE on resume, so nothing before the
    interrupt may have a side effect
  - never wrap interrupt() in a broad try/except: it would swallow the pause
"""

import logging
from typing import Any

from langgraph.types import interrupt

from app.analysis import DENIED
from app.config import load_config
from app.explain import next_step, next_steps
from app.graph_state import AgentState

logger = logging.getLogger(__name__)


def review_request(state: AgentState) -> dict[str, Any]:
    """Describe what the human is being asked to approve.

    The paused graph returns only the interrupt payload, not the state, so
    everything the reviewer needs has to be in here. Pure and side-effect
    free: the node restarts from its beginning on resume, so this runs again
    every time (verified from the LangGraph interrupts doc, 2026-12-14).

    Args:
        state: Needs "flagged".

    Returns:
        A JSON-serialisable summary. interrupt() requires that - no
        dataclasses, no Decimals.
    """
    flagged = state.get("flagged") or ()
    return {
        "question": "Approve the suggested next steps for these claims?",
        "threshold": float(load_config().review_threshold),
        "claims": [
            {
                "claim_id": claim.claim_id,
                "patient": claim.patient_name,
                "unpaid": f"{claim.unpaid_amount:.2f}",
                "flags": list(claim.flags),
                "codes": list(claim.reason_codes),
                "suggested_next_step": next_step(claim),
                "suggested_next_steps": [
                    {"action": a.action, "amount": f"{a.amount:.2f}", "codes": list(a.codes)}
                    for a in next_steps(claim)
                ],
            }
            for claim in flagged
            if DENIED in claim.flags or claim.unpaid_amount > load_config().review_threshold
        ],
    }


def read_decision(resume_value: Any) -> tuple[bool, str]:
    """Turn whatever the reviewer sent back into (approved, note).

    The value comes from Command(resume=...), i.e. from an HTTP request in
    Step 16, so it cannot be trusted to have a shape. Accepts a bare bool or
    a dict with "approved" and an optional "note".

    Args:
        resume_value: Whatever was passed to Command(resume=...).

    Returns:
        A pair of (approved, note). Anything unrecognised counts as NOT
        approved, with a note saying so - failing closed, because the whole
        point of the gate is that silence must not mean yes.
    """
    if resume_value is True:
        return True, ""
    if resume_value is False:
        return False, "rejected by the reviewer"
    if isinstance(resume_value, dict) and isinstance(resume_value.get("approved"), bool):
        return resume_value["approved"], str(resume_value.get("note") or "")
    return False, f"could not read the decision {resume_value!r}; treated as a rejection"
    raise NotImplementedError


def human_review_node(state: AgentState) -> dict[str, Any]:
    """Pause the graph until a person approves or rejects.

    interrupt() raises, so this function does not return normally the first
    time. On resume the node runs again from the top and interrupt() returns
    the value from Command(resume=...).

    Args:
        state: Needs "flagged".

    Returns:
        {"approved": bool, "review_note": str} once a decision arrives.
    """
    # Never wrap interrupt() in try/except: it is implemented by raising, so
    # a broad except would swallow the pause and the graph would run on.
    decision = interrupt(review_request(state))
    approved, note = read_decision(decision)
    logger.info("human review: approved=%s", approved)
    return {"approved": approved, "review_note": note}
