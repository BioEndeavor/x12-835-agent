"""The one 835 file the MCP tools are currently working on.

WHY MODULE STATE: an MCP server is a long-running process that a client
connects to, and every tool call must see the same parsed file. Passing
the whole file into each tool would mean the model re-sending thousands
of segments per call, which is slow, expensive, and the main way numbers
get corrupted in transit. So the file is loaded once and the tools read
it by reference.

The file is held IN MEMORY only and never written to disk (spec G).
"""

import logging

from app.models import File, Payment
from app.parser import parse
from app.samples import DEFAULT_SAMPLE, read_sample

logger = logging.getLogger(__name__)

# The currently loaded file. None until something loads one.
_current: File | None = None
_source: str = "nothing loaded"


def load_text(text: str, source: str = "uploaded file") -> File:
    """Parse and hold an 835 file.

    Args:
        text: The raw 835 contents.
        source: A label for error messages, e.g. a sample filename.

    Returns:
        The parsed File.

    Raises:
        ValueError: If the text is not a parseable 835. The message
            names the segment that failed.
    """
    global _current, _source
    _current = parse(text)
    _source = source
    logger.info("loaded %s: %d payment(s)", source, len(_current.payments))
    return _current


def load_sample_file(name: str = DEFAULT_SAMPLE) -> File:
    """Load one of the bundled sample files.

    Args:
        name: Sample filename.

    Returns:
        The parsed File.

    Raises:
        ValueError: If the sample name is unknown or does not parse.
    """
    return load_text(read_sample(name), source=name)


def current() -> File:
    """The loaded file.

    Returns:
        The parsed File.

    Raises:
        ValueError: If nothing is loaded. Phrased for a human, because
            this message is what an LLM sees and repeats to the user.
    """
    if _current is None:
        raise ValueError("No 835 file is loaded. Call load_sample() first, or upload a file.")
    return _current


def payment_or_none(trace_no: str) -> Payment | str:
    """Find a payment by trace number, or return a readable error string.

    Every tool that takes a trace number needs the same two checks: is a
    file loaded, and does that trace number exist. Returning the error
    as a string rather than raising keeps tool bodies flat, and the
    message is written for a model to relay to a user.

    Args:
        trace_no: The payment's TRN02 trace number.

    Returns:
        The Payment, or an error message explaining what went wrong and
        which trace numbers the file does contain.
    """
    try:
        parsed = current()
    except ValueError as exc:
        return str(exc)

    payment = parsed.payment_by_trace(trace_no)
    if payment is None:
        known = ", ".join(p.trace_number for p in parsed.payments) or "none"
        return f"No payment with trace number {trace_no!r}. Trace numbers in this file: {known}."
    return payment


def source_name() -> str:
    """Label for whatever is currently loaded."""
    return _source


def reset() -> None:
    """Forget the loaded file. Used by tests and between sessions."""
    global _current, _source
    _current, _source = None, "nothing loaded"
