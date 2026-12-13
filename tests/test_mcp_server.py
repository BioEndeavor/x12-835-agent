"""Step 8 tests: the MCP server's tools.

The tool functions are plain Python, so they are tested directly. Two
tests confirm they are actually registered with FastMCP, which is what
a client sees.

list_tools() is async, but we do not add pytest-asyncio: the package
list in CLAUDE.md is pinned deliberately, so asyncio.run() is used
inside ordinary sync tests instead.
"""

import asyncio

import pytest

from mcp_server import state
from mcp_server.server import mcp
from mcp_server.tools_claims import get_claims
from mcp_server.tools_file import list_payments, list_sample_files, load_sample

TRACE = "0136505588"  # sample_03_mixed.835's only payment


@pytest.fixture(autouse=True)
def _clean_state() -> None:
    """No test may depend on another having loaded a file."""
    state.reset()


def test_tools_are_registered_with_fastmcp() -> None:
    """A tool the server does not advertise cannot be called by a client."""
    names = {tool.name for tool in asyncio.run(mcp.list_tools())}
    assert {"load_sample", "list_sample_files", "list_payments", "get_claims"} <= names


def test_every_tool_has_a_description() -> None:
    """The description is the model's only guide to when to call a tool."""
    for tool in asyncio.run(mcp.list_tools()):
        assert tool.description, f"{tool.name} has no description"


def test_tools_report_clearly_when_nothing_is_loaded() -> None:
    """An unloaded server must explain itself, not raise."""
    assert "No 835 file is loaded" in list_payments()
    assert "No 835 file is loaded" in get_claims(TRACE)


def test_load_sample_then_list_payments() -> None:
    """The normal path: load, then read."""
    assert "Loaded sample_03_mixed.835" in load_sample()
    out = list_payments()
    assert TRACE in out
    assert "965.00" in out
    assert "SAMPLE MUTUAL" in out
    assert "balances" in out


def test_load_sample_rejects_an_unknown_name_readably() -> None:
    """Tools return readable errors (coding standards), never tracebacks."""
    out = load_sample("nope.835")
    assert "Could not load" in out
    assert "sample_03_mixed.835" in out  # tells the model what IS available


def test_list_sample_files() -> None:
    out = list_sample_files()
    assert "sample_01_basic.835" in out
    assert "sample_03_mixed.835" in out


def test_get_claims_explains_every_adjustment() -> None:
    """Each adjustment must carry its code meaning, not just the number."""
    load_sample()
    out = get_claims(TRACE)
    assert "LAB1003: DENIED" in out
    assert "CO-197" in out
    assert "Precertification" in out  # description from cas_tables
    assert "ACTIONABLE" in out
    assert "Patient Responsibility" in out  # group code meaning
    assert "N130" in out  # remark code


def test_get_claims_states_amounts_for_every_claim() -> None:
    """Spec F: every number in an answer must come from a tool result."""
    load_sample()
    out = get_claims(TRACE)
    for claim_id in ("PAID1001", "COINS1002", "LAB1003", "UNDER1004", "SPLIT1005"):
        assert claim_id in out
    assert "Billed 500.00, paid 0.00, unpaid 500.00" in out  # the denial


def test_get_claims_with_a_wrong_trace_number_lists_the_real_ones() -> None:
    """A dead end must point the model somewhere useful."""
    load_sample()
    out = get_claims("NOPE")
    assert "No payment with trace number" in out
    assert TRACE in out


def test_amounts_are_always_two_decimal_places() -> None:
    """Consistent formatting: 0 and 0.00 must not both appear."""
    load_sample()
    out = get_claims(TRACE)
    assert "unpaid 0.00" in out  # not "unpaid 0"
    assert "paid 200.00" in out


def test_state_is_shared_between_tools() -> None:
    """load_sample must affect what the other tools see."""
    assert "No 835 file is loaded" in list_payments()
    load_sample("sample_02_multi_payment.835")
    assert "2 payment(s)" in list_payments()
    assert state.source_name() == "sample_02_multi_payment.835"
