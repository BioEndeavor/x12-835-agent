"""Segment reference for the 835: segment names and element meanings.

SOURCE - derived at import time from the pinned x12sdk package, not
written from memory and not transcribed by hand:
    x12sdk==3.2.0, module x12sdk.v5010.segments
    Implementation guide: 005010X221A1 (Health Care Claim Payment/Advice)

Why read the library instead of a web page: the Stedi 835 guide named in
our sources renders its tables in JavaScript, so it cannot be fetched as
text. x12sdk ships pydantic models whose docstrings carry the official
segment names and whose field order is the X12 element order, so it is a
version-locked source we already depend on. Deriving the table removes
all transcription risk: if x12sdk is upgraded, this reference follows.

Element names are the library's snake_case field names, title-cased for
reading. They are the official X12 element names in programmer form, so
"total_actual_provider_payment_amount" becomes "Total Actual Provider
Payment Amount".
"""

from dataclasses import dataclass

from x12sdk.v5010 import segments as _x12

# Segments spec B requires, in the order they appear in a real 835.
REQUIRED_SEGMENTS: tuple[str, ...] = (
    "ISA",
    "GS",
    "ST",
    "BPR",
    "TRN",
    "REF",
    "DTM",
    "N1",
    "N3",
    "N4",
    "PER",
    "LX",
    "CLP",
    "NM1",
    "SVC",
    "CAS",
    "LQ",
    "AMT",
    "PLB",
    "SE",
)

# Fields x12sdk adds for its own bookkeeping; not X12 elements.
_NON_ELEMENT_FIELDS = frozenset({"delimiters", "segment_name"})


@dataclass(frozen=True)
class SegmentInfo:
    """One segment: its official name and its element meanings."""

    segment_id: str
    name: str
    # elements[i] is the meaning of element i+1, e.g. elements[0] is BPR01.
    elements: tuple[str, ...]
    # Element ref -> {code: meaning}, e.g. "BPR04" -> {"CHK": "Check"}.
    code_values: dict[str, dict[str, str]]

    def element_name(self, position: int) -> str | None:
        """Meaning of a 1-based element position, or None if out of range."""
        if 1 <= position <= len(self.elements):
            return self.elements[position - 1]
        return None


def _humanise(field_name: str) -> str:
    """Turn a snake_case field name into a readable element name."""
    return field_name.replace("_", " ").title()


def _model_for(segment_id: str) -> type | None:
    """Find the x12sdk pydantic model for a segment id, e.g. BPR."""
    class_name = segment_id[0] + segment_id[1:].lower() + "Segment"
    return getattr(_x12, class_name, None)


def _code_values_for(model: type) -> dict[str, dict[str, str]]:
    """Extract code meanings from the model's inner Enum classes.

    x12sdk documents each Enum with "Code values for BPR04", which tells
    us which element the codes belong to.
    """
    found: dict[str, dict[str, str]] = {}
    for attr in vars(model).values():
        doc = getattr(attr, "__doc__", None) or ""
        if "Code values for" not in doc or not hasattr(attr, "__members__"):
            continue
        ref = doc.split("Code values for", 1)[1].strip().split()[0].strip(".:")
        found[ref] = {member.value: _humanise(name) for name, member in attr.__members__.items()}
    return found


def _build() -> dict[str, SegmentInfo]:
    """Build the reference table from x12sdk at import time.

    Raises:
        ValueError: If a segment spec B requires is absent from x12sdk,
            which would mean our pinned version no longer supports it.
    """
    table: dict[str, SegmentInfo] = {}
    for segment_id in REQUIRED_SEGMENTS:
        model = _model_for(segment_id)
        if model is None:
            raise ValueError(
                f"x12sdk has no model for segment {segment_id}; the pinned version may have changed"
            )
        elements = tuple(_humanise(f) for f in model.model_fields if f not in _NON_ELEMENT_FIELDS)
        name = (model.__doc__ or segment_id).strip().splitlines()[0].rstrip(".")
        table[segment_id] = SegmentInfo(segment_id, name, elements, _code_values_for(model))
    return table


SEGMENTS: dict[str, SegmentInfo] = _build()


def segment_info(segment_id: str) -> SegmentInfo | None:
    """Look up a segment. Returns None for segments outside our table.

    Args:
        segment_id: Segment id such as "BPR". Case is normalised.

    Returns:
        The SegmentInfo, or None if we do not cover that segment.
    """
    return SEGMENTS.get(segment_id.strip().upper())


def explain_segment(segment_text: str, element_separator: str = "*") -> str:
    """Label every element of one raw segment in plain English.

    Backs the MCP explain_segment tool. Never guesses: an element we
    have no name for is reported as unknown.

    Args:
        segment_text: One segment, e.g. "BPR*I*9848.21*C*CHK".
            A trailing segment terminator is ignored.
        element_separator: Delimiter from the ISA, "*" by default.

    Returns:
        A multi-line description, one line per element.

    Raises:
        ValueError: If the text is empty or has no segment id.
    """
    cleaned = segment_text.strip().rstrip("~").strip()
    if not cleaned:
        raise ValueError("empty segment text")

    parts = cleaned.split(element_separator)
    segment_id = parts[0].strip().upper()
    if not segment_id:
        raise ValueError(f"no segment id found in: {segment_text!r}")

    info = segment_info(segment_id)
    header = f"{segment_id} - {info.name}" if info else f"{segment_id} - not in our reference"
    lines = [header]

    for position, value in enumerate(parts[1:], start=1):
        ref = f"{segment_id}{position:02d}"
        meaning = info.element_name(position) if info else None
        label = meaning or "unknown element"
        line = f"  {ref} = {value!r}  ({label})"
        if info and value:
            code_meaning = info.code_values.get(ref, {}).get(value.strip().upper())
            if code_meaning:
                line += f" -> {code_meaning}"
        lines.append(line)
    return "\n".join(lines)
