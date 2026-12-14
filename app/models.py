"""Dataclasses for a parsed 835 file.

Shape (spec C): File -> Payment -> Claim -> ServiceLine -> Adjustment.
PLB provider adjustments and reconcile() arrive in Step 6.

MONEY IS Decimal, NEVER float. 0.1 + 0.2 != 0.3 in binary floating
point, and reconcile() must prove that BPR equals the sum of the claim
payments exactly. Rounding noise would make a correct file look wrong.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal


@dataclass(frozen=True)
class Delimiters:
    """The four characters that separate an X12 file's parts.

    Read from the ISA segment, never assumed: a payer may use any
    characters, and files using "|" or "^" are common in the wild.
    """

    element: str  # between elements, e.g. "*"
    segment: str  # ends a segment, e.g. "~"
    component: str  # inside a composite element, from ISA16, e.g. ":"
    repetition: str  # repeats within one element, from ISA11, e.g. "^"


@dataclass(frozen=True)
class Party:
    """One named party from an N1 loop: the payer or the payee."""

    entity_code: str  # N101: "PR" payer, "PE" payee
    name: str  # N102
    id_qualifier: str | None = None  # N103
    identifier: str | None = None  # N104
    address_lines: tuple[str, ...] = ()  # N3
    city: str | None = None  # N401
    state: str | None = None  # N402
    postal_code: str | None = None  # N403


# CLP02 claim status code meaning "Denied" (x12sdk ClpSegment enum).
DENIED_STATUS = "4"

# NM101 entity identifier code for the patient on a claim.
PATIENT_ENTITY_CODE = "QC"


@dataclass(frozen=True)
class Adjustment:
    """One CAS adjustment: money the payer did not pay, and why.

    A CAS segment carries up to six of these. "level" records whether it
    was found at claim level or on a service line, because the two are
    reported separately and must not be double counted.
    """

    group_code: str  # CAS01: CO, PR, OA, PI
    reason_code: str  # CARC, e.g. "45"
    amount: Decimal
    quantity: Decimal | None = None
    level: Literal["claim", "line"] = "claim"


@dataclass(frozen=True)
class ServiceLine:
    """One SVC segment: a single procedure on a claim."""

    procedure_code: str  # SVC01 after the qualifier, e.g. "99203"
    procedure_qualifier: str | None = None  # SVC01 first component, e.g. "HC"
    charge_amount: Decimal = Decimal("0")  # SVC02
    paid_amount: Decimal = Decimal("0")  # SVC03
    revenue_code: str | None = None  # SVC04
    units_paid: Decimal | None = None  # SVC05
    adjustments: tuple[Adjustment, ...] = ()
    remark_codes: tuple[str, ...] = ()  # LQ02 on this line

    @property
    def unpaid_amount(self) -> Decimal:
        """Charged minus paid for this line."""
        return self.charge_amount - self.paid_amount


@dataclass(frozen=True)
class Claim:
    """One CLP loop: a single claim's adjudication."""

    claim_id: str  # CLP01, the practice's own claim number
    status_code: str  # CLP02: 1 primary, 4 denied...
    charge_amount: Decimal  # CLP03, what we billed
    paid_amount: Decimal  # CLP04, what the payer paid
    patient_responsibility: Decimal = Decimal("0")  # CLP05
    filing_indicator: str | None = None  # CLP06
    payer_control_number: str | None = None  # CLP07
    patient_name: str | None = None  # from NM1*QC
    patient_identifier: str | None = None  # NM109
    service_lines: tuple[ServiceLine, ...] = ()
    adjustments: tuple[Adjustment, ...] = ()  # claim level only
    remark_codes: tuple[str, ...] = ()  # LQ02 at claim level

    @property
    def is_denied(self) -> bool:
        """True when CLP02 says denied.

        Deliberately reads the status code rather than guessing from a
        zero payment: a $0 claim or a reversal can also pay nothing.
        """
        return self.status_code == DENIED_STATUS

    @property
    def unpaid_amount(self) -> Decimal:
        """Charged minus paid. The money at stake on this claim."""
        return self.charge_amount - self.paid_amount

    @property
    def all_adjustments(self) -> tuple[Adjustment, ...]:
        """Claim-level and line-level adjustments together.

        Both sides are re-wrapped in tuple() rather than concatenated as they
        are, because a Claim that has been through LangGraph's checkpointer
        comes back with lists: msgpack has one sequence type, so the tuples
        the parser built are restored as lists. Measured, not assumed.
        """
        line_level = tuple(a for line in self.service_lines for a in line.adjustments)
        return tuple(self.adjustments) + line_level


