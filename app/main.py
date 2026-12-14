"""The HTTP API: upload a file, approve a paused run, ask a question.

SPEC G's three endpoints, over the same graph the CLI drives. The CLI's
_ask and _ask_question were a terminal standing in for a user; these are the
real thing.

TWO RULES THIS FILE EXISTS TO ENFORCE.

Files are processed in memory and never written to disk. An upload is read
into a string, parsed, and held in app.session - there is no tempfile and no
upload directory anywhere in the project.

A session may only resume a thread it started. Resuming is an approval, and
Step 14 measured what happens to an unknown thread id: LangGraph does not
raise, it starts a FRESH run and pauses again. So a guessed id would both
leak work and look like a successful approval. Ownership is checked here,
before the graph is touched.
"""

import logging
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from langgraph.types import Command

from app import session as sessions
from app.api_models import AskBody, ReviewBody
from app.config import load_config
from app.graph_agent import build_graph
from app.samples import list_samples
from app.uploads import read_upload

logger = logging.getLogger(__name__)

# The Vite dev server. Only the dev origins: this is never deployed as is.
ALLOWED_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]

app = FastAPI(title="X12 835 Remittance Agent", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# One graph for the whole process, because the checkpointer lives inside it.
# Rebuilding per request would lose every paused run, so /review would never
# find the thread it was asked to resume.
_graph = build_graph()


def rebuild_graph() -> None:
    """Rebuild the process's graph, discarding every paused run.

    Only tests need this: the graph is built once at import, so a test that
    swaps a node has to ask for a new one. In production, rebuilding would
    throw away every review waiting for a decision.
    """
    global _graph
    _graph = build_graph()


@app.get("/health")
def health() -> dict[str, object]:
    """Report that the service is up and which samples it can load."""
    return {"status": "ok", "samples": list_samples(), "model": load_config().model}


@app.post("/analyze")
async def analyze(
    file: Annotated[UploadFile | None, File()] = None,
    sample: Annotated[str | None, Form()] = None,
) -> dict[str, object]:
    """Analyse an uploaded 835, or a bundled sample.

    Args:
        file: The uploaded 835. Read into memory and never saved.
        sample: A bundled sample filename, used when no file is uploaded.

    Returns:
        The finished report, or status "awaiting_review" with the thread_id
        and the claims a human must see.

    Raises:
        HTTPException: 400 if the upload is empty, too big, not UTF-8, or
            not a parseable 835.
    """
    try:
        text, source = await read_upload(file, sample)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    stored = sessions.create(text, source)
    thread_id = f"{stored.session_id}-analyze"
    stored.thread_ids.append(thread_id)

    state = await _graph.ainvoke({"text": text}, config=_thread(thread_id))
    if state.get("error"):
        raise HTTPException(status_code=400, detail=state["error"])

    pending = _graph.get_state(_thread(thread_id)).interrupts
    if pending:
        return {
            "status": "awaiting_review",
            "session_id": stored.session_id,
            "thread_id": thread_id,
            "review": pending[0].value,
        }
    return {
        "status": "complete",
        "session_id": stored.session_id,
        "thread_id": thread_id,
        "report": state.get("report", ""),
        "explanations": state.get("explanations", {}),
    }


@app.post("/review/{thread_id}")
async def review(thread_id: str, body: ReviewBody) -> dict[str, object]:
    """Approve or reject a paused run and let it finish.

    Args:
        thread_id: The thread /analyze returned.
        body: The session id, the decision, and an optional note.

    Returns:
        The finished report when approved, or status "rejected".

    Raises:
        HTTPException: 404 if the session does not own that thread, 409 if
            the thread is not actually waiting for a decision.
    """
    if not sessions.owns_thread(body.session_id, thread_id):
        raise HTTPException(status_code=404, detail="No such thread for this session.")
    if not _graph.get_state(_thread(thread_id)).interrupts:
        raise HTTPException(status_code=409, detail="That run is not awaiting review.")

    decision = {"approved": body.approved, "note": body.note}
    state = await _graph.ainvoke(_resume(decision), config=_thread(thread_id))
    if not body.approved:
        return {"status": "rejected", "review_note": state.get("review_note", "")}
    return {
        "status": "complete",
        "report": state.get("report", ""),
        "explanations": state.get("explanations", {}),
    }


@app.post("/ask")
async def ask(body: AskBody) -> dict[str, object]:
    """Answer one question about a session's file, using tools only.

    Args:
        body: The session id and the question.

    Returns:
        The answer.

    Raises:
        HTTPException: 404 if the session is unknown or has expired, 400 if
            the question is blank.
    """
    stored = sessions.get(body.session_id)
    if stored is None:
        raise HTTPException(status_code=404, detail="Unknown or expired session.")
    if not body.question.strip():
        raise HTTPException(status_code=400, detail="Ask a question.")

    state = await _graph.ainvoke(
        {"question": body.question, "text": stored.text},
        config=_thread(f"{stored.session_id}-ask"),
    )
    if state.get("error"):
        raise HTTPException(status_code=400, detail=state["error"])
    return {"answer": state.get("answer", "")}


def _thread(thread_id: str) -> dict[str, dict[str, str]]:
    """Build the config a checkpointed graph needs for one thread."""
    return {"configurable": {"thread_id": thread_id}}


def _resume(decision: dict[str, object]) -> Command:
    """Wrap a reviewer's decision as the value a paused interrupt() returns."""
    return Command(resume=decision)
