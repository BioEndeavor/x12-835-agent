"""Parse the claim level of an 835: CLP, NM1*QC, SVC, CAS and LQ.

Spec C. Lives apart from app/parser.py to keep both files small.

THE CENTRAL RULE: a CAS segment's meaning depends on what came before
it. Between a CLP and the first SVC, a CAS is a claim-level adjustment.
After an SVC, it belongs to that service line. Getting this wrong
double counts money or attributes it to the wrong procedure, so the
parser tracks "are we inside a service line yet" as it walks.
"""

import logging
from decimal import Decimal

from app.models import PATIENT_ENTITY_CODE, Adjustment, Claim, Delimiters, ServiceLine
from app.x12_reader import element_at, to_money

logger = logging.getLogger(__name__)

# A CAS carries up to 6 adjustments as (reason, amount, quantity)
# triplets starting at CAS02: (2,3,4), (5,6,7) ... (17,18,19).
_MAX_ADJUSTMENTS_PER_CAS = 6
_FIRST_ADJUSTMENT_ELEMENT = 2
_ELEMENTS_PER_ADJUSTMENT = 3


def parse_cas(parts: list[str], raw: str, level: str) -> list[Adjustment]:
    """Read every adjustment out of one CAS segment.

    Args:
        parts: The CAS segment split into elements.
        raw: The raw segment text, for error messages.
        level: "claim" or "line", recorded on each Adjustment.

    Returns:
        One Adjustment per populated triplet, in segment order.

    Raises:
        ValueError: If the group code is missing or an amount is not a
            number.
    """
    group_code = element_at(parts, 1)
    if not group_code:
        raise ValueError(f"CAS segment has no group code (CAS01): {raw}")

    adjustments: list[Adjustment] = []
    for n in range(_MAX_ADJUSTMENTS_PER_CAS):
        base = _FIRST_ADJUSTMENT_ELEMENT + n * _ELEMENTS_PER_ADJUSTMENT
        reason = element_at(parts, base)
        if reason is None:
            continue  # triplet not used; later ones may still be
        raw_quantity = element_at(parts, base + 2)
        adjustments.append(
            Adjustment(
                group_code=group_code,
                reason_code=reason,
                amount=to_money(element_at(parts, base + 1), raw),
                quantity=to_money(raw_quantity, raw) if raw_quantity else None,
                level=level,  # type: ignore[arg-type]
            )
        )

    if not adjustments:
        raise ValueError(f"CAS segment has a group code but no adjustments: {raw}")
    return adjustments


def _split_procedure(value: str | None, delimiters: Delimiters) -> tuple[str, str | None]:
    """Split SVC01, e.g. "HC:99203", into (procedure_code, qualifier).

    Args:
        value: The raw SVC01 text.
        delimiters: Delimiters, for the component separator.

    Returns:
        (procedure_code, qualifier). Qualifier is None if absent.
    """
    if not value:
        return "", None
    components = value.split(delimiters.component)
    if len(components) == 1:
        return components[0], None
    return components[1], components[0]


def _build_line(
    parts: list[str],
    raw: str,
    delimiters: Delimiters,
    adjustments: list[Adjustment],
    remarks: list[str],
) -> ServiceLine:
    """Assemble a ServiceLine from its SVC plus trailing CAS and LQ."""
    code, qualifier = _split_procedure(element_at(parts, 1), delimiters)
    units = element_at(parts, 5)
    return ServiceLine(
        procedure_code=code,
        procedure_qualifier=qualifier,
        charge_amount=to_money(element_at(parts, 2), raw),
        paid_amount=to_money(element_at(parts, 3), raw),
        revenue_code=element_at(parts, 4),
        units_paid=Decimal(units) if units else None,
        adjustments=tuple(adjustments),
        remark_codes=tuple(remarks),
    )


