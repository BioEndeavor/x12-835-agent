"""The graph's state and its nodes. One function per step, state in, dict out.

Kept apart from the wiring in app/graph_agent.py so a node can be tested by
calling it with a plain dict - no graph to compile, no edges to satisfy.

Verified against installed langgraph==1.3.3 and langchain==1.6.0.
"""

import logging
from decimal import Decimal
from typing import Any, TypedDict

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langgraph.graph import END  # noqa: F401 - returned by route_after_parse

from app.analysis import FlaggedClaim, flag_claims, needs_review
from app.config import load_config
from app.explain import EXPLAIN_SYSTEM, claim_facts, format_explanations
from app.models import File
from app.parser import parse
from app.samples import DEFAULT_SAMPLE, read_sample

logger = logging.getLogger(__name__)

PARSE = "parse"
ANALYSE = "analyse"
EXPLAIN = "explain"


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
        explanations: Claim id -> the model's one-sentence reason.
        report: The finished text, grouped per payment, with next steps.
        error: A readable message if parsing failed. Set instead of raising,
            because a graph node that raises kills the whole run.
    """

    text: str
    sample: str
    parsed: File
    flagged: tuple[FlaggedClaim, ...]
    needs_review: bool
    explanations: dict[str, str]
    report: str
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


def _model() -> BaseChatModel:
    """Build the chat model named by MODEL in .env.

    init_chat_model takes "provider:model" directly, which is why MODEL is
    stored in that form. Switching to OpenAI is a one-line .env change:
    MODEL=openai:gpt-4o-mini.

    Returns:
        A LangChain chat model.
    """
    return init_chat_model(load_config().model)


def reply_text(reply: Any) -> str:
    """Pull the plain text out of a chat model's reply.

    content is a string for some models and a LIST of blocks for others -
    a reasoning model returns a "thinking" block alongside the "text" one,
    and str() on that list leaks a base64 signature into the report. The
    same shape problem as MCP's CallToolResult.content.

    Args:
        reply: A LangChain AIMessage.

    Returns:
        The text blocks joined and stripped, or a readable message if the
        reply carried no text at all.
    """
    content = reply.content
    if isinstance(content, str):
        return content.strip()
    parts = [
        block["text"]
        for block in content
        if isinstance(block, dict) and block.get("type") == "text"
    ]
    if not parts:
        kinds = sorted({str(b.get("type")) for b in content if isinstance(b, dict)})
        return f"The model returned no text, only: {', '.join(kinds) or 'nothing'}."
    return "\n".join(parts).strip()


def explain_node(state: AgentState) -> dict[str, Any]:
    """Ask the model to phrase why each flagged claim was not paid in full.

    One call per claim, so each explanation maps to exactly one claim id and
    nothing has to be parsed back out of a combined answer.

    Args:
        state: Needs "flagged".

    Returns:
        {"explanations": {claim_id: sentence}, "report": text}.
    """
    flagged = state.get("flagged") or ()
    if not flagged:
        return {"explanations": {}, "report": "No claims need attention."}
    model = _model()
    explanations: dict[str, str] = {}
    for claim in flagged:
        reply = model.invoke([("system", EXPLAIN_SYSTEM), ("human", claim_facts(claim))])
        explanations[claim.claim_id] = reply_text(reply)
    logger.info("explained %d claim(s)", len(explanations))
    return {"explanations": explanations, "report": format_explanations(flagged, explanations)}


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
