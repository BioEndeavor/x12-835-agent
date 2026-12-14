"""Q&A mode: answer a free question about the loaded file, from tools only.

SPEC F's rule for this node is absolute:

    Use tools only. Every number, name and date in the answer must come from
    a tool result. If the file doesn't contain it, say so.

Step 10 showed why that has to be enforced rather than hoped for. With one
hand-written tool, the agent explained a CARC code from model memory and
happened to be right. A Q&A mode that does the same thing to a dollar figure
is worse than useless in billing, because it is confidently wrong.

Two things enforce it here: the system prompt below, and the fact that the
node has no access to the parsed file at all - only to the MCP session. It
cannot read a number it did not ask a tool for.

The loop is the same shape as the custom agent's: send, check for tool
calls, run them, append, repeat. LangChain names the pieces differently
(reply.tool_calls instead of stop_reason == "tool_use") but the idea is
identical, which is the comparison SPEC J asks for.
"""

import logging
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool

from app.explain_node import reply_text
from app.graph_state import AgentState
from app.mcp_tools import langchain_mcp_tools

logger = logging.getLogger(__name__)

# Enough turns to look something up, follow it with a second lookup, and
# answer. Past that the model is going in circles and should stop.
MAX_TURNS = 8

NO_ANSWER = "I could not answer that from the file within the allowed number of lookups."

QA_SYSTEM = """You answer questions about a single X12 835 remittance file for a
medical billing clerk.

Rules you must follow:
- Every number, name, date, claim id and code meaning in your answer must come
  from a tool result in this conversation. Never state one from your own
  knowledge, even if you are confident it is right.
- If the tools do not contain the answer, say plainly that the file does not
  contain it. Do not guess and do not offer a general explanation instead.
- To explain what a code means, call the tool for it. Do not paraphrase from
  memory.
- To explain what a segment or element means, call the segment tool. Never
  work out an element's meaning from its position.
- Answer in two or three plain sentences. No jargon the clerk has not used.
"""


def tools_by_name(tools: list[BaseTool]) -> dict[str, BaseTool]:
    """Index the tools by the name the model will call them by.

    Args:
        tools: The tools loaded from the MCP server.

    Returns:
        A mapping of tool name to tool.
    """
    return {tool.name: tool for tool in tools}


async def run_tool_calls(reply: AIMessage, tools: list[BaseTool]) -> list[ToolMessage]:
    """Run every tool the model asked for and collect the results.

    A model can ask for several tools in one reply, and each one needs its own
    ToolMessage carrying the matching tool_call_id - the provider rejects the
    next request if any call is left unanswered. An unknown tool name must
    therefore come back as a ToolMessage too, not as a raise.

    Args:
        reply: The model's reply, carrying reply.tool_calls.
        tools: The tools available to it.

    Returns:
        One ToolMessage per tool call, in the order they were requested.
    """
    index = tools_by_name(tools)
    messages: list[ToolMessage] = []
    for call in reply.tool_calls:
        tool = index.get(call["name"])
        if tool is None:
            logger.warning("model asked for unknown tool %r", call["name"])
            messages.append(
                ToolMessage(
                    content=(
                        f"There is no tool called {call['name']!r}. Available: {sorted(index)}."
                    ),
                    tool_call_id=call["id"],
                    status="error",
                )
            )
            continue
        messages.append(await tool.ainvoke(call))
    return messages


async def answer_question(
    question: str,
    tools: list[BaseTool],
    model: Any,
    max_turns: int = MAX_TURNS,
) -> str:
    """Answer one question using only the given tools.

    Takes its tools and its model as arguments for the same reason the custom
    agent's loop does: a test can pass a fake model and fake tools and never
    start a server or spend a token.

    Args:
        question: The clerk's question.
        tools: Tools the model may call.
        model: A chat model that supports bind_tools.
        max_turns: How many model calls to allow before giving up.

    Returns:
        The model's final answer, or NO_ANSWER if it never stopped asking
        for tools.
    """
    bound = model.bind_tools(tools)
    messages: list[Any] = [SystemMessage(QA_SYSTEM), HumanMessage(question)]

    for turn in range(1, max_turns + 1):
        reply = await bound.ainvoke(messages)
        messages.append(reply)
        if not reply.tool_calls:
            logger.info("answered in %d turn(s)", turn)
            return reply_text(reply)
        logger.info("turn %d: calling %s", turn, [c["name"] for c in reply.tool_calls])
        messages.extend(await run_tool_calls(reply, tools))

    logger.warning("gave up after %d turns", max_turns)
    return NO_ANSWER


async def qa_node(state: AgentState) -> dict[str, str]:
    """Answer state["question"] against this caller's file.

    The file comes from state["text"] when the API put it there, so each
    caller's question is answered by a server process holding their own
    upload. With no text, the default sample is loaded, which is what the
    CLI and the tests want.

    This node is async because the MCP session is, which means a run that
    reaches it must use graph.ainvoke, not graph.invoke. Runs that go down
    the parse branch are unaffected.

    Args:
        state: Must contain "question". May contain "text" and "sample".

    Returns:
        {"answer": ...}, or {"error": ...} if the lookup failed outright.
    """
    from app.explain_node import _model

    question = state["question"]
    try:
        async with langchain_mcp_tools(text=state.get("text"), sample=state.get("sample")) as tools:
            answer = await answer_question(question, tools, _model(state.get("model")))
    except Exception as exc:  # The API needs a message, not a dead run.
        logger.exception("Q&A failed")
        return {"error": f"Could not answer that question: {exc}"}
    return {"answer": answer}
