"""The deterministic nodes: parse and analyse, plus the routers.

No model is called here. Routers return the NAME of the next node, which is
how a conditional edge decides where to go.
"""

import logging
from decimal import Decimal
from typing import Any

from langgraph.graph import END

from app.analysis import flag_claims, needs_review
from app.config import load_config
from app.graph_state import (
    ANALYSE,
    EXPLAIN,
    HUMAN_REVIEW,
    PARSE,
    QA,
    AgentState,
)
from app.parser import parse
from app.samples import DEFAULT_SAMPLE, read_sample

logger = logging.getLogger(__name__)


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


def route_after_parse(state: AgentState) -> str:
    """Choose what runs after parse: carry on, or stop.

    This is a conditional edge. Step 12 ran analyse unconditionally and had
    analyse check for a missing "parsed"; saying it in the graph instead
    means the path is visible in the diagram rather than buried in a node.

    Args:
        state: The state after parse.

    Returns:
        ANALYSE if parsing produced a file, END if it set an error.
    """
    if "parsed" in state:
        return ANALYSE
    else:
        return END


def route_after_analyse(state: AgentState) -> str:
    """Choose whether a person has to see this before anything is explained.

    Args:
        state: The state after analyse.

    Returns:
        HUMAN_REVIEW if state["needs_review"] is true, otherwise EXPLAIN.
    """
    return HUMAN_REVIEW if state.get("needs_review") else EXPLAIN
    raise NotImplementedError


def route_after_review(state: AgentState) -> str:
    """Carry on only if the human approved.

    Args:
        state: The state after human_review.

    Returns:
        EXPLAIN if approved, END if not. A rejection stops the run rather
        than explaining work nobody authorised.
    """
    return EXPLAIN if state.get("approved") else END


def route_entry(state: AgentState) -> str:
    """Choose which branch of the graph this run belongs to.

    The graph has two entry points. A caller who supplies a question wants one
    answer about the file and nothing else - no analysis, no review, no
    report. A caller who supplies text or a sample wants the full pipeline.
    Deciding here rather than in a node means both paths show up in the
    diagram.

    Args:
        state: The state the caller supplied.

    Returns:
        QA if state has a non-empty "question", otherwise PARSE.
    """
    return QA if state.get("question") else PARSE
