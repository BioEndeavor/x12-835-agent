"""Generate the sample 835 files in samples/.

Run with:  python -m scripts.generate_samples

Synthetic data only, from x12sdk, with FIXED SEEDS so the files are
reproducible and contain no PHI. Never put a real remittance here.

WHY NOT generate_835() FOR EVERYTHING: verified across 40 files, it
emits only CLP02 = 1 (processed as primary) and never a denial, never
LQ remark codes, and no payment date (BPR always has 4 elements). Its
denial_rate argument changes which CARC codes appear, not the claim
status. So sample 3 is built from explicit ClaimSpecs instead, which is
spec C's "hand-edit one payment" done reproducibly.
"""

import logging
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from x12sdk.generate import (
    AdjustmentSpec,
    ClaimSpec,
    ProviderAdjustmentSpec,
    RemittanceSpec,
    ServiceLineSpec,
    build_835,
    generate_835,
    write_transactions,
)

logger = logging.getLogger(__name__)

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "samples"
SENDER = "SAMPLEPAYER"
RECEIVER = "SAMPLEPROV"

# Pinned so regenerating produces identical bytes. write_transactions()
# defaults `created` to datetime.now(), which stamps the ISA and GS with
# the generation time, making the files differ on every run. Caught by
# test_samples_are_reproducible.
CREATED = datetime(2026, 11, 30, 12, 0)

# Added by post-editing, because RemittanceSpec cannot express them.
PAYMENT_DATE = "20261130"  # BPR16, the EFT effective date
REMARK_CODE = "N130"  # LQ*HE, "consult plan benefit documents"


def _mixed_claims() -> list[ClaimSpec]:
    """The four cases spec C names, plus a claim for the $290 question.

    Returns:
        ClaimSpecs for: paid in full, PR-2 coinsurance, CO-197 denial,
        CO-45 underpayment, and a claim whose 290.00 unpaid amount is
        split across three reasons at two different group codes.
    """
    return [
        # 1. Paid in full. Nothing to do.
        ClaimSpec(
            charge=Decimal("200.00"),
            status="1",
            patient_control_number="PAID1001",
            lines=[ServiceLineSpec(charge=Decimal("200.00"), procedure="99213")],
        ),
        # 2. PR-2 coinsurance. Not a denial: bill the patient.
        ClaimSpec(
            charge=Decimal("300.00"),
            status="1",
            patient_control_number="COINS1002",
            lines=[
                ServiceLineSpec(
                    charge=Decimal("300.00"),
                    procedure="99214",
                    adjustments=[AdjustmentSpec(group="PR", reason="2", amount=Decimal("60.00"))],
                )
            ],
        ),
        # 3. CO-197 denial: prior authorisation absent. Actionable.
        #    LAB1003 is the claim id SPEC F's example question asks about.
        ClaimSpec(
            charge=Decimal("500.00"),
            status="4",
            patient_control_number="LAB1003",
            lines=[
                ServiceLineSpec(
                    charge=Decimal("500.00"),
                    procedure="70450",
                    adjustments=[
                        AdjustmentSpec(group="CO", reason="197", amount=Decimal("500.00"))
                    ],
                )
            ],
        ),
        # 4. CO-45 underpayment: contractual, write off.
        ClaimSpec(
            charge=Decimal("400.00"),
            status="1",
            patient_control_number="UNDER1004",
            lines=[
                ServiceLineSpec(
                    charge=Decimal("400.00"),
                    procedure="93000",
                    adjustments=[AdjustmentSpec(group="CO", reason="45", amount=Decimal("110.00"))],
                )
            ],
        ),
        # 5. 290.00 unpaid, split three ways across two group codes, so
        #    "where did the $290 go?" has a non-trivial answer.
        ClaimSpec(
            charge=Decimal("500.00"),
            status="1",
            patient_control_number="SPLIT1005",
            lines=[
                ServiceLineSpec(
                    charge=Decimal("500.00"),
                    procedure="80053",
                    adjustments=[
                        AdjustmentSpec(group="CO", reason="45", amount=Decimal("200.00")),
                        AdjustmentSpec(group="PR", reason="2", amount=Decimal("60.00")),
                        AdjustmentSpec(group="CO", reason="97", amount=Decimal("30.00")),
                    ],
                )
            ],
        ),
    ]


