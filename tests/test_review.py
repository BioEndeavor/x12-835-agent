"""Step 14 tests: the human-in-the-loop gate.

No API calls - the fake model fixture stands in for the explain node, so a
rejected run can be proved to have cost nothing.

Everything asserted here about interrupt/Command/checkpointer behaviour was
verified against the LangGraph interrupts doc and the installed
langgraph==1.3.3 on 2026-12-14, not assumed.
"""

import json
from decimal import Decimal

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END
from langgraph.types import Command

from app.analysis import ACTIONABLE, DENIED, UNDERPAID, FlaggedClaim, flag_claims
from app.explain import APPEAL
from app.graph_agent import build_graph
from app.graph_nodes import route_after_analyse, route_after_review
from app.graph_state import EXPLAIN, HUMAN_REVIEW
from app.review import read_decision, review_request
from app.samples import load_sample
from tests.conftest import FakeModel, thread

SAMPLE = "sample_03_mixed.835"


@pytest.fixture(scope="module")
def flagged() -> tuple[FlaggedClaim, ...]:
    return flag_claims(load_sample())


# ------------------------------------------------------------ review_request


def test_the_request_only_lists_claims_that_need_a_decision(flagged: tuple) -> None:
    """Below the threshold and not denied: do not waste the reviewer's time."""
    ids = [c["claim_id"] for c in review_request({"flagged": flagged})["claims"]]
    assert ids == ["LAB1003"]


def test_the_request_includes_the_suggested_next_step(flagged: tuple) -> None:
    """The human confirms a suggestion; they are not asked to invent one."""
    claim = review_request({"flagged": flagged})["claims"][0]
    assert claim["suggested_next_step"] == APPEAL


def test_the_request_is_json_serialisable(flagged: tuple) -> None:
    """interrupt() requires it: Decimals and dataclasses would not survive."""
    json.dumps(review_request({"flagged": flagged}))


def test_the_request_carries_what_the_reviewer_needs(flagged: tuple) -> None:
    claim = review_request({"flagged": flagged})["claims"][0]
    assert claim["patient"] == "JOHN WILSON"
    assert claim["unpaid"] == "500.00"
    assert "CO-197" in claim["codes"]
    assert DENIED in claim["flags"]


def test_the_request_survives_an_empty_state() -> None:
    assert review_request({})["claims"] == []


# ------------------------------------------------------------- read_decision


def test_a_bare_true_approves() -> None:
    assert read_decision(True) == (True, "")


def test_a_bare_false_rejects() -> None:
    approved, _ = read_decision(False)
    assert approved is False


def test_a_dict_decision_is_read_with_its_note() -> None:
    assert read_decision({"approved": True, "note": "spoke to payer"}) == (
        True,
        "spoke to payer",
    )


def test_a_dict_without_a_note_is_fine() -> None:
    assert read_decision({"approved": True}) == (True, "")


def test_nonsense_fails_closed() -> None:
    """Silence must never mean yes: the gate exists to stop exactly that."""
    for value in (None, "yes", 42, {}, {"approve": True}, []):
        approved, note = read_decision(value)
        assert approved is False, f"{value!r} should not approve"
        assert note.strip(), f"{value!r} should say why"


# ------------------------------------------------------------- the routers


def test_analyse_routes_to_review_when_a_decision_is_needed() -> None:
    assert route_after_analyse({"needs_review": True}) == HUMAN_REVIEW


def test_analyse_skips_review_when_nothing_needs_a_decision() -> None:
    assert route_after_analyse({"needs_review": False}) == EXPLAIN


def test_a_missing_flag_does_not_block_the_run() -> None:
    """No needs_review key means nothing was flagged, not "ask a human"."""
    assert route_after_analyse({}) == EXPLAIN


def test_review_routes_on_the_decision() -> None:
    assert route_after_review({"approved": True}) == EXPLAIN
    assert route_after_review({"approved": False}) == END
    assert route_after_review({}) == END


# --------------------------------------------------------- the paused graph


def test_the_graph_pauses_before_explaining(fake_model: FakeModel) -> None:
    """A denial must not be explained until someone has approved it."""
    graph = build_graph()
    config = thread("pause")
    result = graph.invoke({"sample": SAMPLE}, config=config)

    assert "__interrupt__" in result
    assert "report" not in result
    assert fake_model.prompts == [], "the model must not run before approval"


