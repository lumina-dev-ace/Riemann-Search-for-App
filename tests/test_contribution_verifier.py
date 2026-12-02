from __future__ import annotations

import unittest

from flint import acb, arb, ctx
from research_network import seal_document
from services.contribution_api.verifier import FlintArbVerifier, VerificationRejected


def candidate_record(index: int = 1) -> dict:
    previous_dps = ctx.dps
    try:
        ctx.dps = 100
        zero = acb.zeta_zero(index)
        real_mid = zero.real.str(70, radius=False)
        imag_mid = zero.imag.str(70, radius=False)
        real_box = (zero.real + arb("0 +/- 1e-25")).str(70)
        imag_box = (zero.imag + arb("0 +/- 1e-25")).str(70)
    finally:
        ctx.dps = previous_dps
    return seal_document({
        "schema_version": 1,
        "record_type": "riemannsearch-zero-range",
        "start_index": str(index),
        "end_index": str(index),
        "computation": {
            "backend": "MPFR + FFTW",
            "backend_version": "test backend",
            "algorithm": "Odlyzko–Schönhage",
            "algorithm_version": "test-1",
            "precision_digits": 160,
        },
        "verification": {
            "method": "client-claimed Arb recheck",
            "precision_digits": 160,
            "status": "certified_interval_rechecked",
            "interval_verification": True,
        },
        "contributor_id": "untrusted",
        "submitted_at": "2026-12-01T00:00:00Z",
        "results": [{
            "zero_index": str(index),
            "real_part": real_mid,
            "imag_part": imag_mid,
            "residual": "1e-100",
            "verification_residual": "1e-100",
            "precision_digits": 160,
            "verification_precision_digits": 160,
            "verification_status": "certified_interval_rechecked",
            "verification_method": "client-claimed Arb recheck",
            "real_enclosure": real_box,
            "imag_enclosure": imag_box,
            "certified_interval": True,
            "computed_at": "2026-12-01T00:00:00Z",
            "computation_time_ms": "1.0",
            "verification_time_ms": "1.0",
        }],
    })


class FlintArbVerifierTests(unittest.TestCase):
    def test_independently_recomputes_and_attests_the_indexed_zero(self):
        verifier = FlintArbVerifier(precision_digits=200)
        result = verifier.attest(candidate_record(1))
        self.assertEqual(result["verification"]["precision_digits"], 200)
        self.assertIn("acb.zeta_zeros", result["verification"]["method"])
        row = result["results"][0]
        self.assertEqual(row["verification_precision_digits"], 200)
        self.assertEqual(row["verification_status"], "certified_interval_rechecked")
        self.assertTrue(row["certified_interval"])
        self.assertNotEqual(row["verification_method"], "client-claimed Arb recheck")

    def test_independently_recomputes_the_approved_first_global_index(self):
        first_global_index = 10_000_000_000_000
        record = candidate_record(first_global_index)
        verifier = FlintArbVerifier(precision_digits=320)
        result = verifier.attest(record)
        self.assertEqual(result["start_index"], str(first_global_index))
        self.assertEqual(result["end_index"], str(first_global_index))
        self.assertEqual(result["verification"]["precision_digits"], 320)
        self.assertTrue(result["results"][0]["certified_interval"])

    def test_wrong_index_location_is_rejected_even_when_client_claims_arb(self):
        record = candidate_record(1)
        second_zero = acb.zeta_zero(2)
        real_mid = second_zero.real.str(70, radius=False)
        imag_mid = second_zero.imag.str(70, radius=False)
        record["results"][0]["real_part"] = real_mid
        record["results"][0]["imag_part"] = imag_mid
        record["results"][0]["real_enclosure"] = f"{real_mid} +/- 1e-30"
        record["results"][0]["imag_enclosure"] = f"{imag_mid} +/- 1e-30"
        record = seal_document({key: value for key, value in record.items() if key != "integrity"})
        verifier = FlintArbVerifier(precision_digits=200)
        with self.assertRaises(VerificationRejected):
            verifier.attest(record)

    def test_overly_wide_enclosure_is_rejected(self):
        record = candidate_record(1)
        row = record["results"][0]
        row["imag_enclosure"] = f"{row['imag_part']} +/- 1e-10"
        record = seal_document({key: value for key, value in record.items() if key != "integrity"})
        verifier = FlintArbVerifier(precision_digits=200)
        with self.assertRaisesRegex(VerificationRejected, "too wide"):
            verifier.attest(record)


if __name__ == "__main__":
    unittest.main()
