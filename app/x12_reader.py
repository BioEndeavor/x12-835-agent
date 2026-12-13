"""Low-level X12 text handling: delimiters, segments, elements, money.

No 835 knowledge lives here - this layer only turns bytes into
segments and elements. app/parser.py builds the 835 meaning on top.

Delimiters are READ FROM THE ISA, never assumed: a payer may use any
characters, and "|" or "^" files are common in the wild.
"""

import logging
from decimal import Decimal, InvalidOperation

from app.models import Delimiters

logger = logging.getLogger(__name__)

# The ISA is fixed-format: the element separator is always the 4th
# character, and ISA16 is always exactly one character wide, so the
# segment terminator is whatever follows it.
_ELEMENT_SEPARATOR_INDEX = 3
_ISA_REPETITION_ELEMENT = 11
_ISA_COMPONENT_ELEMENT = 16
_ISA_CONTROL_NUMBER_ELEMENT = 13


def parse_delimiters(text: str) -> Delimiters:
    """Read the four X12 delimiters out of the ISA segment.

    Args:
        text: The whole file, starting at the ISA.

    Returns:
        The Delimiters this file uses.

    Raises:
        ValueError: If the file does not start with a usable ISA.
    """
    stripped = text.lstrip()
    if not stripped.startswith("ISA"):
        head = stripped[:40]
        raise ValueError(f"file does not start with an ISA segment, got: {head!r}")
    if len(stripped) <= _ELEMENT_SEPARATOR_INDEX:
        raise ValueError("file is truncated inside the ISA segment")

    element = stripped[_ELEMENT_SEPARATOR_INDEX]
    parts = stripped.split(element)
    if len(parts) <= _ISA_COMPONENT_ELEMENT:
        raise ValueError(
            f"ISA has {len(parts) - 1} elements, expected at least "
            f"{_ISA_COMPONENT_ELEMENT}: {stripped[:60]!r}"
        )

    isa16 = parts[_ISA_COMPONENT_ELEMENT]
    if len(isa16) < 2:
        raise ValueError(f"cannot find the segment terminator after ISA16: {isa16!r}")

    return Delimiters(
        element=element,
        segment=isa16[1],
        component=isa16[0],
        repetition=parts[_ISA_REPETITION_ELEMENT],
    )


def split_segments(text: str, delimiters: Delimiters) -> list[str]:
    """Split a file into segments, dropping blank ones.

    Files often put a newline after each terminator for readability, so
    every segment is stripped.

    Args:
        text: The whole file.
        delimiters: Delimiters from parse_delimiters().

    Returns:
        Segment strings in file order, without terminators.
    """
    raw = text.split(delimiters.segment)
    return [s for s in (part.strip() for part in raw) if s]


def elements(segment: str, delimiters: Delimiters) -> list[str]:
    """Split one segment into [segment_id, element01, element02, ...].

    Args:
        segment: One segment without its terminator.
        delimiters: Delimiters from parse_delimiters().

    Returns:
        The segment id followed by its elements, all stripped.
    """
    return [part.strip() for part in segment.split(delimiters.element)]


def element_at(parts: list[str], position: int) -> str | None:
    """Read a 1-based element, or None if absent or empty.

    X12 omits trailing elements rather than padding them, so a short
    segment is normal and must not be an IndexError.
    """
    if position < len(parts) and parts[position]:
        return parts[position]
    return None


def to_money(value: str | None, segment: str) -> Decimal:
    """Convert an X12 amount to Decimal.

    Args:
        value: The raw element text.
        segment: The segment it came from, for the error message.

    Returns:
        The amount, or Decimal("0") when the element is absent.

    Raises:
        ValueError: If the text is not a number.
    """
    if value is None:
        return Decimal("0")
    try:
        return Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"not a valid amount {value!r} in segment: {segment}") from exc
