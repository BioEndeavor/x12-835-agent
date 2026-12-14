"""Request bodies for the API.

Separate from app/main.py so the routes read as routes, and so a test or the
frontend's types can import the shapes without importing the app.
"""

from pydantic import BaseModel

# The two agents SPEC I compares. Named here so no route holds the strings.
GRAPH_AGENT = "graph"
CUSTOM_AGENT = "custom"


class ReviewBody(BaseModel):
    """A reviewer's decision on a paused run.

    Attributes:
        session_id: The session that started the run. Checked against the
            thread before anything is resumed.
        approved: Whether the next steps may go ahead.
        note: Anything the reviewer wants recorded alongside the decision.
    """

    session_id: str
    approved: bool
    note: str = ""


class AskBody(BaseModel):
    """A question about a session's loaded file.

    Attributes:
        session_id: Which file to answer about.
        question: The clerk's question, in plain English.
        agent: Which agent answers it - "graph" runs the Q&A node, "custom"
            runs the hand-written while-loop over the same MCP tools. SPEC I
            compares the two, so the UI can switch between them.
        model: A "provider:model" override for this question.
    """

    session_id: str
    question: str
    agent: str = GRAPH_AGENT
    model: str | None = None
