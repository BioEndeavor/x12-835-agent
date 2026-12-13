"""Step 5 tests: claims, service lines, adjustments and remark codes.

The generator never emits LQ, and its CAS segments always carry exactly
one adjustment, so the hard cases use a hand-built file.
"""

from decimal import Decimal

import pytest
from x12sdk.generate import generate_835

from app import parser
from app.parse_claims import parse_cas

# One payment, four claims, covering the cases spec C names:
#  CLAIM-A paid in full, no adjustments
#  CLAIM-B PR coinsurance at claim level (CAS before any SVC)
#  CLAIM-C denied, CO-197, with claim-level and line-level remarks
#  CLAIM-D one CAS carrying all six adjustments
RICH = (
    "ISA*00*          *00*          *30*PAYER          *30*PROVIDER       "
    "*260101*1200*^*00501*000000001*0*T*:~\n"
    "GS*HP*PAYER*PROVIDER*20260101*1200*1*X*005010X221A1~\n"
    "ST*835*0001~\n"
    "BPR*I*1000.00*C*CHK~\n"
    "TRN*1*TRACE-1*999~\n"
    "N1*PR*BIG PAYER~\n"
    "N1*PE*OUR CLINIC*XX*1234567890~\n"
    "LX*1~\n"
    # paid in full
    "CLP*CLAIM-A*1*200.00*200.00*0*CH*AAA~\n"
    "NM1*QC*1*SMITH*ALICE****MI*MEM-A~\n"
    "SVC*HC:99213*200.00*200.00**1~\n"
    # claim-level CAS: appears BEFORE any SVC
    "CLP*CLAIM-B*1*300.00*250.00*50.00*CH*BBB~\n"
    "NM1*QC*1*JONES*BOB****MI*MEM-B~\n"
    "CAS*PR*2*50.00~\n"
    "SVC*HC:99214*300.00*250.00**1~\n"
    # denied, with remarks at both levels
    "CLP*CLAIM-C*4*500.00*0.00*0.00*CH*CCC~\n"
    "NM1*QC*1*BROWN*CAROL****MI*MEM-C~\n"
    "CAS*CO*197*500.00~\n"
    "LQ*HE*N130~\n"
    "SVC*HC:70450*500.00*0.00**1~\n"
    "LQ*HE*M127~\n"
    # six adjustments in one CAS
    "CLP*CLAIM-D*1*600.00*300.00*0*CH*DDD~\n"
    "CAS*CO*45*100.00*1*50*50.00*2*96*40.00**97*30.00**29*50.00**16*30.00~\n"
    "SE*20*0001~\n"
    "GE*1*1~\n"
    "IEA*1*000000001~"
)


def _claims() -> dict:
    """Parse RICH and index its claims by id."""
    payment = parser.parse(RICH).payments[0]
    return {c.claim_id: c for c in payment.claims}


def test_claims_are_attached_to_their_payment() -> None:
    """Spec C: group claims per payment."""
    payment = parser.parse(RICH).payments[0]
    assert payment.claim_count == 4
    assert [c.claim_id for c in payment.claims] == [
        "CLAIM-A",
        "CLAIM-B",
        "CLAIM-C",
        "CLAIM-D",
    ]


def test_clp_money_fields() -> None:
    """CLP03 billed, CLP04 paid, CLP05 patient responsibility."""
    c = _claims()["CLAIM-B"]
    assert c.charge_amount == Decimal("300.00")
    assert c.paid_amount == Decimal("250.00")
    assert c.patient_responsibility == Decimal("50.00")
    assert c.unpaid_amount == Decimal("50.00")
    assert c.payer_control_number == "BBB"


def test_patient_name_comes_from_nm1_qc() -> None:
    """NM103 is the last name, NM104 the first; NM109 the member id."""
    c = _claims()["CLAIM-A"]
    assert c.patient_name == "ALICE SMITH"
    assert c.patient_identifier == "MEM-A"


def test_denial_is_read_from_the_status_code() -> None:
    """CLP02 == 4 means denied; paid 0.00 alone is not the test."""
    claims = _claims()
    assert claims["CLAIM-C"].is_denied is True
    assert claims["CLAIM-C"].paid_amount == Decimal("0.00")
    assert claims["CLAIM-A"].is_denied is False


