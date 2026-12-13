"""Lookups over the X12 CAS code tables, plus the ACTIONABLE set.

Spec B's public interface. The verbatim x12.org data lives in
app/cas_tables.py and is re-exported here, so callers need only this
module. See cas_tables.py for source URLs, retrieval date and the
licence note.
"""

from app.cas_tables import (
    ACTIVE_GROUP_CODES,
    DISCONTINUED_GROUP_CODES,
    GROUP_CODES,
    REASON_CODES,
    TARGET_VERSION,
    GroupCode,
    ReasonCode,
)

__all__ = [
    "ACTIONABLE",
    "ACTIVE_GROUP_CODES",
    "DISCONTINUED_GROUP_CODES",
    "GROUP_CODES",
    "REASON_CODES",
    "TARGET_VERSION",
    "GroupCode",
    "ReasonCode",
    "group_code",
    "is_actionable",
    "is_valid_group_code",
    "reason_code",
]

# Codes the practice can act on: fix and resubmit, appeal, or chase
# another payer. Set fixed by spec B, not inferred from descriptions.
ACTIONABLE: frozenset[str] = frozenset(
    {"16", "18", "22", "27", "29", "50", "96", "97", "109", "197", "204"}
)


def _normalise_reason(code: str) -> str:
    """Strip padding and leading zeros so " 0097 " matches "97"."""
    return code.strip().lstrip("0") or "0"


def group_code(code: str) -> GroupCode | None:
    """Look up any group code we can describe, valid or discontinued.

    Returns None rather than raising: a real 835 may carry codes outside
    our table, and the parser must not fail on them. A discontinued code
    is returned, not hidden, so callers can explain it precisely.

    Args:
        code: Group code such as "CO". Case and spacing are normalised.

    Returns:
        The GroupCode, or None if we do not know it at all.
    """
    return GROUP_CODES.get(code.strip().upper())


def is_valid_group_code(code: str) -> bool:
    """Whether a group code is acceptable in a 005010 file.

    False for discontinued codes such as CR, and for codes we do not
    know. Treat False as a conformance problem with the file, not as a
    reason to stop parsing.

    Args:
        code: Group code such as "CO".

    Returns:
        True only if the code is in ACTIVE_GROUP_CODES.
    """
    return code.strip().upper() in ACTIVE_GROUP_CODES


def reason_code(code: str) -> ReasonCode | None:
    """Look up a CARC. Returns None for codes outside our table.

    Args:
        code: CARC such as "197". Leading zeros and spacing are stripped.

    Returns:
        The ReasonCode, or None if we do not know it.
    """
    return REASON_CODES.get(_normalise_reason(code))


def is_actionable(code: str) -> bool:
    """Whether a CARC is one the practice can do something about.

    False for unknown codes: we never recommend acting on an adjustment
    we cannot explain.

    Args:
        code: CARC such as "197".

    Returns:
        True if the code is in the ACTIONABLE set.
    """
    return _normalise_reason(code) in ACTIONABLE
