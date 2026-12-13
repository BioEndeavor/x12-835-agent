"""Verbatim X12 reference data: group codes and reason codes (CARC).

Data only - no logic. Lookups and the ACTIONABLE set live in
app/cas_codes.py, which re-exports everything here.

SOURCES - descriptions are copied verbatim, never written from memory:
  Group codes: https://x12.org/codes/claim-adjustment-group-codes
  CARC:        https://x12.org/codes/claim-adjustment-reason-codes
  Retrieved:   2026-12-13

LICENCE NOTE: X12 states "All X12 work products are copyrighted." These
descriptions are X12 intellectual property, reproduced here for a
non-commercial learning project. x12sdk deliberately ships no code text
for this reason. Review before publishing this repository.

VERIFIED GAPS (per the accuracy rules, recorded rather than guessed):
  - CR is absent from the group-codes page. It appears only on the CARC
    page, which notes it must not be used with 005010 and up. Our files
    are 005010, so CR is NOT a valid group code here: it lives in
    DISCONTINUED_GROUP_CODES so that a file using it is reported as
    discontinued rather than unknown.
  - PI is worded differently on the two pages; both wordings are kept.
  - Several CARC entries carry extra "Usage:" guidance on the source
    page that is not reproduced here. DESCRIPTIONS ARE THE CODE TEXT
    ONLY, not the full usage notes.
"""

from dataclasses import dataclass

# X12 version our parser targets. CR is invalid at and above this version.
TARGET_VERSION = "005010"


@dataclass(frozen=True)
class GroupCode:
    """One claim adjustment group code: who absorbs the adjustment."""

    code: str
    description: str
    discontinued: bool = False
    note: str = ""


@dataclass(frozen=True)
class ReasonCode:
    """One CARC: why the adjustment was made."""

    code: str
    description: str
    start: str
    last_modified: str | None = None


# The four group codes valid in 005010.
# "These codes categorize a payment adjustment." (x12.org)
ACTIVE_GROUP_CODES: dict[str, GroupCode] = {
    g.code: g
    for g in (
        GroupCode("CO", "Contractual Obligation"),
        GroupCode("OA", "Other Adjustment"),
        GroupCode(
            "PI",
            "Payor Initiated Reduction",
            note='The CARC page words this "Payer Initiated Reductions".',
        ),
        GroupCode("PR", "Patient Responsibility"),
    )
}

# Kept out of the valid set but still recognisable, so a file carrying CR
# is reported as discontinued rather than as an unknown code.
DISCONTINUED_GROUP_CODES: dict[str, GroupCode] = {
    "CR": GroupCode(
        "CR",
        "Corrections and Reversal",
        discontinued=True,
        note="x12.org: not to be used with 005010 and up.",
    )
}

# Every code we can describe, valid or not. Use is_valid_group_code()
# to decide whether a code is acceptable in a 005010 file.
GROUP_CODES: dict[str, GroupCode] = {**ACTIVE_GROUP_CODES, **DISCONTINUED_GROUP_CODES}

# CARC: (code, description, start, last_modified). Descriptions verbatim.
_CARC: tuple[tuple[str, str, str, str | None], ...] = (
    ("1", "Deductible Amount", "01/01/1995", None),
    ("2", "Coinsurance Amount", "01/01/1995", None),
    ("3", "Co-payment Amount", "01/01/1995", None),
    ("4", "The procedure code is inconsistent with the modifier used.", "01/01/1995", "03/01/2020"),
    (
        "16",
        "Claim/service lacks information or has submission/billing error(s).",
        "01/01/1995",
        "03/01/2018",
    ),
    ("18", "Exact duplicate claim/service", "01/01/1995", "06/02/2013"),
    (
        "22",
        "This care may be covered by another payer per coordination of benefits.",
        "01/01/1995",
        "09/30/2007",
    ),
    (
        "23",
        "The impact of prior payer(s) adjudication including payments and/or adjustments.",
        "01/01/1995",
        "09/30/2012",
    ),
    ("27", "Expenses incurred after coverage terminated.", "01/01/1995", None),
    ("29", "The time limit for filing has expired.", "01/01/1995", None),
    (
        "45",
        "Charge exceeds fee schedule/maximum allowable or contracted/legislated fee arrangement.",
        "01/01/1995",
        "07/01/2017",
    ),
    (
        "50",
        "These are non-covered services because this is not deemed a 'medical "
        "necessity' by the payer.",
        "01/01/1995",
        "07/01/2017",
    ),
    (
        "59",
        "Processed based on multiple or concurrent procedure rules.",
        "01/01/1995",
        "07/01/2017",
    ),
    ("96", "Non-covered charge(s).", "01/01/1995", "07/01/2017"),
    (
        "97",
        "The benefit for this service is included in the payment/allowance for "
        "another service/procedure",
        "01/01/1995",
        "07/01/2017",
    ),
    (
        "109",
        "Claim/service not covered by this payer/contractor. You must send the "
        "claim/service to the correct payer/contractor.",
        "01/01/1995",
        "01/29/2012",
    ),
    (
        "119",
        "Benefit maximum for this time period or occurrence has been reached.",
        "01/01/1995",
        "02/29/2004",
    ),
    (
        "151",
        "Payment adjusted because the payer deems the information submitted does "
        "not support this many/frequency of services.",
        "10/31/2002",
        "01/27/2008",
    ),
    (
        "197",
        "Precertification/authorization/notification/pre-treatment absent.",
        "10/31/2006",
        "05/01/2018",
    ),
    (
        "204",
        "This service/equipment/drug is not covered under the patient's current benefit plan",
        "02/28/2007",
        None,
    ),
    ("253", "Sequestration - reduction in federal payment", "06/02/2013", "11/01/2013"),
)

REASON_CODES: dict[str, ReasonCode] = {
    code: ReasonCode(code, desc, start, modified) for code, desc, start, modified in _CARC
}