def test_cas_before_any_svc_is_claim_level() -> None:
    """THE RULE, first half: a CAS before the first SVC belongs to the claim."""
    c = _claims()["CLAIM-B"]
    assert len(c.adjustments) == 1
    adj = c.adjustments[0]
    assert (adj.group_code, adj.reason_code, adj.amount) == ("PR", "2", Decimal("50.00"))
    assert adj.level == "claim"
    assert c.service_lines[0].adjustments == ()  # not attached to the line


def test_cas_after_an_svc_belongs_to_that_line() -> None:
    """THE RULE, second half, checked on real generated output."""
    payment = parser.parse(generate_835(seed=7, claims=2)).payments[0]
    claim = payment.claims[1]  # has three lines, only the first adjusted
    adjusted = [ln for ln in claim.service_lines if ln.adjustments]
    assert len(adjusted) == 1
    assert adjusted[0].procedure_code == "85025"
    assert adjusted[0].adjustments[0].level == "line"
    assert all(a.level == "line" for a in adjusted[0].adjustments)


def test_one_cas_can_carry_six_adjustments() -> None:
    """Spec C: up to 6 per segment. The generator never emits more than 1."""
    c = _claims()["CLAIM-D"]
    assert len(c.adjustments) == 6
    assert [a.reason_code for a in c.adjustments] == ["45", "50", "96", "97", "29", "16"]
    assert sum(a.amount for a in c.adjustments) == Decimal("300.00")
    # CLP03 - CLP04 must equal the adjustments exactly.
    assert c.unpaid_amount == Decimal("300.00")


def test_quantities_are_read_where_present() -> None:
    """The third element of a triplet is a quantity, not money."""
    c = _claims()["CLAIM-D"]
    assert c.adjustments[0].quantity == Decimal("1")
    assert c.adjustments[1].quantity == Decimal("2")
    assert c.adjustments[2].quantity is None  # element left empty


def test_remark_codes_land_at_the_right_level() -> None:
    """LQ before an SVC is claim-level; after one, line-level."""
    c = _claims()["CLAIM-C"]
    assert c.remark_codes == ("N130",)
    assert c.service_lines[0].remark_codes == ("M127",)


def test_service_line_procedure_is_split_on_the_component_separator() -> None:
    """SVC01 "HC:99213" is qualifier HC, procedure 99213."""
    line = _claims()["CLAIM-A"].service_lines[0]
    assert line.procedure_qualifier == "HC"
    assert line.procedure_code == "99213"
    assert line.units_paid == Decimal("1")


def test_all_adjustments_combines_both_levels() -> None:
    """Used later to explain where every dollar went."""
    c = _claims()["CLAIM-C"]
    assert len(c.adjustments) == 1  # claim level
    assert len(c.all_adjustments) == 1  # no line-level ones here
    generated = parser.parse(generate_835(seed=7, claims=2)).payments[0].claims[0]
    assert len(generated.all_adjustments) == 1
    assert generated.all_adjustments[0].level == "line"


def test_claims_parse_from_generated_files() -> None:
    """Spec C: a test that we parse x12sdk files correctly."""
    for seed in (1, 5, 9, 13):
        payment = parser.parse(generate_835(seed=seed, claims=3)).payments[0]
        assert payment.claim_count == 3
        for c in payment.claims:
            assert c.claim_id
            assert c.service_lines
            # Every adjustment must be attributed to one level or the other.
            assert all(a.level in {"claim", "line"} for a in c.all_adjustments)


def test_parse_cas_rejects_a_missing_group_code() -> None:
    """Bad input names the segment (coding standards)."""
    with pytest.raises(ValueError, match="no group code"):
        parse_cas(["CAS", "", "45", "10.00"], "CAS**45*10.00", "claim")


def test_parse_cas_rejects_a_group_code_with_no_adjustments() -> None:
    """A CAS carrying nothing is malformed, not an empty list."""
    with pytest.raises(ValueError, match="no adjustments"):
        parse_cas(["CAS", "CO"], "CAS*CO", "claim")


def test_claim_segments_outside_a_claim_are_errors() -> None:
    """An SVC with no CLP open means the file is malformed."""
    broken = RICH.replace("CLP*CLAIM-A*1*200.00*200.00*0*CH*AAA~\n", "")
    with pytest.raises(ValueError, match="outside any claim"):
        parser.parse(broken)


def test_a_clp_without_a_claim_id_is_an_error() -> None:
    """We cannot report on a claim we cannot name."""
    broken = RICH.replace("CLP*CLAIM-A*1*", "CLP**1*")
    with pytest.raises(ValueError, match="no claim id"):
        parser.parse(broken)
