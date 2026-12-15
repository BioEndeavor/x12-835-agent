"""Tests for the HTTP API.

No network and no model: the fake_model fixture replaces the chat model, and
Q&A is tested against a stubbed qa_node so no MCP server is spawned.

text_from_bytes is Joash's to write. Its tests fail until he does.
"""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import session as sessions
from app import uploads
from app.main import app
from app.samples import DEFAULT_SAMPLE, read_sample


@pytest.fixture(autouse=True)
def _clean_sessions() -> Any:
    """Start every test with an empty session store."""
    sessions.clear()
    yield
    sessions.clear()


@pytest.fixture
def client() -> TestClient:
    """A test client for the app."""
    return TestClient(app)


def _analyze_sample(client: TestClient) -> dict[str, Any]:
    """Analyse the bundled mixed sample and return the response body."""
    reply = client.post("/analyze", data={"sample": DEFAULT_SAMPLE})
    assert reply.status_code == 200, reply.text
    return reply.json()


# --- health ---------------------------------------------------------------


def test_health_reports_the_samples_it_can_load(client: TestClient) -> None:
    """A smoke endpoint, so the frontend can tell the API is up."""
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert DEFAULT_SAMPLE in body["samples"]


# --- /analyze -------------------------------------------------------------


def test_analyze_a_sample_pauses_for_review(client: TestClient, fake_model: Any) -> None:
    """The mixed sample contains a denial, so a human must see it first."""
    body = _analyze_sample(client)
    assert body["status"] == "awaiting_review"
    assert body["thread_id"]
    assert body["session_id"]
    claim_ids = [c["claim_id"] for c in body["review"]["claims"]]
    assert "LAB1003" in claim_ids


def test_analyze_rejects_an_unknown_sample(client: TestClient) -> None:
    """A bad name must name the ones that work, not just fail."""
    reply = client.post("/analyze", data={"sample": "nope.835"})
    assert reply.status_code == 400
    assert DEFAULT_SAMPLE in reply.json()["detail"]


def test_analyze_accepts_an_uploaded_file(client: TestClient, fake_model: Any) -> None:
    """An upload is read into memory, never saved."""
    raw = read_sample(DEFAULT_SAMPLE).encode()
    reply = client.post(
        "/analyze",
        files={"file": ("mine.835", raw, "text/plain")},
    )
    assert reply.status_code == 200, reply.text
    assert reply.json()["status"] == "awaiting_review"


def test_analyze_rejects_a_file_that_is_not_an_835(client: TestClient) -> None:
    """A wrong file must be refused before the parser sees it."""
    reply = client.post(
        "/analyze",
        files={"file": ("notes.txt", b"this is not a remittance", "text/plain")},
    )
    assert reply.status_code == 400


# --- /review --------------------------------------------------------------


def test_review_approves_and_returns_the_report(client: TestClient, fake_model: Any) -> None:
    """Approving lets the run finish and produce explanations."""
    started = _analyze_sample(client)
    reply = client.post(
        f"/review/{started['thread_id']}",
        json={"session_id": started["session_id"], "approved": True},
    )
    assert reply.status_code == 200, reply.text
    body = reply.json()
    assert body["status"] == "complete"
    assert "LAB1003" in body["report"]


def test_review_rejects_and_produces_no_report(client: TestClient, fake_model: Any) -> None:
    """A rejected run must not explain anything: nothing was approved."""
    started = _analyze_sample(client)
    reply = client.post(
        f"/review/{started['thread_id']}",
        json={"session_id": started["session_id"], "approved": False, "note": "wrong payer"},
    )
    assert reply.json()["status"] == "rejected"


def test_review_refuses_a_thread_the_session_does_not_own(
    client: TestClient, fake_model: Any
) -> None:
    """Resuming is approving, so a guessed thread id must not work."""
    started = _analyze_sample(client)
    reply = client.post(
        f"/review/{started['thread_id']}",
        json={"session_id": "not-a-real-session", "approved": True},
    )
    assert reply.status_code == 404


