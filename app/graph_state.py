"""The graph's shared state and its node names.

Kept in its own module so a node module and the wiring can both import it
without either importing the other.
"""

from typing import TypedDict

from app.analysis import FlaggedClaim
from app.models import File

PARSE = "parse"
ANALYSE = "analyse"
HUMAN_REVIEW = "human_review"
EXPLAIN = "explain"
QA = "qa"


class AgentState(TypedDict, total=False):
    """What flows between the nodes.

    total=False because each node fills in its own part: the caller supplies
    only the input keys, and later steps add explanations and appeal drafts.

    Attributes:
        text: The raw 835 to analyse. Supplied by the caller.
        sample: A bundled sample filename to read instead of text.
        question: A free-text question about the loaded file. Its presence
            is what sends a run down the Q&A branch instead of parse.
        answer: What Q&A produced, built only from tool results.
        model: A "provider:model" override for this run, from the UI.
            Absent means the one in .env.
        parsed: What parse produced.
        flagged: What analyse produced.
        needs_review: Whether a human must sign off (Step 14 acts on it).
        approved: Whether the human approved. Absent if no review was needed.
        review_note: Anything the reviewer typed alongside the decision.
        explanations: Claim id -> the model's one-sentence reason.
        report: The finished text, grouped per payment, with next steps.
        error: A readable message if parsing failed. Set instead of raising,
            because a graph node that raises kills the whole run.
    """

    text: str
    sample: str
    question: str
    answer: str
    model: str
    parsed: File
    flagged: tuple[FlaggedClaim, ...]
    needs_review: bool
    approved: bool
    review_note: str
    explanations: dict[str, str]
    report: str
    error: str
