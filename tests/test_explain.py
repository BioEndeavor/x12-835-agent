"""Step 13 tests: next steps, the facts block, and the explain node.

No API call. The model is replaced with a fake that echoes, because what is
being tested is the wiring and the facts the model is handed - not its prose.
Asserting on generated English is the Step 18 evals' job.

The next-step mapping is a PRODUCT decision (see app/explain.py), so these
tests pin Joash's agreed table, including 197 as appeal.
"""

from decimal import Decimal

import pytest
from langgraph.graph import END
from langgraph.types import Command

from app.analysis import ACTIONABLE, DENIED, UNDERPAID, FlaggedClaim, flag_claims
from app.explain import (
    APPEAL,
    BILL_PATIENT,
    CORRECT_AND_RESUBMIT,
    QUERY_PAYER,
    WRITE_OFF,
    claim_facts,
    format_explanations,
    group_by_payment,
    next_step,
    next_steps,
)
from app.explain_node import explain_node, reply_text
from app.graph_agent import build_graph
from app.graph_nodes import parse_node, route_after_parse
from app.graph_state import ANALYSE
from app.models import Adjustment
from app.samples import load_sample
from tests.conftest import FakeModel, FakeReply, thread


def _claim(
    claim_id: str = "X1",
    flags: tuple[str, ...] = (UNDERPAID,),
    carc: tuple[str, ...] = (),
    patient: str = "0",
    unpaid: str = "100.00",
    group: str = "CO",
) -> FlaggedClaim:
    """Build a FlaggedClaim directly, for cases the sample file lacks.

    The adjustments are synthesised from carc, splitting the unpaid amount
    evenly between them, because next_steps works per adjustment and a claim
    with codes but no adjustments is not a shape the parser can produce.
    """
    share = Decimal(unpaid) / len(carc) if carc else Decimal("0")
    return FlaggedClaim(
        claim_id=claim_id,
        trace_number="T1",
        patient_name="TEST PATIENT",
        charge_amount=Decimal("100.00"),
        paid_amount=Decimal("0"),
        unpaid_amount=Decimal(unpaid),
        patient_responsibility=Decimal(patient),
        flags=flags,
        reason_codes=tuple(f"{group}-{c}" for c in carc),
        carc_codes=carc,
        adjustments=tuple(
            Adjustment(group_code=group, reason_code=c, amount=share, level="line") for c in carc
        ),
    )


@pytest.fixture(scope="module")
def flagged() -> tuple[FlaggedClaim, ...]:
    return flag_claims(load_sample())


# ----------------------------------------------------------------- next_step


def test_a_denial_with_a_submission_error_is_resubmitted() -> None:
    """CARC 16: claim lacks information. Fix it and send it again."""
    claim = _claim(flags=(DENIED, ACTIONABLE), carc=("16",))
    assert next_step(claim) == CORRECT_AND_RESUBMIT


def test_a_denial_on_a_coverage_decision_is_appealed() -> None:
    """CARC 197: precertification absent. Agreed as appeal, not resubmit."""
    claim = _claim(flags=(DENIED, ACTIONABLE), carc=("197",))
    assert next_step(claim) == APPEAL


def test_a_denial_past_the_filing_deadline_is_written_off() -> None:
    """CARC 29: the time limit expired. Not winnable."""
    claim = _claim(flags=(DENIED, ACTIONABLE), carc=("29",))
    assert next_step(claim) == WRITE_OFF


def test_a_denial_on_an_unknown_code_is_written_off_not_appealed() -> None:
    """Unknown codes must fail safe: never promise an appeal we cannot argue."""
    claim = _claim(flags=(DENIED,), carc=("99999",))
    assert next_step(claim) == WRITE_OFF


def test_a_patient_balance_is_billed_to_the_patient(flagged: tuple) -> None:
    coins = next(c for c in flagged if c.claim_id == "COINS1002")
    assert next_step(coins) == BILL_PATIENT


def test_a_mixed_claim_with_a_patient_share_is_billed_to_the_patient(flagged: tuple) -> None:
    """SPLIT1005 has 60.00 PR and 230.00 CO. The collectable part wins."""
    split = next(c for c in flagged if c.claim_id == "SPLIT1005")
    assert next_step(split) == BILL_PATIENT


def test_a_fee_schedule_underpayment_is_written_off(flagged: tuple) -> None:
    """UNDER1004 is CO-45, not in any actionable set. Contractual."""
    under = next(c for c in flagged if c.claim_id == "UNDER1004")
    assert next_step(under) == WRITE_OFF


def test_the_sample_denial_is_appealed(flagged: tuple) -> None:
    lab = next(c for c in flagged if c.claim_id == "LAB1003")
    assert next_step(lab) == APPEAL


def test_every_flagged_claim_gets_one_of_the_four_actions(flagged: tuple) -> None:
    allowed = {BILL_PATIENT, CORRECT_AND_RESUBMIT, APPEAL, WRITE_OFF}
    assert {next_step(c) for c in flagged} <= allowed


