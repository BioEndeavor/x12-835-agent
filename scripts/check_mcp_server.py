"""Smoke-test the MCP server over a real stdio connection.

Run this before blaming MCP Inspector. It starts the server exactly as a
client would, lists everything it advertises, and calls the tool whose
arithmetic must balance.

Usage:
    python -m scripts.check_mcp_server
"""

import asyncio
import logging
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

# Silences this client's own logging. The server runs as a child process and
# its stderr is inherited, so its INFO lines still appear above the report -
# which is useful: they prove the requests reached Python.
logging.disable(logging.CRITICAL)

SERVER_COMMAND = ".venv/bin/python"
SERVER_ARGS = ["-m", "mcp_server.server"]
BALANCE_CLAIM = "SPLIT1005"  # the split whose parts must sum exactly
# 10 tools from spec D plus load_text, the API's own channel into the server.
EXPECTED_TOOLS = 11
BALANCED = "add up to the unpaid amount exactly"


async def check() -> bool:
    """Connect, list, and call one tool whose output is verifiable.

    Returns:
        True if the server advertised its whole surface and the balance
        check passed.
    """
    params = StdioServerParameters(command=SERVER_COMMAND, args=SERVER_ARGS, cwd=".")
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        info = await session.initialize()
        print(f"connected: {info.serverInfo.name} {info.serverInfo.version}")

        tools = [t.name for t in (await session.list_tools()).tools]
        resources = [str(r.uri) for r in (await session.list_resources()).resources]
        templates = [
            r.uriTemplate for r in (await session.list_resource_templates()).resourceTemplates
        ]
        prompts = [p.name for p in (await session.list_prompts()).prompts]
        print(f"tools ({len(tools)}): {', '.join(tools)}")
        print(f"resources: {', '.join(resources)}")
        print(f"templates: {', '.join(templates)}")
        print(f"prompts: {', '.join(prompts)}")

        await session.call_tool("load_sample", {})
        result = await session.call_tool("trace_amount", {"claim_id": BALANCE_CLAIM})
        text = result.content[0].text
        balanced = BALANCED in text
        print(f"\ntrace_amount({BALANCE_CLAIM}) balances: {balanced}")
        if not balanced:
            print(text)
        return balanced and len(tools) == EXPECTED_TOOLS and len(prompts) == 1


def main() -> None:
    """Exit non-zero if the server is not fully reachable."""
    ok = asyncio.run(check())
    print("\nOK" if ok else "\nFAILED")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
