"""Tests for Q&A mode.

None of these start a server or spend a token: answer_question takes its
model and its tools as arguments, so a fake of each is enough. The two live
tests at the bottom are marked so they can be deselected.

route_entry is Joash's to write. Its tests fail until he does.
"""

import asyncio
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool

from app import qa
from app.graph_nodes import route_entry
from app.graph_state import PARSE, QA


@tool
def fake_trace_amount(claim_id: str) -> str:
    """Trace where the unpaid money on a claim went."""
    return f"{claim_id}: 290.00 unpaid, CO-45 200.00 + PR-2 60.00 + CO-97 30.00"


@tool
def fake_explain_code(code: str) -> str:
    """Explain what a CARC code means."""
    return f"{code}: Precertification/authorization/notification/pre-treatment absent."


FAKE_TOOLS = [fake_trace_amount, fake_explain_code]


class ScriptedModel:
    """Returns a prepared list of replies, one per call."""

    def __init__(self, replies: list[AIMessage]) -> None:
        """Hold the replies to hand out in order."""
        self.replies = list(replies)
        self.seen: list[Any] = []
        self.bound_tools: Any = None

    def bind_tools(self, tools: Any) -> "ScriptedModel":
        """Record the tools and return self, as a real bound model would."""
        self.bound_tools = tools
        return self

    async def ainvoke(self, messages: Any) -> AIMessage:
        """Record the conversation so far and return the next scripted reply."""
        self.seen.append(list(messages))
        return self.replies.pop(0)


def _call(name: str, args: dict[str, Any], call_id: str = "c1") -> dict[str, Any]:
    """Build a tool call in LangChain's shape."""
    return {"name": name, "args": args, "id": call_id, "type": "tool_call"}


def _answer(question: str, replies: list[AIMessage], **kwargs: Any) -> str:
    """Run answer_question against a scripted model."""
    model = ScriptedModel(replies)
    return asyncio.run(qa.answer_question(question, FAKE_TOOLS, model, **kwargs))


# --- the loop -------------------------------------------------------------


def test_an_answer_with_no_tool_calls_is_returned_straight_away() -> None:
    """A model that answers without a lookup ends the loop on turn one."""
    assert _answer("who paid?", [AIMessage("Payer ABC paid.")]) == "Payer ABC paid."


def test_a_tool_call_is_run_and_the_result_goes_back_to_the_model() -> None:
    """The loop runs the tool, appends the result, and asks again."""
    model = ScriptedModel(
        [
            AIMessage("", tool_calls=[_call("fake_trace_amount", {"claim_id": "SPLIT1005"})]),
            AIMessage("200.00 was a contractual write-off."),
        ]
    )
    answer = asyncio.run(qa.answer_question("where did the 290 go?", FAKE_TOOLS, model))
    assert answer == "200.00 was a contractual write-off."
    # The second request must carry the tool result back.
    second = model.seen[1]
    assert any(isinstance(m, ToolMessage) and "CO-45 200.00" in m.content for m in second)


def test_the_system_prompt_forbids_unsourced_facts() -> None:
    """SPEC F's rule has to be in the prompt, not just in the docstring."""
    # Collapse wrapping, so the test guards the requirement rather than the
    # line breaks - the Step 11 lesson about asserting implementations.
    lowered = " ".join(qa.QA_SYSTEM.lower().split())
    assert "must come from a tool result" in lowered
    assert "do not guess" in lowered
    assert "the file does not contain it" in lowered


def test_the_tools_are_bound_to_the_model() -> None:
    """A model with no tools bound cannot call any."""
    model = ScriptedModel([AIMessage("done")])
    asyncio.run(qa.answer_question("q", FAKE_TOOLS, model))
    assert model.bound_tools == FAKE_TOOLS


def test_several_tool_calls_in_one_reply_all_get_answered() -> None:
    """Every tool_call id must come back, or the next request is rejected."""
    reply = AIMessage(
        "",
        tool_calls=[
            _call("fake_trace_amount", {"claim_id": "LAB1003"}, "a"),
            _call("fake_explain_code", {"code": "197"}, "b"),
        ],
    )
    results = asyncio.run(qa.run_tool_calls(reply, FAKE_TOOLS))
    assert [m.tool_call_id for m in results] == ["a", "b"]


def test_an_unknown_tool_name_comes_back_as_an_error_message_not_a_raise() -> None:
    """The model must be told what went wrong so it can pick another tool."""
    reply = AIMessage("", tool_calls=[_call("no_such_tool", {}, "z")])
    results = asyncio.run(qa.run_tool_calls(reply, FAKE_TOOLS))
    assert len(results) == 1
    assert results[0].status == "error"
    assert "no_such_tool" in results[0].content
    assert "fake_trace_amount" in results[0].content


def test_the_loop_gives_up_rather_than_looping_for_ever() -> None:
    """A model that only ever asks for tools must not spin."""
    endless = [
        AIMessage("", tool_calls=[_call("fake_explain_code", {"code": "45"}, f"c{i}")])
        for i in range(5)
    ]
    assert _answer("q", endless, max_turns=3) == qa.NO_ANSWER


def test_giving_up_does_not_exhaust_the_scripted_replies() -> None:
    """max_turns must be the thing that stops it, not running out of input."""
    model = ScriptedModel(
        [
            AIMessage("", tool_calls=[_call("fake_explain_code", {"code": "45"}, f"c{i}")])
            for i in range(5)
        ]
    )
    asyncio.run(qa.answer_question("q", FAKE_TOOLS, model, max_turns=2))
    assert len(model.seen) == 2


def test_tools_by_name_indexes_every_tool() -> None:
    """The index is how a tool call finds its function."""
    index = qa.tools_by_name(FAKE_TOOLS)
    assert set(index) == {"fake_trace_amount", "fake_explain_code"}


# --- route_entry: TODO(joash) ---------------------------------------------


def test_route_entry_sends_a_question_to_qa() -> None:
    """A caller who asked something wants an answer, not a full report."""
    assert route_entry({"question": "who paid?"}) == QA


def test_route_entry_sends_a_sample_to_parse() -> None:
    """No question means the full pipeline."""
    assert route_entry({"sample": "sample_03_mixed.835"}) == PARSE


def test_route_entry_sends_raw_text_to_parse() -> None:
    """An upload goes down the pipeline too."""
    assert route_entry({"text": "ISA*..."}) == PARSE


def test_route_entry_treats_an_empty_question_as_no_question() -> None:
    """An empty form field must not start a Q&A run with nothing to ask."""
    assert route_entry({"question": "", "sample": "sample_03_mixed.835"}) == PARSE


def test_route_entry_prefers_the_question_when_both_are_present() -> None:
    """Asking about an uploaded file is one question, not a second analysis."""
    assert route_entry({"question": "who paid?", "sample": "sample_03_mixed.835"}) == QA
