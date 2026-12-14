"""The one node that calls a language model.

It is given facts computed in Python and asked only to phrase them. The
next step is decided by app/explain.py, not here.
"""

import logging
from typing import Any

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from app.config import load_config
from app.explain import EXPLAIN_SYSTEM, claim_facts, format_explanations
from app.graph_state import AgentState

logger = logging.getLogger(__name__)


def _model(name: str | None = None) -> BaseChatModel:
    """Build a chat model, defaulting to MODEL in .env.

    init_chat_model takes "provider:model" directly, which is why MODEL is
    stored in that form. Switching to OpenAI is a one-line .env change:
    MODEL=openai:gpt-4o-mini.

    Args:
        name: A "provider:model" string to use instead of the configured
            one. The API passes the model the caller chose in the UI.

    Returns:
        A LangChain chat model.
    """
    return init_chat_model(name or load_config().model)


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
    model = _model(state.get("model"))
    explanations: dict[str, str] = {}
    for claim in flagged:
        reply = model.invoke([("system", EXPLAIN_SYSTEM), ("human", claim_facts(claim))])
        explanations[claim.claim_id] = reply_text(reply)
    logger.info("explained %d claim(s)", len(explanations))
    return {"explanations": explanations, "report": format_explanations(flagged, explanations)}