def test_review_refuses_a_run_that_is_not_paused(client: TestClient, fake_model: Any) -> None:
    """A thread that already finished must not be resumable.

    Step 14 measured that LangGraph does not raise on an unknown or
    finished thread - it starts a fresh run - so the API has to check.
    """
    started = _analyze_sample(client)
    client.post(
        f"/review/{started['thread_id']}",
        json={"session_id": started["session_id"], "approved": True},
    )
    again = client.post(
        f"/review/{started['thread_id']}",
        json={"session_id": started["session_id"], "approved": True},
    )
    assert again.status_code == 409


# --- /ask -----------------------------------------------------------------


def test_ask_answers_from_the_session_file(
    client: TestClient, fake_model: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The question goes to the Q&A branch with that session's own text."""
    seen: dict[str, Any] = {}

    async def fake_qa(state: dict[str, Any]) -> dict[str, str]:
        seen.update(state)
        return {"answer": "Payer ABC paid 1234.56."}

    monkeypatch.setattr("app.graph_agent.qa_node", fake_qa)
    from app.main import rebuild_graph

    rebuild_graph()
    started = _analyze_sample(client)
    reply = client.post(
        "/ask",
        json={"session_id": started["session_id"], "question": "who paid?"},
    )
    assert reply.status_code == 200, reply.text
    assert reply.json()["answer"] == "Payer ABC paid 1234.56."
    assert seen["text"].startswith("ISA")
    rebuild_graph()


def test_ask_refuses_an_unknown_session(client: TestClient) -> None:
    """A session that expired must not silently answer about another file."""
    reply = client.post("/ask", json={"session_id": "gone", "question": "who paid?"})
    assert reply.status_code == 404


def test_ask_refuses_a_blank_question(client: TestClient, fake_model: Any) -> None:
    """An empty chat box must not start a run with nothing to ask."""
    started = _analyze_sample(client)
    reply = client.post(
        "/ask",
        json={"session_id": started["session_id"], "question": "   "},
    )
    assert reply.status_code == 400


# --- sessions -------------------------------------------------------------


def test_each_upload_gets_its_own_session(client: TestClient, fake_model: Any) -> None:
    """Two callers must not share a file. This is the whole point of Step 16."""
    first = _analyze_sample(client)
    second = _analyze_sample(client)
    assert first["session_id"] != second["session_id"]
    assert first["thread_id"] != second["thread_id"]


def test_a_session_cannot_resume_another_sessions_thread(
    client: TestClient, fake_model: Any
) -> None:
    """Ownership is per thread, not per process."""
    first = _analyze_sample(client)
    second = _analyze_sample(client)
    reply = client.post(
        f"/review/{first['thread_id']}",
        json={"session_id": second["session_id"], "approved": True},
    )
    assert reply.status_code == 404


# --- text_from_bytes: TODO(joash) -----------------------------------------


def test_text_from_bytes_accepts_a_real_835() -> None:
    """The happy path: valid bytes come back as text."""
    raw = read_sample(DEFAULT_SAMPLE).encode()
    assert uploads.text_from_bytes(raw, "mine.835").startswith("ISA")


def test_text_from_bytes_strips_surrounding_whitespace() -> None:
    """A trailing newline from an editor must not reach the parser."""
    raw = b"\n  " + read_sample(DEFAULT_SAMPLE).encode() + b"\n\n"
    assert uploads.text_from_bytes(raw, "mine.835").startswith("ISA")


def test_text_from_bytes_rejects_an_empty_upload() -> None:
    """An empty file is a mistake, and the message must say so."""
    with pytest.raises(ValueError, match="empty"):
        uploads.text_from_bytes(b"", "empty.835")


def test_text_from_bytes_rejects_something_that_is_not_an_835() -> None:
    """Checking for ISA turns a deep parser error into a clear sentence."""
    with pytest.raises(ValueError, match="ISA"):
        uploads.text_from_bytes(b"Dear sir, please pay my invoice.", "letter.txt")


def test_text_from_bytes_rejects_bytes_that_are_not_utf8() -> None:
    """A PDF or an image must not reach the decoder and blow up there."""
    with pytest.raises(ValueError, match="text"):
        uploads.text_from_bytes(b"\xff\xfe\x00\x01binary", "scan.pdf")


def test_text_from_bytes_rejects_an_oversized_upload() -> None:
    """The route reads one byte past the limit, so the check must catch it."""
    raw = b"ISA" + b"x" * uploads.MAX_UPLOAD_BYTES
    with pytest.raises(ValueError, match="too large"):
        uploads.text_from_bytes(raw, "huge.835")


def test_text_from_bytes_names_the_file_in_its_errors() -> None:
    """The clerk uploaded several files; the message must say which failed."""
    with pytest.raises(ValueError, match="letter.txt"):
        uploads.text_from_bytes(b"not an 835 at all", "letter.txt")


def test_a_claim_survives_the_checkpointer_round_trip(client: TestClient, fake_model: Any) -> None:
    """A resumed run must still read its adjustments.

    LangGraph's msgpack restores tuples as lists, so all_adjustments must
    not concatenate the two sequences as they are.

    This broke /review but not /analyze: only a resumed run reads state that
    has been through the checkpointer.
    """
    started = _analyze_sample(client)
    reply = client.post(
        f"/review/{started['thread_id']}",
        json={"session_id": started["session_id"], "approved": True},
    )
    assert reply.status_code == 200, reply.text
    claims = reply.json()["file"]["payments"][0]["claims"]
    split = next(c for c in claims if c["claim_id"] == "SPLIT1005")
    assert [a["code"] for a in split["adjustments"]] == ["CO-45", "PR-2", "CO-97"]


def test_analyze_returns_payment_cards_and_claim_rows(client: TestClient, fake_model: Any) -> None:
    """The frontend needs data, not only the prose report."""
    body = _analyze_sample(client)
    payment = body["file"]["payments"][0]
    assert payment["trace_number"] == "0136505588"
    assert payment["payer"] == "SAMPLE MUTUAL"
    assert payment["reconciled"] is True
    assert payment["claim_count"] == len(payment["claims"])
    denied = next(c for c in payment["claims"] if c["claim_id"] == "LAB1003")
    assert denied["next_step"] == "appeal"
    assert denied["unpaid"] == "500.00"


def test_money_is_returned_as_a_string_not_a_float(client: TestClient, fake_model: Any) -> None:
    """A float here would undo the Decimal the parser kept all the way."""
    body = _analyze_sample(client)
    payment = body["file"]["payments"][0]
    assert isinstance(payment["amount"], str)
    assert all(isinstance(c["unpaid"], str) for c in payment["claims"])


def test_a_claim_with_three_actions_returns_all_three(client: TestClient, fake_model: Any) -> None:
    """The API carries every action on a claim, not just the headline.

    A claim can be partly billable, partly written off and partly worth
    querying with the payer.
    """
    raw = read_sample(DEFAULT_SAMPLE).replace(
        "SE*31*0001~",
        "CLP*TESTCLM001*1*200.00*120.00**CH*999999~"
        "NM1*QC*1*EXAMPLE*ALICE****MI*Y1~"
        "SVC*HC:99213*200.00*120.00**1~"
        "CAS*CO*45*40.00~"
        "CAS*PR*1*20.00~"
        "CAS*PI*119*20.00~"
        "SE*37*0001~",
    )
    reply = client.post("/analyze", files={"file": ("pi.835", raw.encode(), "text/plain")})
    assert reply.status_code == 200, reply.text

    claims = reply.json()["file"]["payments"][0]["claims"]
    mixed = next(c for c in claims if c["claim_id"] == "TESTCLM001")
    assert mixed["next_step"] == "bill patient"
    assert [(s["action"], s["amount"]) for s in mixed["next_steps"]] == [
        ("bill patient", "20.00"),
        ("query payer", "20.00"),
        ("write off", "40.00"),
    ]
