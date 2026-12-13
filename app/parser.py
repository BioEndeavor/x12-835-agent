"""Parse an X12 835 remittance file by hand, with no X12 library.

Spec C. Step 4 covers the payment level: ISA, GS, ST/SE, BPR, TRN and
the N1 payer/payee loops. Claims arrive in Step 5.

Design rules:
  - Unknown segments are recorded and skipped, never fatal (spec C).
  - Malformed input raises ValueError naming the segment that failed.
"""

import logging

from app.models import Delimiters, File, Party, Payment
from app.parse_claims import parse_claims
from app.reconcile import parse_plb
from app.x12_reader import (
    element_at,
    elements,
    parse_delimiters,
    split_segments,
    to_money,
)

logger = logging.getLogger(__name__)

# ISA13 holds the interchange control number.
_ISA_CONTROL_NUMBER_ELEMENT = 13

# Segments this step understands.
_ENVELOPE = frozenset({"ISA", "GS", "ST", "SE", "GE", "IEA"})
_PAYMENT_LEVEL = frozenset({"BPR", "TRN", "N1", "N3", "N4", "PER", "REF", "DTM"})
# Claim-level segments. Step 5 parses these; skipped quietly for now so
# they are not misreported as unrecognised.
_CLAIM_LEVEL = frozenset({"LX", "CLP", "NM1", "SVC", "CAS", "LQ", "AMT", "PLB", "MIA", "MOA"})
_KNOWN = _ENVELOPE | _PAYMENT_LEVEL | _CLAIM_LEVEL

# N101 entity identifier codes we care about (spec C).
_PAYER = "PR"
_PAYEE = "PE"

# DTM01 qualifier for a production/payment date.
_DTM_PRODUCTION = "405"


def _parse_party(segs: list[list[str]], start: int) -> tuple[Party, int]:
    """Build a Party from an N1 segment and any N3/N4 that follow it.

    Args:
        segs: All segments of this payment, already split into elements.
        start: Index of the N1 segment.

    Returns:
        (party, index_after_the_loop).
    """
    n1 = segs[start]
    address: list[str] = []
    city = state = postal = None

    index = start + 1
    while index < len(segs) and segs[index][0] in {"N3", "N4"}:
        seg = segs[index]
        if seg[0] == "N3":
            address.extend(p for p in seg[1:3] if p)
        else:
            city, state, postal = (element_at(seg, 1), element_at(seg, 2), element_at(seg, 3))
        index += 1

    party = Party(
        entity_code=element_at(n1, 1) or "",
        name=element_at(n1, 2) or "",
        id_qualifier=element_at(n1, 3),
        identifier=element_at(n1, 4),
        address_lines=tuple(address),
        city=city,
        state=state,
        postal_code=postal,
    )
    return party, index


def _parse_payment(segs: list[list[str]], raw: list[str], delimiters: Delimiters) -> Payment:
    """Build one Payment, with its claims, from one ST/SE transaction.

    Args:
        segs: Segments split into elements, ST first and SE last.
        raw: The same segments as raw text, for error messages.
        delimiters: Delimiters, passed down for composite elements.

    Returns:
        The Payment.

    Raises:
        ValueError: If the required BPR or TRN is missing or malformed.
    """
    control_number = element_at(segs[0], 2) or ""
    plb: list = []
    bpr = trn = None
    payer = payee = None
    payment_date = None

    index = 0
    while index < len(segs):
        seg = segs[index]
        segment_id = seg[0]
        if segment_id == "BPR":
            bpr = (seg, raw[index])
        elif segment_id == "TRN":
            trn = seg
        elif segment_id == "DTM" and element_at(seg, 1) == _DTM_PRODUCTION:
            payment_date = element_at(seg, 2)
        elif segment_id == "PLB":
            plb.extend(parse_plb(seg, raw[index], delimiters.component))
        elif segment_id == "N1":
            party, index = _parse_party(segs, index)
            if party.entity_code == _PAYER:
                payer = party
            elif party.entity_code == _PAYEE:
                payee = party
            continue  # _parse_party already advanced past N3/N4
        index += 1

    if bpr is None:
        raise ValueError(f"payment {control_number!r} has no BPR segment (the amount paid)")
    if trn is None:
        raise ValueError(f"payment {control_number!r} has no TRN segment (the trace number)")

    bpr_parts, bpr_raw = bpr
    return Payment(
        transaction_control_number=control_number,
        trace_number=element_at(trn, 2) or "",
        amount=to_money(element_at(bpr_parts, 2), bpr_raw),
        transaction_handling=element_at(bpr_parts, 1),
        credit_debit=element_at(bpr_parts, 3),
        payment_method=element_at(bpr_parts, 4),
        # BPR16 is the EFT effective date; DTM*405 is the fallback.
        payment_date=element_at(bpr_parts, 16) or payment_date,
        payer=payer,
        payee=payee,
        claims=parse_claims(segs, raw, delimiters),
        provider_adjustments=tuple(plb),
    )


def parse(text: str) -> File:
    """Parse a whole 835 file into a File.

    Args:
        text: The file contents.

    Returns:
        The parsed File, with one Payment per ST/SE transaction.

    Raises:
        ValueError: If the ISA is unusable, an ST has no matching SE, or
            a payment is missing its BPR or TRN.
    """
    delimiters = parse_delimiters(text)
    raw_segments = split_segments(text, delimiters)
    if not raw_segments:
        raise ValueError("file contains no segments")

    all_parts = [elements(s, delimiters) for s in raw_segments]
    control_number = None
    version = None
    payments: list[Payment] = []
    ignored: list[str] = []

    open_start: int | None = None
    for index, parts in enumerate(all_parts):
        segment_id = parts[0]
        if segment_id == "ISA":
            control_number = element_at(parts, _ISA_CONTROL_NUMBER_ELEMENT)
        elif segment_id == "GS":
            version = element_at(parts, 8)
        elif segment_id == "ST":
            if open_start is not None:
                raise ValueError(f"ST at segment {index + 1} before the previous SE closed")
            open_start = index
        elif segment_id == "SE":
            if open_start is None:
                raise ValueError(f"SE with no matching ST: {raw_segments[index]}")
            payments.append(
                _parse_payment(
                    all_parts[open_start : index + 1],
                    raw_segments[open_start : index + 1],
                    delimiters,
                )
            )
            open_start = None
        elif segment_id not in _KNOWN:
            logger.debug("ignoring unknown segment %s", segment_id)
            ignored.append(segment_id)

    if open_start is not None:
        raise ValueError(f"ST {element_at(all_parts[open_start], 2)!r} has no closing SE segment")

    return File(
        delimiters=delimiters,
        payments=tuple(payments),
        interchange_control_number=control_number,
        version=version,
        ignored_segments=tuple(dict.fromkeys(ignored)),
    )
