from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from research_network import ImportedCheckpoint, initial_manifest, seal_document
from services.contribution_api.app import (
    GitHubApi,
    GitHubAutoPublisher,
    SQLiteQuarantineStore,
    SQLiteRateLimiter,
    Settings,
    SubmissionConflict,
    anonymous_contributor_id,
    create_app,
    submission_fingerprint,
)
from services.contribution_api.verifier import FlintArbVerifier


FIRST = 10_000_000_000_000


def valid_record(start: int = FIRST) -> dict:
    return seal_document({
        "schema_version": 1,
        "record_type": "riemannsearch-zero-range",
        "start_index": str(start),
        "end_index": str(start),
        "computation": {
            "backend": "MPFR + FFTW",
            "backend_version": "test fixture",
            "algorithm": "Odlyzko–Schönhage",
            "algorithm_version": "test-1",
            "precision_digits": 160,
        },
        "verification": {
            "method": "FLINT/Arb interval recheck",
            "precision_digits": 320,
            "status": "certified_interval_rechecked",
            "interval_verification": True,
        },
        "contributor_id": "untrusted-local-label",
        "submitted_at": "2026-11-13T00:00:00Z",
        "results": [{
            "zero_index": str(start),
            "real_part": "0.5",
            "imag_part": "100.0",
            "residual": "1e-100",
            "verification_residual": "1e-200",
            "precision_digits": 160,
            "verification_precision_digits": 320,
            "verification_status": "certified_interval_rechecked",
            "verification_method": "FLINT/Arb interval recheck",
            "real_enclosure": "[0.5 +/- 1e-300]",
            "imag_enclosure": "[100 +/- 1e-300]",
            "certified_interval": True,
            "computed_at": "2026-11-13T00:00:00Z",
            "computation_time_ms": "1.0",
            "verification_time_ms": "1.0",
        }],
    })


class FakeLimiter:
    def __init__(self, allow=True):
        self.allow_result = allow
        self.calls = []

    def allow(self, key, limit, window_seconds=3600):
        self.calls.append((key, limit, window_seconds))
        return self.allow_result


class FakeQuarantineStore:
    def __init__(self):
        self.items = {}

    def save(self, submission_id, contributor_id, record, reason):
        self.items[submission_id] = {
            "contributor_id": contributor_id, "record": record, "reason": reason
        }

    def get(self, submission_id):
        item = self.items.get(submission_id)
        if not item:
            return None
        return {"submission_id": submission_id, "status": "quarantined", "reason": item["reason"]}


class FakeGitHubApi:
    def __init__(self):
        self.calls = []

    def request(self, method, path, token, body=None):
        self.calls.append((method, path, token, body))
        if method == "POST" and path.endswith("/access_tokens"):
            return {"token": "installation-token", "expires_at": "2099-01-01T00:00:00Z"}
        if method == "GET" and path == "/repos/lumina-dev-ace/Riemann-Search-for-App":
            return {"id": 731, "owner": {"login": "lumina-dev-ace"}, "default_branch": "main"}
        if method == "GET" and path.endswith("/git/ref/heads/main"):
            return {"object": {"sha": "a" * 40}}
        if method == "GET" and path.endswith("/git/commits/" + "a" * 40):
            return {"tree": {"sha": "b" * 40}}
        if method == "POST" and path.endswith("/git/blobs"):
            blob_count = len([call for call in self.calls if call[1].endswith("/git/blobs")])
            return {"sha": "c" * 40 if blob_count == 1 else "d" * 40}
        if method == "POST" and path.endswith("/git/trees"):
            return {"sha": "e" * 40}
        if method == "POST" and path.endswith("/git/commits"):
            return {"sha": "f" * 40}
        if method == "PATCH" and path.endswith("/git/refs/heads/main"):
            return {"ref": "refs/heads/main", "object": {"sha": "f" * 40}}
        raise AssertionError(f"Unexpected GitHub API request: {method} {path}")


class FakeReader:
    def __init__(self, manifest=None):
        self.manifest = manifest or initial_manifest(FIRST, initialized_at="2026-11-14T00:00:00Z")

    def fetch_latest_manifest(self):
        return ImportedCheckpoint(self.manifest, "a" * 40, "main", None, None, "2026-11-14T00:00:00Z")


class FakeVerifier:
    method = "python-flint/0.9.0 Arb test verifier"
    precision_digits = 320

    def attest(self, record):
        updated = dict(record)
        updated["results"] = [dict(row) for row in record["results"]]
        updated["verification"] = {
            "method": self.method,
            "precision_digits": self.precision_digits,
            "status": "certified_interval_rechecked",
            "interval_verification": True,
        }
        for row in updated["results"]:
            row["verification_method"] = self.method
            row["verification_precision_digits"] = self.precision_digits
            row["verification_status"] = "certified_interval_rechecked"
            row["certified_interval"] = True
            row["verification_residual"] = "1e-300"
        return seal_document(updated)


