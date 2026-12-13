"""Step 4 tests: delimiters and the payment level.

Covers x12sdk-generated files, hand-built edge cases, and the error
messages a bad file must produce.
"""

from decimal import Decimal

import pytest
from x12sdk.generate import generate_835

from app import parser
from app.models import Delimiters

# A minimal two-payment file with non-default delimiters, to prove the
# parser reads them from the ISA instead of assuming "*" and "~".
PIPE_ISA = (
    "ISA|00|          |00|          |30|PAYER          |30|PROVIDER       "
    "|260101|1200|^|00501|000000042|0|T|:+"
)
TWO_PAYMENTS = (
    PIPE_ISA + "\n"
    "GS|HP|PAYER|PROVIDER|20260101|1200|1|X|005010X221A1+\n"
    "ST|835|0001+\n"
    "BPR|I|100.00|C|ACH+\n"
    "TRN|1|TRACE-A|999+\n"
    "N1|PR|FIRST PAYER+\n"
    "N3|1 MAIN ST|SUITE 2+\n"
    "N4|SPRINGFIELD|IL|62701+\n"
    "N1|PE|OUR CLINIC|XX|1234567890+\n"
    "SE|7|0001+\n"
    "ST|835|0002+\n"
    "BPR|I|250.50|C|CHK+\n"
    "TRN|1|TRACE-B|888+\n"
    "DTM|405|20261130+\n"
    "N1|PR|SECOND PAYER+\n"
    "SE|5|0002+\n"
    "GE|2|1+\n"
    "IEA|1|000000042+"
)


def test_delimiters_are_read_from_the_isa() -> None:
    """Default delimiters, taken from a real generated file."""
    d = parser.parse_delimiters(generate_835(seed=3, claims=1))
    assert d == Delimiters(element="*", segment="~", component=":", repetition="^")


def test_unusual_delimiters_are_honoured() -> None:
    """A payer using "|" and "+" must parse exactly as well."""
    d = parser.parse_delimiters(TWO_PAYMENTS)
    assert d.element == "|"
    assert d.segment == "+"
    assert d.component == ":"


def test_delimiters_reject_a_non_isa_file() -> None:
    """A clear error naming what we actually got."""
    with pytest.raises(ValueError, match="does not start with an ISA"):
        parser.parse_delimiters("GS*HP*A*B~")


def test_delimiters_reject_a_truncated_isa() -> None:
    """Half an ISA must fail loudly, not silently mis-split."""
    with pytest.raises(ValueError, match="ISA"):
        parser.parse_delimiters("ISA*00*  *00*  ~")


def test_parses_a_generated_file() -> None:
    """x12sdk output is parsed correctly end to end (spec C)."""
    f = parser.parse(generate_835(seed=7, claims=2))
    assert f.version == "005010X221A1"
    assert f.interchange_control_number == "000000001"
    assert len(f.payments) == 1

    p = f.payments[0]
    assert p.trace_number == "0922121677"
    assert p.amount == Decimal("1734.53")
    assert p.payment_method == "CHK"
    assert p.credit_debit == "C"
    assert p.payer.name == "PLACEHOLDER HEALTH"
    assert p.payee.name == "SAMPLE CLINIC"
    assert p.payee.identifier == "1260181593"


def test_amounts_are_decimal_not_float() -> None:
    """Money must be exact; reconcile() depends on it."""
    f = parser.parse(generate_835(seed=7, claims=1))
    assert isinstance(f.payments[0].amount, Decimal)


def test_several_st_se_transactions_become_several_payments() -> None:
    """Spec C: one file can contain several ST/SE transactions."""
    f = parser.parse(TWO_PAYMENTS)
    assert len(f.payments) == 2
    assert [p.trace_number for p in f.payments] == ["TRACE-A", "TRACE-B"]
    assert [p.amount for p in f.payments] == [Decimal("100.00"), Decimal("250.50")]
    assert f.total_paid == Decimal("350.50")


