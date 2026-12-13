"""The FastMCP instance, alone in its own module.

Tool modules import `mcp` from here and register themselves with it,
then server.py imports those modules. Keeping the instance separate is
what stops server.py and the tool modules importing each other.
"""

from mcp.server.fastmcp import FastMCP

mcp = FastMCP(
    "x12-835-agent",
    instructions=(
        "Tools for reading an X12 835 remittance advice. Load a file first "
        "with load_sample, then use list_payments to see the payments and "
        "get_claims to see the claims on one of them. find_claim looks a "
        "claim up by id or patient name; trace_amount shows where every "
        "unpaid dollar on a claim went. Every amount these tools report "
        "comes from the file itself: never state a figure that a tool has "
        "not given you, and if the file does not contain something, say so."
    ),
)
