"""Per-session storage for the 835 a caller is working on.

THE PROBLEM THIS SOLVES. The MCP server keeps its parsed file in one
module-level variable, which is correct for one stdio client and wrong for
a web API: two clerks uploading two files would overwrite each other, and
nothing would report an error - they would simply get answers about the
wrong file. The Inspector load test showed exactly that, reporting zero
errors while serving whichever file won the race.

THE ANSWER HERE. The API holds each session's raw text, and every MCP call
gets its own short-lived server process loaded with that session's text.
Nothing is shared, so nothing can collide - which is how stdio MCP is meant
to work: one server per client, enforced by the operating system.

THE SEAM. Everything outside this module asks for text by session id and
does not care where it is kept. Moving to MCP's Streamable HTTP transport,
keyed on the protocol's own Mcp-Session-Id header, replaces the body of
this module and nothing else.

Text is held IN MEMORY only and never written to disk (spec G).
"""

import logging
import time
import uuid
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# How long an idle session is kept. A clerk reading a report and then asking
# a question should not lose their file; nobody needs it the next morning.
SESSION_TTL_SECONDS = 60 * 60

# A cap, so a stuck client cannot grow the store without limit. Small: this
# is a demo, and the real fix is a store that is not a process variable.
MAX_SESSIONS = 50


@dataclass
class Session:
    """One caller's uploaded file and the runs made against it.

    Attributes:
        session_id: The opaque id the caller sends back.
        text: The raw 835. Never written to disk.
        source: A label for error messages, e.g. the upload's filename.
        thread_ids: Graph threads started for this session, newest last.
            A session may only resume a thread it started.
        last_used: Unix time of the last access, for expiry.
    """

    session_id: str
    text: str
    source: str
    thread_ids: list[str] = field(default_factory=list)
    last_used: float = field(default_factory=time.time)


_sessions: dict[str, Session] = {}


def create(text: str, source: str) -> Session:
    """Store a file under a fresh session id.

    Args:
        text: The raw 835 contents.
        source: A label for messages, e.g. the uploaded filename.

    Returns:
        The new session.
    """
    _expire()
    if len(_sessions) >= MAX_SESSIONS:
        oldest = min(_sessions.values(), key=lambda s: s.last_used)
        logger.warning("session store full, dropping %s", oldest.session_id)
        del _sessions[oldest.session_id]
    session = Session(session_id=uuid.uuid4().hex, text=text, source=source)
    _sessions[session.session_id] = session
    logger.info("session %s created from %s", session.session_id, source)
    return session


def get(session_id: str) -> Session | None:
    """Look up a session and mark it as just used.

    Args:
        session_id: The id the caller sent back.

    Returns:
        The session, or None if it is unknown or has expired.
    """
    _expire()
    session = _sessions.get(session_id)
    if session is None:
        return None
    session.last_used = time.time()
    return session


def owns_thread(session_id: str, thread_id: str) -> bool:
    """Say whether this session started this graph thread.

    Without this check any caller could resume any paused run by guessing a
    thread id, which on an approval gate means approving someone else's
    claims.

    Args:
        session_id: The session claiming the thread.
        thread_id: The thread it wants to resume.

    Returns:
        True only if that session started that thread.
    """
    session = get(session_id)
    return session is not None and thread_id in session.thread_ids


def _expire() -> None:
    """Drop sessions that have been idle longer than the TTL."""
    cutoff = time.time() - SESSION_TTL_SECONDS
    stale = [sid for sid, s in _sessions.items() if s.last_used < cutoff]
    for sid in stale:
        logger.info("session %s expired", sid)
        del _sessions[sid]


def clear() -> None:
    """Forget every session. For tests."""
    _sessions.clear()