def parse_claims(
    segs: list[list[str]],
    raw: list[str],
    delimiters: Delimiters,
) -> tuple[Claim, ...]:
    """Walk one payment's segments and build its claims.

    Args:
        segs: The payment's segments split into elements, in file order.
        raw: The same segments as raw text, for error messages.
        delimiters: Delimiters, for composite elements.

    Returns:
        One Claim per CLP, in file order.

    Raises:
        ValueError: If a CLP is malformed, or a SVC/CAS/LQ appears with
            no CLP open.
    """
    claims: list[Claim] = []

    # State for the claim currently being built.
    clp: list[str] | None = None
    clp_raw = ""
    patient_name: str | None = None
    patient_id: str | None = None
    claim_adjustments: list[Adjustment] = []
    claim_remarks: list[str] = []
    lines: list[ServiceLine] = []

    # State for the service line currently being built. None means we
    # are still between the CLP and its first SVC, so a CAS here is a
    # claim-level adjustment.
    svc: list[str] | None = None
    svc_raw = ""
    line_adjustments: list[Adjustment] = []
    line_remarks: list[str] = []

    def close_line() -> None:
        """Finish the open service line, if any."""
        nonlocal svc, svc_raw, line_adjustments, line_remarks
        if svc is not None:
            lines.append(_build_line(svc, svc_raw, delimiters, line_adjustments, line_remarks))
        svc, svc_raw, line_adjustments, line_remarks = None, "", [], []

    def close_claim() -> None:
        """Finish the open claim, if any."""
        nonlocal clp, clp_raw, patient_name, patient_id
        nonlocal claim_adjustments, claim_remarks, lines
        close_line()
        if clp is not None:
            claims.append(
                Claim(
                    claim_id=element_at(clp, 1) or "",
                    status_code=element_at(clp, 2) or "",
                    charge_amount=to_money(element_at(clp, 3), clp_raw),
                    paid_amount=to_money(element_at(clp, 4), clp_raw),
                    patient_responsibility=to_money(element_at(clp, 5), clp_raw),
                    filing_indicator=element_at(clp, 6),
                    payer_control_number=element_at(clp, 7),
                    patient_name=patient_name,
                    patient_identifier=patient_id,
                    service_lines=tuple(lines),
                    adjustments=tuple(claim_adjustments),
                    remark_codes=tuple(claim_remarks),
                )
            )
        clp, clp_raw, patient_name, patient_id = None, "", None, None
        claim_adjustments, claim_remarks, lines = [], [], []

    for parts, text in zip(segs, raw, strict=True):
        segment_id = parts[0]

        if segment_id == "CLP":
            close_claim()  # a new CLP ends the previous claim
            if not element_at(parts, 1):
                raise ValueError(f"CLP segment has no claim id (CLP01): {text}")
            clp, clp_raw = parts, text

        elif segment_id == "NM1" and element_at(parts, 1) == PATIENT_ENTITY_CODE:
            if clp is None:
                raise ValueError(f"NM1*QC patient outside any claim: {text}")
            last, first = element_at(parts, 3), element_at(parts, 4)
            patient_name = " ".join(p for p in (first, last) if p) or None
            patient_id = element_at(parts, 9)

        elif segment_id == "SVC":
            if clp is None:
                raise ValueError(f"SVC service line outside any claim: {text}")
            close_line()  # a new SVC ends the previous line
            svc, svc_raw = parts, text

        elif segment_id == "CAS":
            if clp is None:
                raise ValueError(f"CAS adjustment outside any claim: {text}")
            # THE RULE: inside a service line it is line-level,
            # otherwise it belongs to the claim.
            if svc is not None:
                line_adjustments.extend(parse_cas(parts, text, "line"))
            else:
                claim_adjustments.extend(parse_cas(parts, text, "claim"))

        elif segment_id == "LQ":
            remark = element_at(parts, 2)
            if remark is None:
                logger.debug("LQ with no remark code: %s", text)
            elif svc is not None:
                line_remarks.append(remark)
            elif clp is not None:
                claim_remarks.append(remark)
            else:
                raise ValueError(f"LQ remark code outside any claim: {text}")

        elif segment_id in {"SE", "PLB", "LX"}:
            # LX starts a new batch, PLB and SE end the claim section.
            close_claim()

    close_claim()  # in case the payment ended without SE
    return tuple(claims)
