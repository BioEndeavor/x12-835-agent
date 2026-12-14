"""Step 10 tests: the hard-coded tool and the raw-SDK agent loop.

No test calls the Anthropic API. The loop is exercised with a fake client
that returns canned Message objects, so the tests are free, offline and
deterministic - and they still prove the loop's contract: tool_use blocks
go back verbatim, every one gets a result, and the loop terminates.
"""

import asyncio
from typing import Any

import pytest
from anthropic.types import Message, TextBlock, ToolUseBlock

from app import custom_agent
from app.agent_tools import FIND_CLAIM, FIND_CLAIM_TOOL, TOOLS, find_claim, run_tool
from app.config import split_model_id

# ------------------------------------------------------------ tool schema


def test_the_agent_has_exactly_one_hard_coded_tool() -> None:
    """Step 10 is deliberately one tool; Step 11 loads them from MCP."""
    assert len(TOOLS) == 1
    assert TOOLS[0]["name"] == FIND_CLAIM


def test_tool_schema_has_the_three_fields_the_api_requires() -> None:
    assert set(FIND_CLAIM_TOOL) >= {"name", "description", "input_schema"}
    schema = FIND_CLAIM_TOOL["input_schema"]
    assert schema["type"] == "object"
    assert "query" in schema["properties"]
    assert schema["required"] == ["query"]


def test_tool_description_tells_the_model_when_to_use_it() -> None:
    """The description is the only thing the model has when choosing."""
    description = FIND_CLAIM_TOOL["description"].lower()
    assert "claim id" in description
    assert "patient" in description


# ------------------------------------------------------------- find_claim


def test_find_claim_by_id() -> None:
    out = find_claim("LAB1003")
    assert "LAB1003" in out
    assert "DENIED" in out
    assert "CO-197" in out


def test_find_claim_by_patient_name_is_case_insensitive() -> None:
    assert "LAB1003" in find_claim("wilson")


def test_find_claim_reports_amounts_from_the_file() -> None:
    out = find_claim("SPLIT1005")
    assert "Billed 500.00" in out
    assert "paid 210.00" in out
    assert "unpaid 290.00" in out


def test_find_claim_with_no_match_lists_the_real_claim_ids() -> None:
    out = find_claim("NOBODY")
    assert "No claim matches" in out
    assert "PAID1001" in out


# -------------------------------------------------------------- the loop


def _message(stop_reason: str, content: list[Any]) -> Message:
    """Build a Message the way the API would return one."""
    return Message(
        id="msg_test",
        model="claude-haiku-5-5",
        role="assistant",
        type="message",
        content=content,
        stop_reason=stop_reason,
        usage={"input_tokens": 1, "output_tokens": 1},
    )


class FakeMessages:
    """Replays a scripted list of Messages and records what it was sent."""

    def __init__(self, replies: list[Message]) -> None:
        """Store the replies to hand out, newest call last."""
        self.replies = replies
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Message:
        """Record the request and return the next scripted reply.

        Async because the loop now awaits it: the MCP client is async, so
        the agent is too.
        """
        self.calls.append(kwargs)
        return self.replies[len(self.calls) - 1]


class FakeClient:
    """Stands in for anthropic.AsyncAnthropic."""

    def __init__(self, replies: list[Message]) -> None:
        """Expose a .messages attribute like the real client does."""
        self.messages = FakeMessages(replies)