def test_the_pause_tells_the_reviewer_what_they_are_approving(
    fake_model: FakeModel,
) -> None:
    graph = build_graph()
    config = thread("pause-payload")
    result = graph.invoke({"sample": SAMPLE}, config=config)

    payload = result["__interrupt__"][0].value
    assert payload["claims"][0]["claim_id"] == "LAB1003"
    assert payload["threshold"] == 500.0


def test_approving_resumes_and_explains(fake_model: FakeModel) -> None:
    graph = build_graph()
    config = thread("approve")
    graph.invoke({"sample": SAMPLE}, config=config)

    resumed = graph.invoke(Command(resume={"approved": True, "note": "ok"}), config=config)
    assert resumed["approved"] is True
    assert resumed["review_note"] == "ok"
    assert len(resumed["explanations"]) == 4
    assert "NEXT STEP:" in resumed["report"]


def test_rejecting_stops_without_calling_the_model(fake_model: FakeModel) -> None:
    """A rejection must cost nothing: no explanations, no tokens."""
    graph = build_graph()
    config = thread("reject")
    graph.invoke({"sample": SAMPLE}, config=config)

    resumed = graph.invoke(Command(resume=False), config=config)
    assert resumed["approved"] is False
    assert "report" not in resumed
    assert fake_model.prompts == []


def test_the_parsed_file_survives_the_pause(fake_model: FakeModel) -> None:
    """The point of the checkpointer: resume where you were, not from scratch."""
    graph = build_graph()
    config = thread("survives")
    graph.invoke({"sample": SAMPLE}, config=config)

    resumed = graph.invoke(Command(resume=True), config=config)
    assert len(resumed["parsed"].payments) == 1
    assert len(resumed["flagged"]) == 4


def test_a_clean_file_is_never_paused(fake_model: FakeModel) -> None:
    """Only denials and large amounts stop. Everything else runs through."""
    clean = (
        FlaggedClaim(
            claim_id="SMALL1",
            trace_number="T1",
            patient_name="A PATIENT",
            charge_amount=Decimal("100.00"),
            paid_amount=Decimal("90.00"),
            unpaid_amount=Decimal("10.00"),
            patient_responsibility=Decimal("10.00"),
            flags=(UNDERPAID,),
            reason_codes=("PR-2",),
            carc_codes=("2",),
        ),
    )
    assert route_after_analyse({"needs_review": False, "flagged": clean}) == EXPLAIN


def test_a_different_thread_is_a_different_run(fake_model: FakeModel) -> None:
    """thread_id is the handle. A new one starts fresh, it does not resume."""
    graph = build_graph()
    graph.invoke({"sample": SAMPLE}, config=thread("thread-a"))
    other = graph.invoke({"sample": SAMPLE}, config=thread("thread-b"))
    assert "__interrupt__" in other


def test_resuming_an_unknown_thread_starts_a_NEW_run_instead_of_failing(
    fake_model: FakeModel,
) -> None:
    """Verified behaviour, and a trap for the Step 16 API.

    Command(resume=...) against a thread_id that was never paused does NOT
    raise. LangGraph starts the graph from the beginning, and because
    parse_node falls back to the default sample it happily analyses a file
    nobody asked about and pauses again.

    So POST /review/{thread_id} must check the thread is actually paused
    before resuming it; a typo in the id would otherwise start work.
    """
    graph = build_graph()
    paused = thread("victim")
    graph.invoke({"sample": SAMPLE}, config=paused)

    stray = graph.invoke(Command(resume=True), config=thread("unrelated"))
    assert "__interrupt__" in stray, "the stray resume started a fresh run"
    assert "report" not in stray

    assert graph.get_state(paused).interrupts, "the real paused run is untouched"


def test_two_runs_can_be_paused_at_once(fake_model: FakeModel) -> None:
    """One checkpointer, many threads: this is what Step 16 needs per user."""
    graph = build_graph(checkpointer=InMemorySaver())
    a, b = thread("multi-a"), thread("multi-b")
    graph.invoke({"sample": SAMPLE}, config=a)
    graph.invoke({"sample": SAMPLE}, config=b)

    graph.invoke(Command(resume=True), config=a)
    assert graph.get_state(b).interrupts, "approving A must not release B"
    assert not graph.get_state(a).interrupts, "A should have resumed"


def test_an_actionable_denial_is_still_only_asked_about_once(
    fake_model: FakeModel,
) -> None:
    """One interrupt per node invocation: index-based resume matching needs it."""
    graph = build_graph()
    config = thread("once")
    result = graph.invoke({"sample": SAMPLE}, config=config)
    assert len(result["__interrupt__"]) == 1
    assert ACTIONABLE in result["__interrupt__"][0].value["claims"][0]["flags"]
