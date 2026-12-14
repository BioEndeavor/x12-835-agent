"""A tool-use agent written with the raw Anthropic SDK and a while loop.

No agent framework. The whole pattern is here and fits on one screen:

    send the conversation to the model
    while the model says stop_reason == "tool_use":
        run the tools it asked for
        append the results as a user message
        send the conversation again
    the model's final text is the answer

Every step is printed, because the point of this module is to be read.
That is the one place CLAUDE.md allows print() instead of logging.
"""

import sys
from typing import Any

from anthropic import Anthropic
from anthropic.types import Message, MessageParam

from app.agent_tools import TOOLS, run_tool
from app.config import load_config, split_model_id

MAX_TOKENS = 1024
MAX_TURNS = 6  # a runaway loop costs money; stop and say so instead
TOOL_USE = "tool_use"

SYSTEM_PROMPT = (
    "You answer questions about an X12 835 healthcare remittance advice for a "
    "medical billing clerk who does not read X12. Use the tools: every claim "
    "id, name and dollar amount in your answer must come from a tool result. "
    "If a tool does not give you something, say the file does not contain it "
    "rather than estimating. Group codes decide who pays: CO is written off "
    "under the payer contract and must never be billed to the patient, PR is "
    "the patient's share. Answer in two or three sentences."
)


def _show(label: str, body: str = "") -> None:
    """Print one labelled step of the loop."""
    print(f"\n--- {label} ---")
    if body:
        print(body)


def _handle_tool_use(message: Message) -> list[dict[str, Any]]:
    """Run every tool the model asked for in this message.

    Args:
        message: The assistant message whose stop_reason was "tool_use".

    Returns:
        One tool_result block per tool_use block, in the same order. The
        API rejects a reply that omits any of them.
    """
    results: list[dict[str, Any]] = []
    for block in message.content:
        if block.type != TOOL_USE:
            continue
        _show(f"tool call: {block.name}", f"input: {block.input}")
        output, is_error = run_tool(block.name, dict(block.input))
        _show("tool result" + (" (ERROR)" if is_error else ""), output)
        results.append(
            {
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": output,
                "is_error": is_error,
            }
        )
    return results


def _final_text(message: Message) -> str:
    """Join the text blocks of a message into one string."""
    return "\n".join(block.text for block in message.content if block.type == "text")


def run_agent(question: str, max_turns: int = MAX_TURNS) -> str:
    """Answer a question about the remittance, calling tools as needed.

    Args:
        question: A plain-English question, e.g. "why was LAB1003 denied?".
        max_turns: How many times the model may be called before giving up.

    Returns:
        The model's final answer.

    Raises:
        ValueError: If ANTHROPIC_API_KEY is not set.
    """
    config = load_config()
    if not config.anthropic_api_key:
        raise ValueError("ANTHROPIC_API_KEY is not set; put it in .env")
    _, model_name = split_model_id(config.model)

    client = Anthropic(api_key=config.anthropic_api_key)
    messages: list[MessageParam] = [{"role": "user", "content": question}]
    _show("question", question)
    _show("model", model_name)

    for turn in range(1, max_turns + 1):
        message = client.messages.create(
            model=model_name,
            max_tokens=MAX_TOKENS,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            messages=messages,
        )
        _show(f"turn {turn}: stop_reason = {message.stop_reason}")

        if message.stop_reason != TOOL_USE:
            answer = _final_text(message)
            _show("answer", answer)
            return answer

        # The assistant's tool_use blocks must go back verbatim, then the
        # results, or the next request is rejected as an incomplete turn.
        messages.append({"role": "assistant", "content": message.content})
        messages.append({"role": "user", "content": _handle_tool_use(message)})

    return f"Gave up after {max_turns} turns without a final answer."


def main() -> None:
    """Run one question from the command line, or the demo question."""
    question = " ".join(sys.argv[1:]) or "Why was LAB1003 denied, and who owes the money?"
    run_agent(question)


if __name__ == "__main__":
    main()
