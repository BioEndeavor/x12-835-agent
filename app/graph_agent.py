"""The LangGraph agent. Step 12 builds the first two nodes: parse and analyse.

SPEC F's full flow is:

    parse -> analyse -> needs_review? -> human_review -> explain
          -> draft_appeal -> END

Steps 12 to 15 add it a piece at a time. Neither node here calls a model:
parsing and flagging are deterministic Python, so the same file always gives
the same answer, which is what makes the Step 18 evals scoreable.

Verified against the installed langgraph==1.3.3: StateGraph, add_node,
add_edge, compile, START, END.
"""

import logging
from decimal import Decimal
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.analysis import FlaggedClaim, flag_claims, needs_review
from app.config import load_config
from app.models import File
from app.parser import parse
from app.samples import DEFAULT_SAMPLE, read_sample

logger = logging.getLogger(__name__)

PARSE = "parse"
ANALYSE = "analyse"


class AgentState(TypedDict, total=False):
    """What flows between the nodes.

    total=False because each node fills in its own part: the caller supplies
    only the input keys, and later steps add explanations and appeal drafts.

    Attributes:
        text: The raw 835 to analyse. Supplied by the caller.
        sample: A bundled sample filename to read instead of text.
        parsed: What parse produced.
        flagged: What analyse produced.
        needs_review: Whether a human must sign off (Step 14 acts on it).
        error: A readable message if parsing failed. Set instead of raising,
            because a graph node that raises kills the whole run.
    """

    text: str
    sample: str
    parsed: File
    flagged: tuple[FlaggedClaim, ...]
    needs_review: bool
    error: str


def parse_node(state: AgentState) -> dict[str, Any]:
    """Read the 835 into dataclasses.

    Args:
        state: Needs either "text" or "sample".

    Returns:
        {"parsed": File}, or {"error": message} if the file is not valid 835.
        A node returns only the keys it changes; LangGraph merges them.
    """
    text = state.get("text") or read_sample(state.get("sample") or DEFAULT_SAMPLE)
    try:
        parsed = parse(text)
    except ValueError as exc:
        # Bad input is an outcome to report, not a crash: the API in Step 16
        # has to turn this into a 400, not a 500.
        logger.warning("parse failed: %s", exc)
        return {"error": str(exc)}
    logger.info("parsed %d payment(s)", len(parsed.payments))
    return {"parsed": parsed}


def analyse_node(state: AgentState) -> dict[str, Any]:
    """Flag the claims that need attention and decide if a human must see them.

    Args:
        state: Needs "parsed", unless parse already failed.

    Returns:
        {"flagged": ..., "needs_review": ...}, or nothing to add if parsing
        failed - the error is already in the state.
    """
    parsed = state.get("parsed")
    if parsed is None:
        return {}
    flagged = flag_claims(parsed)
    threshold = Decimal(str(load_config().review_threshold))
    review = needs_review(flagged, threshold)
    logger.info("flagged %d claim(s), needs_review=%s", len(flagged), review)
    return {"flagged": flagged, "needs_review": review}


def build_graph() -> Any:
    """Wire the nodes into a graph and compile it.

    Returns:
        A compiled graph. Call .invoke({"sample": "..."}) on it.
    """
    builder = StateGraph(AgentState)
    builder.add_node(PARSE, parse_node)
    builder.add_node(ANALYSE, analyse_node)
    builder.add_edge(START, PARSE)
    builder.add_edge(PARSE, ANALYSE)
    builder.add_edge(ANALYSE, END)
    return builder.compile()
