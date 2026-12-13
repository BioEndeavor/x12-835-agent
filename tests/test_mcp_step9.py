"""Step 9 tests: the remaining tools, the resources and the prompt."""

import asyncio
from decimal import Decimal

import pytest

from app.samples import list_samples
from app.samples import load_sample as parse_sample
from mcp_server import state
from mcp_server.resources import (
    cas_codes_reference,
    explain_remittance,
    remittance,
    segments_reference,
)
from mcp_server.server import mcp
from mcp_server.tools_claims import find_claim, get_claims, trace_amount
from mcp_server.tools_file import (
    get_payment,
    list_payments,
    load_sample,
    reconcile_payment,
)
from mcp_server.tools_reference import explain_code, explain_segment

TRACE = "0136505588"
BALANCED = "add up to the unpaid amount exactly"


@pytest.fixture(autouse=True)
def _clean_state() -> None:
    state.reset()


# --------------------------------------------------------- registration


def test_all_spec_d_tools_are_registered() -> None:
    """Spec D names these tools; a client can only call what is advertised."""
    names = {tool.name for tool in asyncio.run(mcp.list_tools())}
    assert {
        "list_payments",
        "get_claims",
        "explain_code",
        "explain_segment",
        "reconcile",
        "get_payment",
        "find_claim",
        "trace_amount",
    } <= names


def test_all_spec_d_resources_and_the_prompt_are_registered() -> None:
    """Two fixed resources, one templated, and one prompt."""
    uris = {str(r.uri) for r in asyncio.run(mcp.list_resources())}
    assert {"cas-codes://reference", "x12-segments://reference"} <= uris
    templates = {r.uriTemplate for r in asyncio.run(mcp.list_resource_templates())}
    assert "remittance://{trace_no}" in templates
    prompts = {p.name for p in asyncio.run(mcp.list_prompts())}
    assert "explain_remittance" in prompts


# --------------------------------------------------------- trace_amount


def test_trace_amount_parts_add_up_exactly() -> None:
    """Spec D: the parts must add up exactly to the unpaid amount."""
    load_sample()
    out = trace_amount("SPLIT1005")
    assert "UNPAID:          290.00" in out
    assert "200.00  CO-45" in out
    assert "60.00  PR-2" in out
    assert "30.00  CO-97" in out
    assert "290.00  total of the parts" in out
    assert "add up to the unpaid amount exactly" in out


def test_trace_amount_separates_the_patient_share() -> None:
    """Spec D asks for patient responsibility separately.

    Only the PR group is the patient's; CO is written off and must not
    be billed to them.
    """
    load_sample()
    out = trace_amount("SPLIT1005")
    assert "the PATIENT owes 60.00" in out
    assert "remaining 230.00 is not billable to the patient" in out


def test_trace_amount_reports_a_clp05_disagreement() -> None:
    """x12sdk leaves CLP05 empty even when PR adjustments exist.

    The tool must surface that rather than silently trusting either
    number, because a real payer file should have them agree.
    """
    load_sample()
    assert "CLP05 in the file says 0.00" in trace_amount("SPLIT1005")


def test_trace_amount_arithmetic_matches_the_parsed_file() -> None:
    """Cross-check the tool's figures against the parser, not a literal."""
    load_sample()
    claims = {c.claim_id: c for c in parse_sample().payments[0].claims}
    claim = claims["SPLIT1005"]
    assert claim.unpaid_amount == Decimal("290.00")
    assert sum((a.amount for a in claim.all_adjustments), Decimal("0")) == Decimal("290.00")
    assert f"{claim.unpaid_amount:.2f}" in trace_amount("SPLIT1005")


def test_trace_amount_on_a_fully_paid_claim() -> None:
    """Nothing unpaid means nothing to explain, not an error."""
    load_sample()
    out = trace_amount("PAID1001")
    assert "UNPAID:          0.00" in out
    assert "no CAS adjustments" in out


def test_trace_amount_with_an_unknown_claim_lists_the_real_ones() -> None:
    load_sample()
    out = trace_amount("NOPE")
    assert "No claim with id" in out
    assert "SPLIT1005" in out


# ----------------------------------------------------------- find_claim


def test_find_claim_by_id() -> None:
    """SPEC F's example: "why was LAB1003 denied?"."""
    load_sample()
    out = find_claim("LAB1003")
    assert "LAB1003: DENIED" in out
    assert "CO-197" in out
    assert TRACE in out


def test_find_claim_by_patient_name_case_insensitively() -> None:
    load_sample()
    out = find_claim("wilson")
    assert "LAB1003" in out
    assert "JOHN WILSON" in out


def test_find_claim_with_no_match_lists_what_exists() -> None:
    load_sample()
    out = find_claim("NOBODY")
    assert "No claim matches" in out
    assert "PAID1001" in out


# ---------------------------------------------------------- get_payment


def test_get_payment_answers_who_when_and_how() -> None:
    """SPEC F: "who paid?" and "when was it paid?"."""
    load_sample()
    out = get_payment(TRACE)
    assert "SAMPLE MUTUAL" in out
    assert "RIVERSIDE CLINIC" in out
    assert "965.00" in out
    assert "20261130" in out
    assert "CHK" in out
    assert "L6" in out  # the PLB


def test_get_payment_says_when_a_value_is_absent() -> None:
    """A missing payment date must be stated, never left blank or guessed."""
    load_sample("sample_01_basic.835")
    trace = parse_sample("sample_01_basic.835").payments[0].trace_number
    assert "NOT PRESENT in this file" in get_payment(trace)


# ------------------------------------------------------------ reconcile


def test_reconcile_tool_shows_every_figure() -> None:
    load_sample()
    out = reconcile_payment(TRACE)
    assert "balances" in out
    assert "965.00" in out
    assert "Difference:" in out


