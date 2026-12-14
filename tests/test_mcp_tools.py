"""Step 11 tests: tools loaded from the MCP server instead of hard-coded.

Two kinds of test here. The conversion functions are tested offline with
hand-built MCP objects, because that is where the Step 11 logic lives. The
end-to-end tests actually start the server as a child process and talk to
it over stdio - slower, but they are the only thing that proves the agent
would really get ten usable tools.
"""

import asyncio
from typing import Any

import pytest
from mcp.types import CallToolResult, EmbeddedResource, TextContent, TextResourceContents
from pydantic import AnyUrl

from app.mcp_tools import mcp_tools, result_to_text, to_anthropic_tool

# --------------------------------------------------------------- helpers


def _text(body: str) -> TextContent:
    return TextContent(type="text", text=body)


def _result(blocks: list[Any], is_error: bool = False) -> CallToolResult:
    return CallToolResult(content=blocks, isError=is_error)


class _FakeTool:
    """The three fields to_anthropic_tool reads off an mcp.types.Tool."""

    def __init__(self, name: str, description: str | None, input_schema: dict[str, Any]) -> None:
        self.name = name
        self.description = description
        self.inputSchema = input_schema  # noqa: N815 - MCP sends camelCase


# ------------------------------------------------------- to_anthropic_tool


def test_to_anthropic_tool_renames_the_schema_key() -> None:
    """The wire's inputSchema becomes input_schema in the Python SDK."""
    schema = {"type": "object", "properties": {"claim_id": {"type": "string"}}}
    converted = to_anthropic_tool(_FakeTool("trace_amount", "Show where it went.", schema))
    assert converted == {
        "name": "trace_amount",
        "description": "Show where it went.",
        "input_schema": schema,
    }
    assert "inputSchema" not in converted


def test_to_anthropic_tool_survives_a_missing_description() -> None:
    """MCP makes description optional; the Anthropic SDK requires a string."""
    converted = to_anthropic_tool(_FakeTool("bare", None, {"type": "object"}))
    assert converted["description"] == ""


# ---------------------------------------------------------- result_to_text


def test_result_to_text_returns_the_text_and_no_error() -> None:
    text, is_error = result_to_text(_result([_text("Trace number 0136505588: 965.00")]))
    assert text == "Trace number 0136505588: 965.00"
    assert is_error is False


def test_result_to_text_joins_several_blocks() -> None:
    """MCP returns a list; the model needs one string."""
    text, _ = result_to_text(_result([_text("first"), _text("second")]))
    assert text == "first\nsecond"


def test_result_to_text_passes_the_servers_error_flag_through() -> None:
    """MCP's isError already means what Anthropic's is_error means."""
    _, is_error = result_to_text(_result([_text("No 835 file is loaded.")], is_error=True))
    assert is_error is True


def test_result_to_text_reports_content_it_cannot_read() -> None:
    """An image or resource would otherwise vanish silently."""
    resource = EmbeddedResource(
        type="resource",
        resource=TextResourceContents(uri=AnyUrl("cas-codes://reference"), text="..."),
    )
    text, is_error = result_to_text(_result([resource]))
    assert is_error is True
    # Either the block's own type ("resource") or its class name identifies it.
    assert "resource" in text.lower()


def test_result_to_text_reports_an_empty_result() -> None:
    text, is_error = result_to_text(_result([]))
    assert is_error is True
    assert text.strip()


# ------------------------------------------------- end to end, real server


@pytest.fixture(scope="module")
def live() -> Any:
    """Start the real server once and expose a sync way to use it.

    Module-scoped because starting a Python child process per test would
    dominate the runtime.
    """

    def call(coro_factory: Any) -> Any:
        async def main() -> Any:
            async with mcp_tools() as (tools, call_tool):
                return await coro_factory(tools, call_tool)

        return asyncio.run(main())

    return call


def test_the_agent_gets_every_tool_the_server_offers(live: Any) -> None:
    """Step 10 had 1 tool written by hand; Step 11 has all of them, free."""

    async def check(tools: list[dict[str, Any]], _: Any) -> list[dict[str, Any]]:
        return tools

    tools = live(check)
    assert len(tools) == 10
    names = {tool["name"] for tool in tools}
    assert {"find_claim", "trace_amount", "explain_code", "reconcile"} <= names


def test_every_loaded_tool_is_a_valid_anthropic_tool(live: Any) -> None:
    """A malformed schema is rejected by the API, not by us - so check here."""

    async def check(tools: list[dict[str, Any]], _: Any) -> list[dict[str, Any]]:
        return tools

    for tool in live(check):
        assert set(tool) == {"name", "description", "input_schema"}
        assert tool["description"], f"{tool['name']} has no description for the model to read"
        assert tool["input_schema"]["type"] == "object"


def test_calling_a_tool_returns_text_from_the_parsed_file(live: Any) -> None:
    async def check(_: Any, call_tool: Any) -> tuple[str, bool]:
        return await call_tool("find_claim", {"query": "LAB1003"})

    text, is_error = live(check)
    assert is_error is False
    assert "LAB1003" in text
    assert "DENIED" in text


def test_the_session_preloads_a_file_so_the_first_question_works(live: Any) -> None:
    """The server starts empty. Without the preload, tools answer 'no file'."""

    async def check(_: Any, call_tool: Any) -> tuple[str, bool]:
        return await call_tool("list_payments", {})

    text, is_error = live(check)
    assert is_error is False
    assert "no 835 file" not in text.lower()


def test_an_unknown_tool_comes_back_as_an_error_not_an_exception(live: Any) -> None:
    """The Step 10 rule still holds across the protocol boundary."""

    async def check(_: Any, call_tool: Any) -> tuple[str, bool]:
        return await call_tool("no_such_tool", {})

    text, is_error = live(check)
    assert is_error is True
    assert text.strip()


def test_the_x12_code_description_comes_from_the_server_not_the_model(live: Any) -> None:
    """The Step 10 agent had to recall CARC 197 from memory. Now it can look."""

    async def check(_: Any, call_tool: Any) -> tuple[str, bool]:
        return await call_tool("explain_code", {"code": "197"})

    text, is_error = live(check)
    assert is_error is False
    assert "Precertification" in text