def test_payer_and_payee_are_told_apart_by_n101() -> None:
    """PR is the payer, PE is the payee; address lines attach to the N1."""
    p = parser.parse(TWO_PAYMENTS).payments[0]
    assert p.payer.name == "FIRST PAYER"
    assert p.payer.address_lines == ("1 MAIN ST", "SUITE 2")
    assert (p.payer.city, p.payer.state, p.payer.postal_code) == ("SPRINGFIELD", "IL", "62701")
    assert p.payee.name == "OUR CLINIC"
    assert p.payee.identifier == "1234567890"


def test_a_payment_without_a_payee_is_still_parsed() -> None:
    """The second payment has only an N1*PR; payee must be None, not an error."""
    p = parser.parse(TWO_PAYMENTS).payments[1]
    assert p.payer.name == "SECOND PAYER"
    assert p.payee is None


def test_payment_date_comes_from_dtm_405_when_bpr16_is_absent() -> None:
    """Generated files carry neither; a real file may carry either."""
    payments = parser.parse(TWO_PAYMENTS).payments
    assert payments[0].payment_date is None  # no BPR16, no DTM
    assert payments[1].payment_date == "20261130"  # from DTM*405


def test_generated_files_have_no_payment_date() -> None:
    """Recorded fact, not an assumption: x12sdk emits no BPR16 or DTM."""
    f = parser.parse(generate_835(seed=11, claims=2))
    assert f.payments[0].payment_date is None


def test_lookup_by_trace_number() -> None:
    """Backs the MCP get_payment(trace_no) tool in Step 9."""
    f = parser.parse(TWO_PAYMENTS)
    assert f.payment_by_trace("TRACE-B").amount == Decimal("250.50")
    assert f.payment_by_trace("NOPE") is None


def test_unknown_segments_are_ignored_but_recorded() -> None:
    """Spec C: never fail on an unknown segment; do not drop it silently."""
    text = TWO_PAYMENTS.replace("GE|2|1+", "ZZZ|mystery+\nQQQ|other+\nGE|2|1+")
    f = parser.parse(text)
    assert len(f.payments) == 2  # parsing continued
    assert set(f.ignored_segments) == {"ZZZ", "QQQ"}


def test_claim_segments_are_not_reported_as_unknown() -> None:
    """CLP/SVC/CAS are known but deferred to Step 5, not 'unrecognised'."""
    f = parser.parse(generate_835(seed=7, claims=2))
    assert f.ignored_segments == ()


def test_missing_bpr_names_the_payment() -> None:
    """Bad input raises a clear ValueError (coding standards)."""
    text = TWO_PAYMENTS.replace("BPR|I|100.00|C|ACH+\n", "")
    with pytest.raises(ValueError, match="no BPR segment"):
        parser.parse(text)


def test_missing_trn_names_the_payment() -> None:
    """Same for the trace number."""
    text = TWO_PAYMENTS.replace("TRN|1|TRACE-A|999+\n", "")
    with pytest.raises(ValueError, match="no TRN segment"):
        parser.parse(text)


def test_unclosed_st_is_an_error() -> None:
    """An ST with no SE means a truncated file."""
    text = TWO_PAYMENTS.replace("SE|5|0002+\n", "")
    with pytest.raises(ValueError, match="no closing SE"):
        parser.parse(text)


def test_se_without_st_is_an_error() -> None:
    """And the reverse."""
    text = TWO_PAYMENTS.replace("ST|835|0001+\n", "")
    with pytest.raises(ValueError, match="SE with no matching ST"):
        parser.parse(text)


def test_a_non_numeric_amount_names_the_segment() -> None:
    """The error must quote the segment that failed, per the standards."""
    text = TWO_PAYMENTS.replace("BPR|I|100.00|C|ACH+", "BPR|I|ABC|C|ACH+")
    with pytest.raises(ValueError, match="not a valid amount"):
        parser.parse(text)
