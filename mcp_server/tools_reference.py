"""Reference tools: explain a CARC code, explain a raw segment.

These need no loaded file - they answer from the code tables and the
segment reference, so the model can look something up at any time.
"""

import logging

from app import cas_codes as cc
from app.segments import explain_segment as explain_segment_text
from mcp_server.app import mcp

logger = logging.getLogger(__name__)


@mcp.tool()
def explain_code(code: str) -> str:
    """Explain an X12 adjustment code in plain English.

    Accepts either a claim adjustment group code (CO, PR, OA, PI, CR) or
    a claim adjustment reason code (CARC) such as 197.

    Args:
        code: The code to explain, e.g. "197", "CO", "PR".

    Returns:
        The official description, whether it is actionable, and for
        group codes whether it is still valid in X12 005010. Says
        plainly when a code is not in our table rather than guessing.
    """
    cleaned = code.strip().upper()

    group = cc.group_code(cleaned)
    if group is not None:
        validity = (
            f"DISCONTINUED - {group.note}"
            if group.discontinued
            else f"valid in X12 {cc.TARGET_VERSION}"
        )
        return (
            f"Group code {group.code}: {group.description}.\n"
            f"  Status: {validity}\n"
            "  A group code says WHO absorbs the adjustment. CO is written "
            "off under contract, PR is billed to the patient."
        )

    reason = cc.reason_code(cleaned)
    if reason is not None:
        actionable = cc.is_actionable(cleaned)
        advice = (
            "ACTIONABLE: the payer's decision may change if the practice acts "
            "(correct and resubmit, obtain authorisation, or appeal)."
            if actionable
            else "Not actionable: nothing the practice does will change this. "
            "Bill the responsible party or write it off."
        )
        return (
            f"CARC {reason.code}: {reason.description}\n"
            f"  In use since {reason.start}"
            + (f", last modified {reason.last_modified}" if reason.last_modified else "")
            + f"\n  {advice}"
        )

    return (
        f"Code {code!r} is not in our reference table. We hold "
        f"{len(cc.REASON_CODES)} common CARC codes and the group codes "
        f"{', '.join(sorted(cc.GROUP_CODES))}. X12 publishes hundreds more at "
        "https://x12.org/codes - do not guess at its meaning."
    )


@mcp.tool()
def explain_segment(segment_text: str, element_separator: str = "*") -> str:
    """Explain one raw X12 segment, element by element.

    Use this whenever asked what a segment or element means. Never guess
    at element positions: this tool reads them from the X12 005010X221A1
    definitions.

    Args:
        segment_text: One segment, e.g. "BPR*I*965.00*C*CHK". A trailing
            segment terminator is ignored.
        element_separator: The delimiter, taken from the file's ISA.
            Defaults to "*", which most files use.

    Returns:
        The segment's official name, then one line per element with its
        meaning and, where known, what its code value means.
    """
    try:
        return explain_segment_text(segment_text, element_separator)
    except ValueError as exc:
        return f"Could not read that segment: {exc}"