# --------------------------------------------------------------- claim_facts


def test_the_facts_carry_the_verbatim_x12_description(flagged: tuple) -> None:
    """The model must never have to recall what a CARC means."""
    lab = next(c for c in flagged if c.claim_id == "LAB1003")
    facts = claim_facts(lab)
    assert "Precertification/authorization/notification/pre-treatment absent." in facts
    assert "CO-197" in facts


def test_the_facts_carry_every_figure_the_model_may_use(flagged: tuple) -> None:
    split = next(c for c in flagged if c.claim_id == "SPLIT1005")
    facts = claim_facts(split)
    for figure in ("500.00", "210.00", "290.00", "60.00"):
        assert figure in facts


def test_the_facts_name_an_unknown_code_without_inventing_a_meaning() -> None:
    facts = claim_facts(_claim(carc=("99999",)))
    assert "not in our code table" in facts


def test_the_facts_contain_no_recommendation(flagged: tuple) -> None:
    """The next step is decided in Python; the model must not pre-empt it."""
    for claim in flagged:
        facts = claim_facts(claim).lower()
        assert "appeal" not in facts
        assert "write off" not in facts


# ----------------------------------------------------------- grouping/report


def test_claims_are_grouped_by_payment(flagged: tuple) -> None:
    grouped = group_by_payment(flagged)
    assert list(grouped) == ["0136505588"]
    assert len(grouped["0136505588"]) == 4


def test_the_report_shows_a_next_step_for_every_claim(flagged: tuple) -> None:
    report = format_explanations(flagged, {c.claim_id: "because reasons" for c in flagged})
    # At least one per claim, and more where a claim needs more than one.
    assert report.count("NEXT STEP:") >= 4
    assert "Payment 0136505588:" in report


def test_the_report_shows_every_action_a_split_claim_needs(flagged: tuple) -> None:
    """Both parts of a split claim must appear in the report.

    SPLIT1005 is 60.00 to bill and 230.00 to write off. If only the
    headline showed, the clerk would bill the patient and never learn
    about the rest.
    """
    report = format_explanations(flagged, {c.claim_id: "because reasons" for c in flagged})
    assert "NEXT STEP: bill patient 60.00 (PR-2)" in report
    assert "NEXT STEP: write off 230.00 (CO-45, CO-97)" in report


def test_the_report_says_so_when_an_explanation_is_missing(flagged: tuple) -> None:
    assert "no explanation generated" in format_explanations(flagged, {})


# --------------------------------------------------------- route_after_parse


def test_routing_carries_on_when_parsing_worked() -> None:
    state = parse_node({"sample": "sample_03_mixed.835"})
    assert route_after_parse(state) == ANALYSE


def test_routing_stops_when_parsing_failed() -> None:
    state = parse_node({"text": "not an 835"})
    assert route_after_parse(state) == END


# -------------------------------------------------------------- explain_node


def test_explain_asks_the_model_once_per_claim(fake_model: FakeModel, flagged: tuple) -> None:
    """One call per claim, so each answer maps to exactly one claim id."""
    out = explain_node({"flagged": flagged})
    assert len(fake_model.prompts) == 4
    assert set(out["explanations"]) == {c.claim_id for c in flagged}


def test_explain_sends_the_system_prompt_and_the_facts(
    fake_model: FakeModel, flagged: tuple
) -> None:
    explain_node({"flagged": flagged})
    system, human = fake_model.prompts[0]
    assert system[0] == "system"
    assert "never calculate" in system[1].lower()
    assert "Claim COINS1002" in human[1]


def test_explain_strips_the_models_whitespace(fake_model: FakeModel, flagged: tuple) -> None:
    out = explain_node({"flagged": flagged})
    assert out["explanations"]["LAB1003"] == "The payer did not pay this in full."


def test_explain_says_so_when_nothing_was_flagged(fake_model: FakeModel) -> None:
    out = explain_node({"flagged": ()})
    assert out["report"] == "No claims need attention."
    assert fake_model.prompts == []


# -------------------------------------------------------------- the graph


def test_the_graph_now_has_an_explain_node() -> None:
    assert "explain" in list(build_graph().get_graph().nodes)


def test_the_graph_runs_parse_analyse_explain(fake_model: FakeModel) -> None:
    """Step 14 added a review gate, so this sample pauses before explaining.

    The denial has to be approved first - which is the point of the gate.
    """
    graph = build_graph()
    config = thread("explain-sample")
    paused = graph.invoke({"sample": "sample_03_mixed.835"}, config=config)
    assert len(paused["flagged"]) == 4

    result = graph.invoke(Command(resume=True), config=config)
    assert len(result["explanations"]) == 4
    assert "NEXT STEP:" in result["report"]


def test_a_parse_failure_skips_analyse_and_explain(fake_model: FakeModel) -> None:
    """The conditional edge must route straight to END, not run the model."""
    result = build_graph().invoke({"text": "not an 835"}, config=thread("explain-bad"))
    assert result["error"]
    assert "explanations" not in result
    assert fake_model.prompts == []


