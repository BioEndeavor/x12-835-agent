"""Load the agent's tools from the MCP server instead of hard-coding them.

Step 10 wrote one tool definition by hand. This module asks the running
MCP server what it offers and converts the answer into the shape the
Anthropic SDK wants, so the agent gains all ten tools with no duplicated
schema anywhere.

The conversion is almost nothing, which is the point: MCP's tool shape and
Anthropic's are the same three fields. Verified against the installed
mcp==1.30.0 (mcp.types.Tool, mcp.types.CallToolResult).

The session is deliberately long-lived. The server keeps the parsed 835 in
module state, so a fresh process per call would lose whatever load_sample
did - the exact failure the MCP Inspector's CLI mode shows.
"""

import logging
import sys
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from anthropic.types import ToolParam
from langchain_core.tools import BaseTool
from langchain_mcp_adapters.tools import load_mcp_tools
from mcp import ClientSession, StdioServerParameters, stdio_client
from mcp.types import CallToolResult, TextContent  # noqa: F401 - TextContent is for result_to_text

from app.config import PROJECT_ROOT
from app.custom_agent import ToolCaller

logger = logging.getLogger(__name__)

# The server is started as a child process over stdio. Using the venv's own
# interpreter keeps the child on the same pinned packages as the parent.
SERVER_COMMAND = sys.executable
SERVER_ARGS = ["-m", "mcp_server.server"]

LOAD_SAMPLE = "load_sample"
LOAD_TEXT = "load_text"

# Tools the API drives itself and the model must never see. Which file is
# being looked at is the session's business, not the model's.
CLIENT_ONLY_TOOLS = frozenset({LOAD_TEXT})


def to_anthropic_tool(tool: Any) -> ToolParam:
    """Convert one MCP tool definition into an Anthropic tool definition.

    The only real difference is the key name: MCP sends camelCase over the
    wire, the Python SDK expects snake_case.

    Args:
        tool: An mcp.types.Tool from session.list_tools().

    Returns:
        The same tool in Anthropic's ToolParam shape: exactly the keys
        "name", "description" and "input_schema", and nothing else.

    Note:
        tool.description is Optional on the MCP side but the Anthropic SDK
        wants a string, so None has to become something.
    """
    for key in ("name", "description", "inputSchema"):
        if not hasattr(tool, key):
            raise ValueError(f"tool is missing {key!r}: {tool}")
    return {
        "name": tool.name,
        "description": tool.description or "",
        "input_schema": tool.inputSchema,  # noqa: N815 - MCP sends camelCase
    }


def result_to_text(result: CallToolResult) -> tuple[str, bool]:
    """Flatten an MCP tool result into the pair the agent loop needs.

    MCP returns a list of content blocks, which may include images or
    embedded resources. Our server returns text only, so anything else is
    reported rather than silently dropped.

    Args:
        result: What session.call_tool() returned.

    Returns:
        A pair of (text for the model, is_error). MCP's own isError flag is
        passed straight through: it already means what Anthropic's means.

    Note:
        result.content is a LIST of blocks. Only TextContent blocks have a
        .text attribute - an ImageContent or EmbeddedResource does not, so
        filter on the type rather than assuming. If nothing readable is
        left, say what was there instead and mark it an error: silently
        returning "" would have the model answer from an empty tool result.
    """
    text_blocks = [block.text for block in result.content if block.type == "text"]
    if not text_blocks:
        types = [block.type for block in result.content]
        return f"Tool returned no text blocks, only {types}.", True
    return "\n".join(text_blocks), result.isError


def make_caller(session: ClientSession) -> ToolCaller:
    """Wrap a session as the one-call interface the agent loop expects.

    Args:
        session: An initialised MCP client session.

    Returns:
        An async function matching custom_agent.ToolCaller. This is all
        that replaced Step 10's hand-written run_tool dispatch: the session
        already knows which function each tool name belongs to.
    """

    async def call_tool(name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        return result_to_text(await session.call_tool(name, arguments))

    return call_tool


@asynccontextmanager
async def mcp_tools(
    text: str | None = None,
    source: str = "uploaded file",
    preload: bool = True,
) -> AsyncGenerator[tuple[list[ToolParam], ToolCaller]]:
    """Start the MCP server and yield its tools plus a way to call them.

    Args:
        text: A caller's raw 835, loaded over the client-only load_text tool.
            This is how the API gives the custom agent one session's file.
        source: A label for that text in error messages.
        preload: With no text, call load_sample once on connect. The server
            starts with no file, so without this the model must spend a turn
            loading one before it can answer anything.

    Yields:
        A pair of (tools in Anthropic format, an async tool caller).
    """
    params = StdioServerParameters(command=SERVER_COMMAND, args=SERVER_ARGS, cwd=str(PROJECT_ROOT))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            listed = await session.list_tools()
            tools = [
                to_anthropic_tool(tool)
                for tool in listed.tools
                if tool.name not in CLIENT_ONLY_TOOLS
            ]
            logger.info("loaded %d tools from the MCP server", len(tools))
            if text is not None:
                await session.call_tool(LOAD_TEXT, {"text": text, "source": source})
            elif preload:
                await session.call_tool(LOAD_SAMPLE, {})
            yield tools, make_caller(session)


@asynccontextmanager
async def langchain_mcp_tools(
    text: str | None = None,
    source: str = "uploaded file",
    sample: str | None = None,
) -> AsyncGenerator[list[BaseTool]]:
    """Start an MCP server holding one caller's file and yield its tools.

    The same server and the same session as mcp_tools() above; only the tool
    shape differs. The custom agent wants Anthropic ToolParams, while the
    graph wants LangChain BaseTools so they can be bound to any provider's
    model. load_mcp_tools does that conversion, verified against the
    installed langchain-mcp-adapters==0.3.2.

    ISOLATION. The server keeps its parsed file in module state, so this
    starts a server process per caller and loads that caller's file into it.
    Two sessions therefore cannot see each other's data, because they do not
    share a process - which is how stdio MCP is designed to work. The cost is
    one process spawn per call.

    Args:
        text: A caller's raw 835, loaded over the client-only load_text tool.
        source: A label for that text in error messages.
        sample: A bundled sample to load instead. Ignored if text is given.
            With neither, the default sample is loaded, which is what the CLI
            and the tests want.

    Yields:
        The server's tools as LangChain BaseTools, ready for bind_tools, with
        the client-only tools removed.
    """
    params = StdioServerParameters(command=SERVER_COMMAND, args=SERVER_ARGS, cwd=str(PROJECT_ROOT))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            if text is not None:
                await session.call_tool(LOAD_TEXT, {"text": text, "source": source})
            else:
                await session.call_tool(LOAD_SAMPLE, {"name": sample} if sample else {})
            tools = [t for t in await load_mcp_tools(session) if t.name not in CLIENT_ONLY_TOOLS]
            logger.info("loaded %d LangChain tools from the MCP server", len(tools))
            yield tools