def _add_payment_date_and_remarks(text: str) -> str:
    """Post-edit a built file to add a BPR16 date and an LQ remark code.

    RemittanceSpec cannot express either, and x12sdk never generates
    them, so the parser's BPR16 and LQ paths would otherwise never be
    exercised by a sample file.

    Args:
        text: The generated interchange.

    Returns:
        The same file with BPR padded out to 16 elements and an LQ
        remark attached to the denied claim's service line.

    Raises:
        ValueError: If the expected BPR or denied-claim segments are
            absent, which would mean x12sdk's output changed.
    """
    lines = text.split("~")
    out = []
    bpr_done = False
    for segment in lines:
        stripped = segment.strip()
        if stripped.startswith("BPR*") and not bpr_done:
            parts = stripped.split("*")
            # Pad BPR05..BPR15 empty, then BPR16 = the date.
            parts += [""] * (16 - len(parts) + 1)
            parts[16] = PAYMENT_DATE
            out.append("\n" + "*".join(parts) if segment.startswith("\n") else "*".join(parts))
            bpr_done = True
            continue
        out.append(segment)
        # Attach a remark to the denied claim's line, AFTER its CAS:
        # the 835 line loop orders SVC, then CAS, then LQ.
        if stripped == "CAS*CO*197*500.00":
            out.append(f"\nLQ*HE*{REMARK_CODE}")

    if not bpr_done:
        raise ValueError("no BPR segment found to add a payment date to")
    result = "~".join(out)
    if f"LQ*HE*{REMARK_CODE}" not in result:
        raise ValueError("denied claim's CAS*CO*197 not found, so no LQ was added")
    return result


def build_samples() -> dict[str, str]:
    """Build all three sample files.

    Returns:
        Filename -> file contents.
    """
    # 1. A plain generated file, exactly as x12sdk produces it.
    basic = generate_835(
        seed=7, claims=3, payer_name="PLACEHOLDER HEALTH", payee_name="SAMPLE CLINIC"
    )

    # 2. Two ST/SE transactions in one interchange, so the parser's
    #    multi-payment grouping is exercised by a real file.
    first = build_835(
        RemittanceSpec(
            claims=[
                ClaimSpec(
                    charge=Decimal("250.00"),
                    status="1",
                    patient_control_number="MP-A-1",
                    lines=[ServiceLineSpec(charge=Decimal("250.00"), procedure="99213")],
                )
            ],
            payer_name="FIRST PAYER",
            payee_name="RIVERSIDE CLINIC",
        ),
        seed=11,
        control_number="0001",
    )
    second = build_835(
        RemittanceSpec(
            claims=[
                ClaimSpec(
                    charge=Decimal("180.00"),
                    status="1",
                    patient_control_number="MP-B-1",
                    lines=[
                        ServiceLineSpec(
                            charge=Decimal("180.00"),
                            procedure="85025",
                            adjustments=[
                                AdjustmentSpec(group="PR", reason="1", amount=Decimal("30.00"))
                            ],
                        )
                    ],
                )
            ],
            payer_name="SECOND PAYER",
            payee_name="RIVERSIDE CLINIC",
        ),
        seed=12,
        control_number="0002",
    )
    multi = write_transactions(
        [first, second],
        sender_id=SENDER,
        receiver_id=RECEIVER,
        interchange_control_number="000000002",
        created=CREATED,
    )

    # 3. The mixed file: the four spec C cases, a PLB, a payment date
    #    and a remark code.
    mixed_tx = build_835(
        RemittanceSpec(
            claims=_mixed_claims(),
            payer_name="SAMPLE MUTUAL",
            payee_name="RIVERSIDE CLINIC",
            provider_adjustments=[
                ProviderAdjustmentSpec(
                    reason="L6", amount=Decimal("-25.00"), identifier="1234567890"
                )
            ],
        ),
        seed=42,
        control_number="0001",
    )
    mixed = _add_payment_date_and_remarks(
        write_transactions(
            [mixed_tx],
            sender_id=SENDER,
            receiver_id=RECEIVER,
            interchange_control_number="000000003",
            created=CREATED,
        )
    )

    return {
        "sample_01_basic.835": basic,
        "sample_02_multi_payment.835": multi,
        "sample_03_mixed.835": mixed,
    }


def main() -> int:
    """Write the sample files to samples/. Returns a shell exit code."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    SAMPLES_DIR.mkdir(exist_ok=True)
    for name, text in build_samples().items():
        path = SAMPLES_DIR / name
        path.write_text(text)
        segments = len([s for s in text.split("~") if s.strip()])
        logger.info("wrote %-30s %4d segments", name, segments)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