# ---------------------------------------------------------- explain_code


def test_explain_code_for_a_reason_code() -> None:
    out = explain_code("197")
    assert "Precertification" in out
    assert "ACTIONABLE" in out


def test_explain_code_for_a_group_code() -> None:
    out = explain_code("PR")
    assert "Patient Responsibility" in out
    assert "valid in X12 005010" in out


def test_explain_code_flags_cr_as_discontinued() -> None:
    """The CR trap: present, describable, but not valid in 005010."""
    out = explain_code("CR")
    assert "Corrections and Reversal" in out
    assert "DISCONTINUED" in out


def test_explain_code_refuses_to_guess() -> None:
    """An unknown code must say so and point at the source."""
    out = explain_code("31")
    assert "not in our reference table" in out
    assert "x12.org" in out
    assert "do not guess" in out


def test_explain_code_needs_no_loaded_file() -> None:
    """Reference tools answer from the tables, so they always work."""
    assert "Precertification" in explain_code("197")


# ------------------------------------------------------- explain_segment


def test_explain_segment_labels_elements() -> None:
    out = explain_segment("CAS*CO*197*500.00")
    assert "CAS01 = 'CO'" in out
    assert "Adjustment Group Code" in out
    assert "Monetary Amount 1" in out


def test_explain_segment_reports_bad_input_readably() -> None:
    assert "Could not read that segment" in explain_segment("   ")


# ------------------------------------------------------------- resources


def test_cas_codes_resource_lists_the_tables() -> None:
    out = cas_codes_reference()
    assert "x12.org" in out
    assert "Patient Responsibility" in out
    assert "DISCONTINUED GROUP CODES" in out
    assert "197" in out
    assert "do not guess" in out


def test_segments_resource_covers_every_segment() -> None:
    out = segments_reference()
    assert "005010X221A1" in out
    for segment_id in ("ISA", "BPR", "CLP", "CAS", "PLB", "SE"):
        assert f"{segment_id} - " in out
    assert "CAS19  Quantity 6" in out  # the sixth adjustment slot


def test_remittance_resource_renders_a_payment() -> None:
    load_sample()
    out = remittance(TRACE)
    assert TRACE in out
    assert "balances" in out
    assert "LAB1003" in out


def test_remittance_resource_handles_an_unknown_trace() -> None:
    load_sample()
    assert "No payment with trace number" in remittance("NOPE")


# ---------------------------------------------------------------- prompt


def test_prompt_states_the_no_invented_numbers_rule() -> None:
    """The prompt is where spec F's rule reaches the model."""
    out = explain_remittance()
    assert "must come from a tool result" in out
    assert "explain_segment" in out
    assert "bill the patient" in out
    assert "every payment" in out


def test_prompt_narrows_to_one_payment_when_given_a_trace() -> None:
    assert f"payment {TRACE}" in explain_remittance(TRACE)


# ============================================================================
# These two were left as stubs for joash and written by Claude on 2026-12-13
# at his request, to unblock the Step 9 commit. The exercise still stands:
# delete the bodies and rewrite them to check your own understanding.
# ============================================================================


def test_trace_amount_balances_for_every_unpaid_claim_in_every_sample() -> None:
    """Spec D's promise must hold for the whole corpus, not one claim.

    For every sample file, for every claim that has any unpaid amount,
    trace_amount must report that the parts add up exactly. A per-claim
    test proves one case; this proves the invariant.

    Hints:
        app.samples.list_samples() gives the file names.
        load_sample(name) loads one into the server's state.
        parse_sample(name) gives the parsed File to find claim ids and
        unpaid amounts from.
        Assert on the sentence trace_amount prints when it balances.
    """
    checked = 0
    for sample in list_samples():
        load_sample(sample)
        for payment in parse_sample(sample).payments:
            for claim in payment.claims:
                if claim.unpaid_amount == Decimal("0"):
                    continue
                out = trace_amount(claim.claim_id)
                assert BALANCED in out, f"{sample} {claim.claim_id} did not balance:\n{out}"
                assert f"{claim.unpaid_amount:.2f}" in out
                checked += 1
    # Guards against this passing merely because it found nothing to check.
    assert checked >= 4, f"only {checked} unpaid claims examined"


def test_every_tool_returns_a_readable_message_when_no_file_is_loaded() -> None:
    """A tool must never raise at an LLM; it must explain itself.

    With state.reset() and nothing loaded, each file-dependent tool
    (list_payments, get_payment, reconcile, get_claims, find_claim,
    trace_amount) should return a string that tells the caller to load
    a file - not raise, and not return an empty string.

    Hints:
        Call each one with a dummy argument where it needs one.
        Assert the result is a str, is non-empty, and mentions loading.
        The reference tools (explain_code, explain_segment) are NOT in
        this list - think about why before you write it.
    """
    calls = {
        "list_payments": list_payments,
        "get_payment": lambda: get_payment(TRACE),
        "reconcile": lambda: reconcile_payment(TRACE),
        "get_claims": lambda: get_claims(TRACE),
        "find_claim": lambda: find_claim("anything"),
        "trace_amount": lambda: trace_amount("anything"),
    }
    for name, call in calls.items():
        out = call()
        assert isinstance(out, str), f"{name} did not return a string"
        assert out.strip(), f"{name} returned an empty message"
        assert "load" in out.lower(), f"{name} did not say to load a file: {out!r}"

    # The reference tools read the code tables, not the remittance, so they
    # must still answer with nothing loaded.
    assert "Precertification" in explain_code("197")
    assert "Adjustment Group Code" in explain_segment("CAS*CO*197*500.00")