@dataclass(frozen=True)
class ProviderAdjustment:
    """One PLB entry: money moved outside any single claim.

    Examples: a withhold, an overpayment recovery, an interest payment.
    A NEGATIVE amount increases the cheque; a POSITIVE amount reduces
    it. That sign convention is why reconcile() SUBTRACTS the PLB total.
    """

    provider_identifier: str  # PLB01
    fiscal_period_date: str | None  # PLB02, CCYYMMDD
    reason_code: str  # e.g. "L6", "WO"
    amount: Decimal
    # PLB reason elements may be composite, e.g. "WO:PCN000002" carries
    # the claim the overpayment is being recovered from.
    reference_id: str | None = None


@dataclass(frozen=True)
class Payment:
    """One ST/SE transaction: a single payment with its claims.

    A payer may send several payments in one file, so a File holds many
    of these, each with its own trace number and dollar amount.
    """

    transaction_control_number: str  # ST02, matched by SE02
    trace_number: str  # TRN02, the cheque or EFT reference
    amount: Decimal  # BPR02, total actually paid
    payment_method: str | None = None  # BPR04: CHK, ACH, NON...
    credit_debit: str | None = None  # BPR03: C or D
    transaction_handling: str | None = None  # BPR01
    # BPR16 (EFT effective date) or DTM*405, as CCYYMMDD. None when the
    # file carries neither, which x12sdk's generated samples do not.
    payment_date: str | None = None
    payer: Party | None = None  # N1*PR
    payee: Party | None = None  # N1*PE
    claims: tuple[Claim, ...] = ()
    provider_adjustments: tuple[ProviderAdjustment, ...] = ()

    @property
    def claim_count(self) -> int:
        """How many claims this payment covers."""
        return len(self.claims)


@dataclass(frozen=True)
class Reconciliation:
    """Whether one payment's money adds up.

    BPR02 must equal sum(CLP04) - sum(PLB amounts).
    """

    trace_number: str
    bpr_amount: Decimal  # what the payer says it paid
    claims_paid_total: Decimal  # sum of CLP04
    provider_adjustment_total: Decimal  # sum of PLB amounts
    expected_amount: Decimal  # claims_paid_total - provider_adjustment_total
    difference: Decimal  # bpr_amount - expected_amount

    @property
    def balanced(self) -> bool:
        """True when the file adds up to the cent."""
        return self.difference == Decimal("0")

    def describe(self) -> str:
        """One readable line for a human or an LLM tool result."""
        if self.balanced:
            return (
                f"Payment {self.trace_number} balances: BPR {self.bpr_amount} "
                f"= claims {self.claims_paid_total} - PLB {self.provider_adjustment_total}"
            )
        return (
            f"Payment {self.trace_number} DOES NOT BALANCE: BPR says "
            f"{self.bpr_amount} but claims {self.claims_paid_total} minus PLB "
            f"{self.provider_adjustment_total} = {self.expected_amount} "
            f"(off by {self.difference})"
        )


@dataclass(frozen=True)
class File:
    """A whole 835 interchange: delimiters, version and its payments."""

    delimiters: Delimiters
    payments: tuple[Payment, ...]
    interchange_control_number: str | None = None  # ISA13
    version: str | None = None  # GS08, e.g. "005010X221A1"
    # Segment ids we met but do not handle. Spec C: ignore unknown
    # segments without failing, but record them so nothing is silently
    # dropped and we can see what a payer actually sends.
    ignored_segments: tuple[str, ...] = ()

    @property
    def total_paid(self) -> Decimal:
        """Sum of every payment's BPR amount."""
        return sum((p.amount for p in self.payments), Decimal("0"))

    def payment_by_trace(self, trace_number: str) -> Payment | None:
        """Find a payment by its TRN02 trace number, or None."""
        wanted = trace_number.strip()
        return next((p for p in self.payments if p.trace_number == wanted), None)
