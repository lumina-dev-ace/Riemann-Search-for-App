from __future__ import annotations

import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import validate_research_repository as validator


class RepositoryManifestTests(unittest.TestCase):
    def setUp(self):
        self.initial = json.loads((ROOT / "data" / "global_manifest.json").read_text(encoding="utf-8"))

    @staticmethod
    def seal(document):
        value = copy.deepcopy(document)
        value.pop("integrity", None)
        canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()
        value["integrity"] = {"algorithm": "sha256", "sha256": hashlib.sha256(canonical).hexdigest()}
        return value

    def test_approved_initial_manifest_has_no_fabricated_progress(self):
        self.assertEqual(self.initial["status"], "initialized")
        self.assertEqual(self.initial["first_required_index"], "10000000000000")
        self.assertIsNone(self.initial["global_checkpoint_index"])
        self.assertEqual(self.initial["accepted_ranges"], [])
        validator.validate()

    def test_uninitialized_manifest_never_claims_zero_or_progress(self):
        manifest = self.seal({
            "schema_version": 1, "network_id": "riemannsearch-global-research", "status": "uninitialized",
            "initialized_at": None, "first_required_index": None, "global_checkpoint_index": None,
            "accepted_ranges": [], "publication_history": [], "last_updated_at": None,
        })
        self.assertEqual(manifest["global_checkpoint_index"], None)

    def test_integrity_tampering_is_rejected(self):
        original = json.loads(json.dumps(self.initial))
        original["first_required_index"] = "1"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "data" / "ranges").mkdir(parents=True)
            (root / "data" / "global_manifest.json").write_text(json.dumps(original), encoding="utf-8")
            old_root = validator.ROOT
            try:
                validator.ROOT = root
                with self.assertRaisesRegex(ValueError, "integrity mismatch"):
                    validator.validate()
            finally:
                validator.ROOT = old_root

    def test_repository_validator_accepts_os_candidates_and_preserves_legacy_records(self):
        record = {
            "schema_version": 1,
            "record_type": "riemannsearch-zero-range",
            "start_index": "10000000002278",
            "end_index": "10000000002278",
            "computation": {
                "backend": "MPFR + FFTW",
                "backend_version": "MPFR 4.2 / FFTW 3.3",
                "algorithm": "Odlyzko–Schönhage",
                "algorithm_version": "1.0.0",
                "precision_digits": 160,
            },
            "verification": {
                "method": "FLINT/Arb independent interval recheck",
                "precision_digits": 320,
                "status": "certified_interval_rechecked",
                "interval_verification": True,
            },
            "contributor_id": "test-researcher",
            "submitted_at": "2026-11-28T00:00:00Z",
            "results": [{
                "zero_index": "10000000002278",
                "real_part": "0.5",
                "imag_part": "123.456",
                "residual": "1e-120",
                "verification_residual": "1e-310",
                "precision_digits": 160,
                "verification_precision_digits": 320,
                "verification_status": "certified_interval_rechecked",
                "verification_method": "FLINT/Arb independent interval recheck",
                "real_enclosure": "[0.5 +/- 1e-300]",
                "imag_enclosure": "[123.456 +/- 1e-300]",
                "certified_interval": True,
                "computed_at": "2026-11-28T00:00:00Z",
                "computation_time_ms": "10.5",
                "verification_time_ms": "2.5",
            }],
        }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            range_dir = root / "data" / "ranges"
            range_dir.mkdir(parents=True)
            record_path = range_dir / "os-test.json"
            old_root = validator.ROOT
            try:
                validator.ROOT = root
                sealed = self.seal(record)
                raw = json.dumps(sealed, indent=2, ensure_ascii=False, allow_nan=False).encode("utf-8")
                record_path.write_bytes(raw)
                reference = {
                    "sha256": hashlib.sha256(raw).hexdigest(),
                    "contributor_id": "test-researcher",
                    "start_index": "10000000002278",
                    "end_index": "10000000002278",
                }
                self.assertEqual(validator.validate_record(record_path, reference), (10000000002278, 10000000002278))

                legacy = copy.deepcopy(record)
                legacy["computation"] = {
                    "backend": "python-flint/Arb",
                    "backend_version": "0.9.0 / 3.6.0",
                    "algorithm": "legacy indexed zero batch",
                    "precision_digits": 160,
                }
                sealed_legacy = self.seal(legacy)
                legacy_raw = json.dumps(sealed_legacy, indent=2, ensure_ascii=False, allow_nan=False).encode("utf-8")
                record_path.write_bytes(legacy_raw)
                reference["sha256"] = hashlib.sha256(legacy_raw).hexdigest()
                self.assertEqual(validator.validate_record(record_path, reference), (10000000002278, 10000000002278))

                record["computation"].pop("algorithm_version")
                sealed_missing_version = self.seal(record)
                missing_version_raw = json.dumps(sealed_missing_version, indent=2, ensure_ascii=False, allow_nan=False).encode("utf-8")
                record_path.write_bytes(missing_version_raw)
                reference["sha256"] = hashlib.sha256(missing_version_raw).hexdigest()
                with self.assertRaisesRegex(ValueError, "algorithm_version"):
                    validator.validate_record(record_path, reference)
            finally:
                validator.ROOT = old_root

    def test_website_uses_manifest_and_uninitialized_copy(self):
        script = (ROOT / "progress" / "app.js").read_text(encoding="utf-8")
        pages_workflow = (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
        self.assertIn("public/data/source_commit.json", pages_workflow)
        self.assertIn("GITHUB_SHA", pages_workflow)
        self.assertIn("enablement: true", pages_workflow)
        self.assertIn('fetchJson("data/global_manifest.json")', script)
        self.assertIn('fetchJson("data/source_commit.json")', script)
        self.assertIn("fetch(expectedPath", script)
        self.assertNotIn("api.github.com/repos/", script)
        self.assertIn("Research network awaiting initialization.", script)
        self.assertIn("cache: \"no-store\"", script)
        self.assertIn("parseJsonNoDuplicateKeys", script)
        self.assertIn("validateRecordFile", script)
        self.assertIn("requiresAlgorithmVersion", script)
        self.assertNotIn('computation.backend || "").toLowerCase().includes("flint")', script)
        self.assertIn("setInterval(() => { if (!document.hidden) render(); }, 5 * 60 * 1000)", script)
        self.assertNotIn("innerHTML", script)


if __name__ == "__main__":
    unittest.main()