# --------------------------------------------------------------- reply_text


def test_reply_text_handles_a_plain_string() -> None:
    assert reply_text(FakeReply("  hello  ")) == "hello"


def test_reply_text_drops_a_thinking_block() -> None:
    """Reasoning models return thinking alongside text; only text is wanted.

    A real run printed a base64 signature into the report because str() was
    called on the whole list. This is the regression test for that.
    """
    reply = FakeReply(
        [
            {"type": "thinking", "thinking": "", "signature": "CAQShgkKEAgUGAI4AUII"},
            {"type": "text", "text": "The payer paid 240.00 of the 300.00 charge."},
        ]
    )
    out = reply_text(reply)
    assert out == "The payer paid 240.00 of the 300.00 charge."
    assert "CAQ" not in out


def test_reply_text_joins_several_text_blocks() -> None:
    reply = FakeReply([{"type": "text", "text": "one"}, {"type": "text", "text": "two"}])
    assert reply_text(reply) == "one\ntwo"


def test_reply_text_reports_a_reply_with_no_text() -> None:
    reply = FakeReply([{"type": "thinking", "thinking": "", "signature": "x"}])
    assert "no text" in reply_text(reply)
    assert "thinking" in reply_text(reply)


# ------------------------------------------------- next_steps, one per group


def test_a_claim_needing_three_things_reports_three_actions() -> None:
    """The case that prompted this: 200.00 CO-45, 60.00 PR-2, 20.00 PI-119.

    A single next step would say "bill patient" and silently drop the rest.
    """
    claim = FlaggedClaim(
        claim_id="MIXED1",
        trace_number="T1",
        patient_name="ALICE EXAMPLE",
        charge_amount=Decimal("200.00"),
        paid_amount=Decimal("120.00"),
        unpaid_amount=Decimal("80.00"),
        patient_responsibility=Decimal("20.00"),
        flags=(UNDERPAID,),
        reason_codes=("CO-45", "PR-1", "PI-119"),
        carc_codes=("45", "1", "119"),
        adjustments=(
            Adjustment(group_code="CO", reason_code="45", amount=Decimal("40.00"), level="line"),
            Adjustment(group_code="PR", reason_code="1", amount=Decimal("20.00"), level="line"),
            Adjustment(group_code="PI", reason_code="119", amount=Decimal("20.00"), level="line"),
        ),
    )
    steps = next_steps(claim)
    assert [(s.action, str(s.amount)) for s in steps] == [
        (BILL_PATIENT, "20.00"),
        (QUERY_PAYER, "20.00"),
        (WRITE_OFF, "40.00"),
    ]
    # Every penny of the unpaid balance is accounted for by some action.
    assert sum(s.amount for s in steps) == claim.unpaid_amount


def test_a_payer_initiated_reduction_is_queried_not_written_off() -> None:
    """PI means the payer decided it alone, so there is standing to argue."""
    claim = _claim(carc=("119",), group="PI")
    assert next_step(claim) == QUERY_PAYER


def test_a_payer_initiated_reduction_past_the_deadline_is_still_written_off() -> None:
    """Standing to argue is not the same as having a case: CARC 29 is lost."""
    claim = _claim(carc=("29",), group="PI")
    assert next_step(claim) == WRITE_OFF


def test_the_same_contractual_code_twice_is_summed_into_one_action() -> None:
    """Two write-offs are one line on a clerk's screen, not two."""
    claim = _claim(carc=("45", "45"), unpaid="100.00")
    steps = next_steps(claim)
    assert len(steps) == 1
    assert steps[0].amount == Decimal("100.00")
    assert steps[0].codes == ("CO-45", "CO-45")


def test_a_flagged_claim_with_no_adjustments_still_gets_an_action() -> None:
    """Silence is not an answer: it was flagged, so it needs a disposition."""
    claim = _claim(flags=(DENIED,), carc=(), unpaid="75.00")
    steps = next_steps(claim)
    assert [(s.action, str(s.amount)) for s in steps] == [(WRITE_OFF, "75.00")]


def test_the_headline_is_the_first_action_in_priority_order() -> None:
    """The headline is the money the clinic can still collect.

    A claim that is both billable and written off leads with the part
    somebody can still be invoiced for.
    """
    claim = FlaggedClaim(
        claim_id="H1",
        trace_number="T1",
        patient_name=None,
        charge_amount=Decimal("100.00"),
        paid_amount=Decimal("0"),
        unpaid_amount=Decimal("100.00"),
        patient_responsibility=Decimal("30.00"),
        flags=(UNDERPAID,),
        reason_codes=("CO-45", "PR-2"),
        carc_codes=("45", "2"),
        adjustments=(
            Adjustment(group_code="CO", reason_code="45", amount=Decimal("70.00"), level="line"),
            Adjustment(group_code="PR", reason_code="2", amount=Decimal("30.00"), level="line"),
        ),
    )
    assert next_step(claim) == BILL_PATIENT