@pytest.fixture
def fake_anthropic(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Replace the SDK client with one we script, and require a key."""

    def install(replies: list[Message]) -> FakeClient:
        client = FakeClient(replies)
        monkeypatch.setattr(custom_agent, "AsyncAnthropic", lambda **_: client)
        monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
        return client

    return install


async def _local_caller(name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
    """Call Step 10's hand-written dispatch, as the MCP session would."""
    return run_tool(name, arguments)


def _run(question: str, **kwargs: Any) -> str:
    """Drive the async loop from a sync test.

    CLAUDE.md pins the packages, so there is no pytest-asyncio. asyncio.run
    inside a sync test is the same trick Step 8 used for list_tools.
    """
    return asyncio.run(custom_agent.run_agent(question, TOOLS, _local_caller, **kwargs))


def test_loop_stops_when_stop_reason_is_not_tool_use(fake_anthropic: Any) -> None:
    client = fake_anthropic([_message("end_turn", [TextBlock(type="text", text="Paid in full.")])])
    assert _run("who paid?") == "Paid in full."
    assert len(client.messages.calls) == 1


def test_loop_runs_the_tool_then_answers(fake_anthropic: Any) -> None:
    """The whole point of the loop: tool_use, result, final answer."""
    tool_use = ToolUseBlock(
        id="toolu_1", type="tool_use", name=FIND_CLAIM, input={"query": "LAB1003"}
    )
    client = fake_anthropic(
        [
            _message("tool_use", [tool_use]),
            _message("end_turn", [TextBlock(type="text", text="It was denied, CO-197.")]),
        ]
    )
    answer = _run("why was LAB1003 denied?")
    assert answer == "It was denied, CO-197."
    assert len(client.messages.calls) == 2

    # The second request must carry the assistant turn and the result.
    sent = client.messages.calls[1]["messages"]
    assert sent[1]["role"] == "assistant"
    result_block = sent[2]["content"][0]
    assert result_block["type"] == "tool_result"
    assert result_block["tool_use_id"] == "toolu_1"
    assert "LAB1003" in result_block["content"]
    assert result_block["is_error"] is False


def test_loop_gives_up_rather_than_spinning_forever(fake_anthropic: Any) -> None:
    """A model that only ever calls tools must not loop without end."""
    tool_use = ToolUseBlock(id="t", type="tool_use", name=FIND_CLAIM, input={"query": "x"})
    client = fake_anthropic([_message("tool_use", [tool_use]) for _ in range(3)])
    answer = _run("loop forever", max_turns=3)
    assert "Gave up after 3 turns" in answer
    assert len(client.messages.calls) == 3


def test_run_agent_refuses_without_an_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(custom_agent, "load_config", lambda: _keyless_config())
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        _run("anything")


def _keyless_config() -> Any:
    from app.config import load_config

    config = load_config()
    return type(config)(
        anthropic_api_key=None,
        openai_api_key=None,
        model=config.model,
        review_threshold=config.review_threshold,
        samples_dir=config.samples_dir,
    )


# =============================================================================
# YOUR TURN (joash). Two functions, both raising NotImplementedError:
#   1. split_model_id()  in app/config.py
#   2. run_tool()        in app/agent_tools.py
# The tests below fail until you write them.
# =============================================================================


def test_split_model_id_splits_provider_from_name() -> None:
    assert split_model_id("anthropic:claude-haiku-5-5") == ("anthropic", "claude-haiku-5-5")
    assert split_model_id("openai:gpt-5") == ("openai", "gpt-5")


def test_split_model_id_defaults_the_provider_when_there_is_no_prefix() -> None:
    assert split_model_id("claude-haiku-5-5") == ("anthropic", "claude-haiku-5-5")


def test_split_model_id_tolerates_surrounding_whitespace() -> None:
    assert split_model_id("  anthropic:claude-haiku-5-5  ") == (
        "anthropic",
        "claude-haiku-5-5",
    )


@pytest.mark.parametrize("bad", ["", "   ", "anthropic:", ":claude-haiku-5-5", ":"])
def test_split_model_id_rejects_a_blank_half(bad: str) -> None:
    """Failing here beats failing inside the API call with a vague 404."""
    with pytest.raises(ValueError):
        split_model_id(bad)


def test_run_tool_runs_find_claim_and_reports_success() -> None:
    output, is_error = run_tool(FIND_CLAIM, {"query": "LAB1003"})
    assert is_error is False
    assert "LAB1003" in output


def test_run_tool_reports_an_unknown_tool_without_raising() -> None:
    """Valid arguments must not smuggle an unknown name past the dispatch.

    The query is deliberately a real claim id: with an empty input this
    test passed even when run_tool ignored `name` entirely and always
    called find_claim, because the missing-argument guard caught it
    instead. Only a valid query reaches the dispatch check.
    """
    output, is_error = run_tool("no_such_tool", {"query": "LAB1003"})
    assert is_error is True
    assert "no_such_tool" in output


def test_run_tool_reports_a_missing_argument_without_raising() -> None:
    """A model can omit a required field. That must not kill the loop."""
    output, is_error = run_tool(FIND_CLAIM, {})
    assert is_error is True
    assert output.strip()