class FakePublisher:
    def __init__(self):
        self.calls = []

    def submit(self, record, contributor_id):
        self.calls.append((record, contributor_id))
        return {
            "status": "accepted",
            "publication": "published",
            "commit_sha": "a" * 40,
            "global_checkpoint_index": str(FIRST),
        }


class ContributionServiceTests(unittest.TestCase):
    def settings(self, database_path=":memory:", trust_cloudflare=False):
        return Settings(
            github_app_id="123",
            github_installation_id="456",
            github_private_key="test-only-not-used",
            service_secret="s" * 48,
            rate_limit_database=database_path,
            verification_precision_digits=320,
            max_range_results=128,
            trust_cloudflare_client_ip=trust_cloudflare,
        )

    def test_public_config_requires_no_contributor_sign_in(self):
        app = create_app(Settings())
        with TestClient(app) as client:
            self.assertEqual(client.get("/health").json()["contributions_enabled"], False)
            config = client.get("/v1/config").json()
            self.assertEqual(config["repository"], "lumina-dev-ace/Riemann-Search-for-App")
            self.assertFalse(config["authentication_required"])
            self.assertNotIn("github_app_client_id", config)
            self.assertNotIn("authorization_url", config)
            self.assertEqual(config["publication_mode"], "automatic_after_independent_arb_verification")

    def test_anonymous_contribution_needs_no_github_or_service_session(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = self.settings(str(Path(directory) / "service.sqlite3"))
            limiter = FakeLimiter()
            publisher = FakePublisher()
            quarantine = FakeQuarantineStore()
            app = create_app(settings, rate_limiter=limiter, publisher=publisher, quarantine_store=quarantine)
            with TestClient(app) as client:
                config = client.get("/v1/config").json()
                self.assertTrue(config["contributions_enabled"])
                self.assertFalse(config["authentication_required"])
                response = client.post("/v1/contributions", json={"record": valid_record()})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["status"], "accepted")
                self.assertTrue(publisher.calls[0][1].startswith("anonymous-"))
                self.assertTrue(any(call[0].startswith("address:") for call in limiter.calls))
                self.assertEqual(client.post("/v1/session", json={}).status_code, 404)

    def test_rate_limit_and_oversized_anonymous_submission_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = self.settings(str(Path(directory) / "service.sqlite3"))
            limiter = FakeLimiter(allow=False)
            app = create_app(settings, rate_limiter=limiter, publisher=FakePublisher())
            with TestClient(app) as client:
                self.assertEqual(client.post("/v1/contributions", json={"record": valid_record()}).status_code, 429)

            limiter = FakeLimiter()
            app = create_app(settings, rate_limiter=limiter, publisher=FakePublisher())
            with TestClient(app) as client:
                response = client.post(
                    "/v1/contributions",
                    content=b"{" + b" " * (4 * 1024 * 1024) + b"}",
                    headers={"Content-Type": "application/json"},
                )
                self.assertEqual(response.status_code, 413)

    def test_duplicate_json_keys_are_rejected_before_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = self.settings(str(Path(directory) / "service.sqlite3"))
            publisher = FakePublisher()
            app = create_app(
                settings,
                rate_limiter=FakeLimiter(),
                publisher=publisher,
                quarantine_store=FakeQuarantineStore(),
            )
            with TestClient(app) as client:
                response = client.post(
                    "/v1/contributions",
                    content='{"record": {}, "record": {}}',
                    headers={"Content-Type": "application/json"},
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(publisher.calls, [])

    def test_non_json_content_type_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = self.settings(str(Path(directory) / "service.sqlite3"))
            publisher = FakePublisher()
            app = create_app(settings, rate_limiter=FakeLimiter(), publisher=publisher)
            with TestClient(app) as client:
                response = client.post(
                    "/v1/contributions",
                    content='{"record": {}}',
                    headers={"Content-Type": "text/plain"},
                )
                self.assertEqual(response.status_code, 415)
                self.assertEqual(publisher.calls, [])

    def test_chunked_request_is_capped_without_content_length(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = self.settings(str(Path(directory) / "service.sqlite3"))
            publisher = FakePublisher()
            app = create_app(settings, rate_limiter=FakeLimiter(), publisher=publisher)
            chunks = iter((b'{"record":', b" " * (4 * 1024 * 1024), b"}"))
            with TestClient(app) as client:
                response = client.post(
                    "/v1/contributions",
                    content=chunks,
                    headers={"Content-Type": "application/json", "Transfer-Encoding": "chunked"},
                )
                self.assertEqual(response.status_code, 413)
                self.assertEqual(publisher.calls, [])

    def test_busy_verifier_rejects_new_work_without_queueing(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = self.settings(str(Path(directory) / "service.sqlite3"))
            publisher = FakePublisher()
            app = create_app(settings, rate_limiter=FakeLimiter(), publisher=publisher)
            self.assertTrue(app.state.verification_slot.acquire(blocking=False))
            try:
                with TestClient(app) as client:
                    response = client.post("/v1/contributions", json={"record": valid_record()})
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.headers.get("retry-after"), "30")
                self.assertEqual(publisher.calls, [])
            finally:
                app.state.verification_slot.release()

    def test_render_client_ip_uses_edge_header_not_spoofable_forwarded_for(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = self.settings(
                str(Path(directory) / "service.sqlite3"), trust_cloudflare=True
            )
            limiter = FakeLimiter()
            app = create_app(settings, rate_limiter=limiter, publisher=FakePublisher())
            with TestClient(app) as client:
                response = client.post(
                    "/v1/contributions",
                    json={"record": valid_record()},
                    headers={
                        "CF-Connecting-IP": "203.0.113.10",
                        "X-Forwarded-For": "198.51.100.77",
                    },
                )
                self.assertEqual(response.status_code, 200)
                self.assertIn(("address:203.0.113.10", 20, 3600), limiter.calls)
                self.assertNotIn(("address:198.51.100.77", 20, 3600), limiter.calls)

    def test_render_client_ip_mode_fails_closed_without_edge_header(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = self.settings(
                str(Path(directory) / "service.sqlite3"), trust_cloudflare=True
            )
            publisher = FakePublisher()
            app = create_app(settings, rate_limiter=FakeLimiter(), publisher=publisher)
            with TestClient(app) as client:
                response = client.post("/v1/contributions", json={"record": valid_record()})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(publisher.calls, [])

    def test_sqlite_rate_limiter_is_persistent_and_separates_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "rate.sqlite3")
            first = SQLiteRateLimiter(path, b"r" * 32)
            self.assertTrue(first.allow("address:127.0.0.1", 1))
            self.assertFalse(first.allow("address:127.0.0.1", 1))
            second = SQLiteRateLimiter(path, b"r" * 32)
            self.assertFalse(second.allow("address:127.0.0.1", 1))
            self.assertTrue(second.allow("address:127.0.0.2", 1))

    def test_quarantine_store_persists_uncertain_submissions(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "service.sqlite3")
            store = SQLiteQuarantineStore(path)
            store.save("a" * 64, "anonymous-test", valid_record(), "Arb enclosure mismatch")
            reopened = SQLiteQuarantineStore(path)
            item = reopened.get("a" * 64)
            self.assertEqual(item["status"], "quarantined")
            self.assertIn("enclosure mismatch", item["reason"])

    def test_anonymous_contributor_id_is_pseudonymous_and_stable_per_address(self):
        first = anonymous_contributor_id("192.0.2.10", "x" * 48)
        second = anonymous_contributor_id("192.0.2.10", "x" * 48)
        other = anonymous_contributor_id("192.0.2.11", "x" * 48)
        self.assertEqual(first, second)
        self.assertNotEqual(first, other)
        self.assertNotIn("192.0.2.10", first)

    def test_submission_fingerprint_ignores_server_assigned_identity_and_timestamp(self):
        record = valid_record()
        first = submission_fingerprint(record)
        record["contributor_id"] = "anonymous-other"
        record["submitted_at"] = "2026-12-01T00:00:00Z"
        record = seal_document({key: value for key, value in record.items() if key != "integrity"})
        self.assertEqual(first, submission_fingerprint(record))

    def test_github_app_publishes_directly_to_main_after_verification(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = self.settings(str(Path(directory) / "service.sqlite3"))
            api = FakeGitHubApi()
            publisher = GitHubAutoPublisher(
                settings, api=api, public_reader=FakeReader(), verifier=FakeVerifier()
            )
            from unittest.mock import patch
            with patch("services.contribution_api.app.jwt.encode", return_value="test-app-jwt"):
                result = publisher.submit(valid_record(), "anonymous-test")
            self.assertEqual(result["status"], "accepted")
            self.assertEqual(result["publication"], "published")
            self.assertEqual(result["global_checkpoint_index"], str(FIRST))
            methods = [(method, path) for method, path, _token, _body in api.calls]
            self.assertIn(("PATCH", "/repos/lumina-dev-ace/Riemann-Search-for-App/git/refs/heads/main"), methods)
            self.assertFalse(any("/pulls" in path for _method, path in methods))
            self.assertFalse(any(method == "POST" and path.endswith("/git/refs") for method, path in methods))
            token_request = next(body for method, path, _token, body in api.calls if path.endswith("/access_tokens"))
            self.assertEqual(token_request["repository_ids"], [731])
            self.assertEqual(token_request["permissions"], {"contents": "write"})
            update_body = next(body for method, path, _token, body in api.calls if method == "PATCH")
            self.assertFalse(update_body["force"])

    def test_stale_or_nonconsecutive_record_is_rejected_before_any_write(self):
        api = FakeGitHubApi()
        publisher = GitHubAutoPublisher(
            self.settings(), api=api, public_reader=FakeReader(), verifier=FakeVerifier()
        )
        with self.assertRaises(SubmissionConflict):
            publisher.submit(valid_record(FIRST + 1), "anonymous-test")
        self.assertFalse(any(method in ("POST", "PATCH") for method, _path, _token, _body in api.calls))


if __name__ == "__main__":
    unittest.main()
