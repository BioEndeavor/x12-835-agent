"""MCP server entry point for 835 remittance files (spec D).

Uses MCP Python SDK 1.x: `from mcp.server.fastmcp import FastMCP`.
NOT mcp 2.x - langchain-mcp-adapters 0.3.2 requires mcp<2, and both
agents (Steps 11 and 13) load their tools from this server.

This module only wires things together. The FastMCP instance lives in
app.py; importing the tool and resource modules is what registers them,
which is why those imports look unused and carry a noqa.

TOOLS       load_sample, list_sample_files, list_payments, get_payment,
            reconcile, get_claims, find_claim, trace_amount,
            explain_code, explain_segment
RESOURCES   cas-codes://reference, x12-segments://reference,
            remittance://{trace_no}
PROMPT      explain_remittance

Run it:
    python -m mcp_server.server

Inspect it (clickable UI, no model and no tokens needed):
    npx @modelcontextprotocol/inspector .venv/bin/python -m mcp_server.server
"""

import logging
import sys

from mcp_server import resources, tools_claims, tools_file, tools_reference  # noqa: F401
from mcp_server.app import mcp

logger = logging.getLogger(__name__)

__all__ = ["main", "mcp"]


def main() -> None:
    """Run the server over stdio, which is how MCP clients launch it.

    Logging goes to STDERR explicitly. Under stdio transport stdout IS
    the protocol channel, so a single print() or a stdout log handler
    corrupts the JSON-RPC stream and the client disconnects.
    """
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
