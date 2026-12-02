"""Anonymous contribution API with owner-configured GitHub App publishing.

Public synchronization remains unauthenticated. Contributors do not need GitHub
accounts. The server independently recomputes each submitted indexed zero with
FLINT/Arb before making one fast-forward-only update to the canonical branch.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import hmac
import ipaddress
import json
import os
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

import jwt
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from research_network import (
    GITHUB_API,
    REPOSITORY,
    GitHubResearchClient,
    ManifestValidationError,
    ResearchNetworkError,
    canonical_json_bytes,
    parse_json_bytes,
    seal_document,
    serialize_document,
    validate_manifest,
    validate_research_record,
)
from services.contribution_api.verifier import (
    FlintArbVerifier,
    VerificationRejected,
    VerificationUnavailable,
)


MAX_BODY_BYTES = 4 * 1024 * 1024
RATE_WINDOW_SECONDS = 60 * 60
MAX_SUBMISSIONS_PER_ADDRESS_PER_WINDOW = 20
MAX_QUARANTINE_ITEMS = 500
MAX_QUARANTINE_BODY_BYTES = 512 * 1024
QUARANTINE_RETENTION_SECONDS = 30 * 24 * 60 * 60
USER_AGENT = "RiemannSearch-Contribution-Service/2.0"
API_VERSION = "2022-11-28"


class ServiceConfigurationError(RuntimeError):
    """Raised when the owner-configured GitHub App cannot publish safely."""


class SubmissionConflict(ResearchNetworkError):
    """A stale or concurrent submission conflicts with the canonical checkpoint."""


def _env_int(name: str, default: int) -> int:
    value = os.environ.get(name, "").strip()
    if not value:
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc


@dataclass(frozen=True)
class Settings:
    github_app_id: str = ""
    github_installation_id: str = ""
    github_private_key: str = ""
    service_secret: str = ""
    rate_limit_database: str = ""
    verification_precision_digits: int = 320
    max_range_results: int = 128
    trust_cloudflare_client_ip: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        private_key = os.environ.get("RIEMANNSEARCH_GITHUB_APP_PRIVATE_KEY", "")
        key_path = os.environ.get("RIEMANNSEARCH_GITHUB_APP_PRIVATE_KEY_PATH", "")
        if not private_key and key_path:
            try:
                private_key = Path(key_path).read_text(encoding="utf-8")
            except OSError:
                private_key = ""
        return cls(
            github_app_id=os.environ.get("RIEMANNSEARCH_GITHUB_APP_ID", "").strip(),
            github_installation_id=os.environ.get("RIEMANNSEARCH_GITHUB_INSTALLATION_ID", "").strip(),
            github_private_key=private_key,
            service_secret=os.environ.get("RIEMANNSEARCH_SERVICE_SECRET", ""),
            rate_limit_database=os.environ.get(
                "RIEMANNSEARCH_RATE_LIMIT_DATABASE", "./contribution-service.sqlite3"
            ),
            verification_precision_digits=_env_int("RIEMANNSEARCH_VERIFICATION_PRECISION_DIGITS", 320),
            max_range_results=_env_int("RIEMANNSEARCH_MAX_RANGE_RESULTS", 128),
            trust_cloudflare_client_ip=os.environ.get(
                "RIEMANNSEARCH_TRUST_CLOUDFLARE_CLIENT_IP", "false"
            ).strip().casefold() in {"1", "true", "yes"},
        )

    @property
    def enabled(self) -> bool:
        return bool(
            self.github_app_id
            and self.github_installation_id
            and self.github_private_key
            and len(self.service_secret.encode("utf-8")) >= 32
            and self.rate_limit_database
            and 80 <= self.verification_precision_digits <= 1000
            and 1 <= self.max_range_results <= 128
        )


class SQLiteRateLimiter:
    """Durable fixed-window rate limiting; raw IP addresses are not stored."""

    def __init__(self, database_path: str, key_salt: bytes):
        if not database_path:
            raise ValueError("A persistent rate-limit database path is required")
        self.path = Path(database_path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.key_salt = key_salt
        with closing(self._connect()) as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS rate_buckets ("
                "fingerprint TEXT NOT NULL, window_start INTEGER NOT NULL, count INTEGER NOT NULL, "
                "PRIMARY KEY (fingerprint, window_start))"
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute("PRAGMA busy_timeout=10000")
        return connection

    def allow(self, key: str, limit: int, window_seconds: int = RATE_WINDOW_SECONDS) -> bool:
        now = int(time.time())
        bucket = now // window_seconds * window_seconds
        fingerprint = hmac.new(self.key_salt, key.encode("utf-8"), hashlib.sha256).hexdigest()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("DELETE FROM rate_buckets WHERE window_start < ?", (now - 2 * 86400,))
            row = connection.execute(
                "SELECT count FROM rate_buckets WHERE fingerprint=? AND window_start=?",
                (fingerprint, bucket),
            ).fetchone()
            count = int(row[0]) if row else 0
            if count >= limit:
                connection.execute("COMMIT")
                return False
            connection.execute(
                "INSERT INTO rate_buckets(fingerprint, window_start, count) VALUES(?,?,1) "
                "ON CONFLICT(fingerprint, window_start) DO UPDATE SET count=count+1",
                (fingerprint, bucket),
            )
            connection.execute("COMMIT")
            return True


class SQLiteQuarantineStore:
    """Keep bounded, private records for submissions that fail numerical verification."""

    def __init__(self, database_path: str):
        self.path = Path(database_path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS quarantined_submissions ("
                "submission_id TEXT PRIMARY KEY, contributor_id TEXT NOT NULL, "
                "reason TEXT NOT NULL, record_json TEXT NOT NULL, created_at TEXT NOT NULL, "
                "created_epoch INTEGER NOT NULL)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS quarantined_submissions_created "
                "ON quarantined_submissions(created_epoch)"
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute("PRAGMA busy_timeout=10000")
        return connection

    def save(
        self,
        submission_id: str,
        contributor_id: str,
        record: Mapping[str, Any],
        reason: str,
    ) -> None:
        serialized = json.dumps(record, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        if len(serialized.encode("utf-8")) > MAX_QUARANTINE_BODY_BYTES:
            serialized = json.dumps(
                {"truncated": True, "record_type": record.get("record_type"), "start_index": record.get("start_index"),
                 "end_index": record.get("end_index")},
                separators=(",", ":"),
            )
        now = int(time.time())
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM quarantined_submissions WHERE created_epoch < ?",
                (now - QUARANTINE_RETENTION_SECONDS,),
            )
            connection.execute(
                "INSERT OR IGNORE INTO quarantined_submissions "
                "(submission_id, contributor_id, reason, record_json, created_at, created_epoch) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (submission_id, contributor_id, reason[:1000], serialized, timestamp, now),
            )
            connection.execute(
                "DELETE FROM quarantined_submissions WHERE submission_id IN ("
                "SELECT submission_id FROM quarantined_submissions "
                "ORDER BY created_epoch DESC LIMIT -1 OFFSET ?)",
                (MAX_QUARANTINE_ITEMS,),
            )
            connection.execute("COMMIT")

    def get(self, submission_id: str) -> Optional[dict[str, Any]]:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT submission_id, reason, created_at FROM quarantined_submissions WHERE submission_id=?",
                (submission_id,),
            ).fetchone()
        if not row:
            return None
        return {"submission_id": row[0], "status": "quarantined", "reason": row[1], "created_at": row[2]}


def submission_fingerprint(record: Mapping[str, Any]) -> str:
    """Stable idempotency key independent of server-assigned contributor/time fields."""
    payload = copy.deepcopy(dict(record))
    for key in ("integrity", "contributor_id", "submitted_at"):
        payload.pop(key, None)
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def client_address(request: Request, *, trust_cloudflare: bool = False) -> str:
    """Resolve the client IP without trusting caller-controlled X-Forwarded-For."""
    if trust_cloudflare:
        forwarded = request.headers.get("cf-connecting-ip", "").strip()
        try:
            return str(ipaddress.ip_address(forwarded))
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="The trusted edge did not provide a valid CF-Connecting-IP address",
            ) from exc
    return request.client.host if request.client else "unknown"


def anonymous_contributor_id(address: str, service_secret: str) -> str:
    """Create a stable pseudonymous contributor label without storing an IP or GitHub identity."""
    digest = hmac.new(
        service_secret.encode("utf-8"), address.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return "anonymous-" + digest[:20]


class GitHubApi:
    def __init__(self, opener: Optional[Callable[..., Any]] = None):
        self.opener = opener or urllib.request.urlopen

    def request(
        self,
        method: str,
        path: str,
        token: Optional[str],
        body: Optional[Mapping[str, Any]] = None,
    ) -> dict[str, Any]:
        raw = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8") if body is not None else None
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            "Content-Type": "application/json",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(
            f"{GITHUB_API}{path}", data=raw, method=method, headers=headers
        )
        try:
            with self.opener(request, timeout=20) as response:
                result = response.read(8 * 1024 * 1024 + 1)
            if len(result) > 8 * 1024 * 1024:
                raise ResearchNetworkError("GitHub returned a response larger than the service limit")
            return json.loads(result) if result else {}
        except urllib.error.HTTPError as exc:
            if exc.code in (409, 422):
                raise SubmissionConflict("The canonical branch changed concurrently; synchronize and retry") from exc
            if exc.code in (401, 403):
                raise ServiceConfigurationError(
                    "The GitHub App installation lacks the repository permission or ruleset bypass required to publish"
                ) from exc
            raise ResearchNetworkError(f"GitHub publication returned HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ResearchNetworkError("Could not reach the GitHub publication API") from exc


class InstallationTokenProvider:
    """Mint short-lived, repository-scoped GitHub App installation tokens."""

    def __init__(self, settings: Settings, api: GitHubApi):
        self.settings = settings
        self.api = api
        self._token = ""
        self._expires_at = 0.0
        self._lock = threading.Lock()

    def get(self, repository_id: int) -> str:
        with self._lock:
            if self._token and time.time() < self._expires_at - 60:
                return self._token
            now = int(time.time())
            app_jwt = jwt.encode(
                {"iat": now - 30, "exp": now + 8 * 60, "iss": self.settings.github_app_id},
                self.settings.github_private_key,
                algorithm="RS256",
            )
            result = self.api.request(
                "POST",
                f"/app/installations/{urllib.parse.quote(self.settings.github_installation_id, safe='')}/access_tokens",
                app_jwt,
                {
                    "repository_ids": [int(repository_id)],
                    "permissions": {"contents": "write"},
                },
            )
            token = result.get("token")
            expires = result.get("expires_at")
            if not isinstance(token, str) or not token or not isinstance(expires, str):
                raise ServiceConfigurationError("GitHub did not issue a repository-scoped installation token")
            try:
                expiry = datetime.fromisoformat(expires.replace("Z", "+00:00")).timestamp()
            except ValueError as exc:
                raise ServiceConfigurationError("GitHub returned an invalid installation-token expiry") from exc
            self._token, self._expires_at = token, expiry
            return token


class GitHubAutoPublisher:
    """Publish only independently Arb-verified ranges through a fast-forward main update."""

    def __init__(
        self,
        settings: Settings,
        api: Optional[GitHubApi] = None,
        public_reader: Optional[GitHubResearchClient] = None,
        verifier: Optional[FlintArbVerifier] = None,
    ):
        self.settings = settings
        self.api = api or GitHubApi()
        self.public_reader = public_reader or GitHubResearchClient()
        self.verifier = verifier or FlintArbVerifier(
            settings.verification_precision_digits,
            max_results=settings.max_range_results,
        )
        self.installation_tokens = InstallationTokenProvider(settings, self.api)

    def _app_request(
        self,
        method: str,
        path: str,
        body: Optional[Mapping[str, Any]] = None,
        repository_id: Optional[int] = None,
    ) -> dict[str, Any]:
        if repository_id is None:
            repository_id = self.api.request("GET", f"/repos/{REPOSITORY}", None).get("id")
        if type(repository_id) is not int:
            raise ServiceConfigurationError("The contribution repository identity could not be resolved")
        return self.api.request(method, path, self.installation_tokens.get(repository_id), body)

    def submit(self, untrusted_record: Mapping[str, Any], contributor_id: str) -> dict[str, Any]:
        if not isinstance(untrusted_record, Mapping):
            raise ManifestValidationError("A research-range JSON object is required")
        fingerprint = submission_fingerprint(untrusted_record)
        record = copy.deepcopy(dict(untrusted_record))
        record["contributor_id"] = contributor_id
        record["submitted_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        record.pop("integrity", None)
        record = seal_document(record)
        start, end = validate_research_record(record)
        record_path = f"data/ranges/zero-{start}-{end}-{fingerprint[:24]}.json"

        imported = self.public_reader.fetch_latest_manifest()
        manifest = imported.manifest
        state = validate_manifest(manifest)

        # Idempotent retry: if the previous HTTP response was lost after GitHub
        # accepted the fast-forward update, return the already-published result.
        for accepted in manifest.get("accepted_ranges", []):
            if accepted.get("record_path") == record_path:
                return {
                    "status": "already_published",
                    "record_path": record_path,
                    "global_checkpoint_index": manifest.get("global_checkpoint_index"),
                    "commit_sha": imported.commit_sha,
                }

        expected = state.get("next_index")
        if expected is None:
            raise SubmissionConflict("The global research network has no available next index")
        if start != expected:
            raise SubmissionConflict(
                f"This proposal begins at {start:,}; the canonical network currently requires {expected:,}. "
                "Synchronize the latest checkpoint before submitting."
            )

        # Client verification labels are not trusted. This recomputes the exact
        # indexed zeros with server-side Arb and overwrites attestation metadata.
        record = self.verifier.attest(record)
        start, end = validate_research_record(record)
        if start != expected:
            raise SubmissionConflict("The canonical checkpoint changed during numerical verification")

        repo_meta = self.api.request("GET", f"/repos/{REPOSITORY}", None)
        repo_id = repo_meta.get("id")
        owner = (repo_meta.get("owner") or {}).get("login")
        branch = repo_meta.get("default_branch")
        if type(repo_id) is not int or not isinstance(owner, str) or not isinstance(branch, str):
            raise ServiceConfigurationError("The configured repository metadata is invalid")
        if imported.branch != branch:
            raise ServiceConfigurationError("Public synchronization and automatic publication resolved different branches")

        branch_ref_path = f"/repos/{REPOSITORY}/git/ref/heads/{urllib.parse.quote(branch, safe='')}"
        branch_update_path = f"/repos/{REPOSITORY}/git/refs/heads/{urllib.parse.quote(branch, safe='')}"
        refs_before = self.api.request("GET", branch_ref_path, None)
        head_sha = (refs_before.get("object") or {}).get("sha")
        if not isinstance(head_sha, str) or len(head_sha) not in (40, 64):
            raise ResearchNetworkError("GitHub returned an invalid canonical branch head")
        refs_after = self.api.request("GET", branch_ref_path, None)
        if (refs_after.get("object") or {}).get("sha") != head_sha:
            raise SubmissionConflict("The canonical branch changed during validation; synchronize and retry")

        record_bytes = serialize_document(record)
        record_sha = hashlib.sha256(record_bytes).hexdigest()
        now = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        updated_manifest = copy.deepcopy(manifest)
        updated_manifest.pop("integrity", None)
        updated_manifest["accepted_ranges"].append({
            "start_index": str(start),
            "end_index": str(end),
            "record_path": record_path,
            "sha256": record_sha,
            "verification_status": record["verification"]["status"],
            "contributor_id": contributor_id,
            "published_at": now,
        })
        updated_manifest["global_checkpoint_index"] = str(end)
        updated_manifest["last_updated_at"] = now
        updated_manifest["publication_history"].append({
            "published_at": now,
            "start_index": str(start),
            "end_index": str(end),
            "record_path": record_path,
            "contributor_id": contributor_id,
        })
        updated_manifest = seal_document(updated_manifest)
        validate_manifest(updated_manifest)
        manifest_bytes = serialize_document(updated_manifest)

        base_commit = self._app_request(
            "GET", f"/repos/{REPOSITORY}/git/commits/{head_sha}", repository_id=repo_id
        )
        base_tree = (base_commit.get("tree") or {}).get("sha")
        if not isinstance(base_tree, str):
            raise ResearchNetworkError("GitHub did not return the canonical base tree")
        record_blob = self._app_request(
            "POST",
            f"/repos/{REPOSITORY}/git/blobs",
            {"content": base64.b64encode(record_bytes).decode("ascii"), "encoding": "base64"},
            repo_id,
        )
        manifest_blob = self._app_request(
            "POST",
            f"/repos/{REPOSITORY}/git/blobs",
            {"content": base64.b64encode(manifest_bytes).decode("ascii"), "encoding": "base64"},
            repo_id,
        )
        tree = self._app_request(
            "POST",
            f"/repos/{REPOSITORY}/git/trees",
            {
                "base_tree": base_tree,
                "tree": [
                    {"path": record_path, "mode": "100644", "type": "blob", "sha": record_blob.get("sha")},
                    {"path": "data/global_manifest.json", "mode": "100644", "type": "blob", "sha": manifest_blob.get("sha")},
                ],
            },
            repo_id,
        )
        commit = self._app_request(
            "POST",
            f"/repos/{REPOSITORY}/git/commits",
            {
                "message": f"Automatically publish Arb-verified zero range {start}-{end}",
                "tree": tree.get("sha"),
                "parents": [head_sha],
            },
            repo_id,
        )
        commit_sha = commit.get("sha")
        if not isinstance(commit_sha, str):
            raise ResearchNetworkError("GitHub did not create the publication commit")

        # No proposal branch or manual PR is created. GitHub accepts only this
        # fast-forward update; a concurrent publisher wins and stale writes fail.
        self._app_request(
            "PATCH",
            branch_update_path,
            {"sha": commit_sha, "force": False},
            repo_id,
        )
        return {
            "status": "accepted",
            "publication": "published",
            "record_path": record_path,
            "record_sha256": record_sha,
            "commit_sha": commit_sha,
            "global_checkpoint_index": str(end),
            "verification_method": record["verification"]["method"],
            "verification_precision_digits": record["verification"]["precision_digits"],
        }


def create_app(
    settings: Optional[Settings] = None,
    *,
    github_api: Optional[GitHubApi] = None,
    rate_limiter: Optional[SQLiteRateLimiter] = None,
    publisher: Optional[GitHubAutoPublisher] = None,
    quarantine_store: Optional[SQLiteQuarantineStore] = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    app = FastAPI(title="RiemannSearch Contribution Service", version="2.0.0", docs_url=None, redoc_url=None)
    app.state.settings = settings
    app.state.github_api = github_api or GitHubApi()
    app.state.rate_limiter = rate_limiter
    app.state.quarantine_store = quarantine_store
    app.state.publisher = publisher
    app.state.verifier = None
    # Keep expensive indexed-zero verification bounded even during bursts.
    app.state.verification_slot = threading.BoundedSemaphore(value=1)
    app.state.enabled = False

    if settings.enabled:
        try:
            app.state.verifier = FlintArbVerifier(
                settings.verification_precision_digits,
                max_results=settings.max_range_results,
            )
            if app.state.rate_limiter is None:
                app.state.rate_limiter = SQLiteRateLimiter(
                    settings.rate_limit_database, settings.service_secret.encode("utf-8")
                )
            if app.state.quarantine_store is None:
                app.state.quarantine_store = SQLiteQuarantineStore(settings.rate_limit_database)
            if app.state.publisher is None:
                app.state.publisher = GitHubAutoPublisher(
                    settings, app.state.github_api, verifier=app.state.verifier
                )
            app.state.enabled = True
        except Exception:
            # Stay publicly readable but fail closed for contribution writes.
            app.state.enabled = False

    @app.middleware("http")
    async def request_size_limit(request: Request, call_next):
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > MAX_BODY_BYTES:
                    return JSONResponse({"detail": "Request exceeds the 4 MiB contribution limit"}, status_code=413)
            except ValueError:
                return JSONResponse({"detail": "Invalid Content-Length"}, status_code=400)
        return await call_next(request)

    def require_enabled():
        if not app.state.enabled or app.state.publisher is None or app.state.rate_limiter is None:
            raise HTTPException(status_code=503, detail="Automatic contributions are not configured")

    def limit(key: str, amount: int):
        limiter = app.state.rate_limiter
        if limiter is None or not limiter.allow(key, amount):
            raise HTTPException(status_code=429, detail="Contribution rate limit reached; retry later")

    @app.get("/health")
    def health():
        return {
            "status": "ok",
            "contributions_enabled": bool(app.state.enabled),
            "publication_mode": "automatic" if app.state.enabled else "disabled",
            "verification_engine": "python-flint/Arb" if app.state.verifier else None,
        }

    @app.get("/v1/config")
    def public_config():
        return {
            "repository": REPOSITORY,
            "contributions_enabled": bool(app.state.enabled),
            "authentication_required": False,
            "publication_mode": "automatic_after_independent_arb_verification",
            "verification_engine": "python-flint/Arb" if app.state.verifier else None,
            "verification_precision_digits": settings.verification_precision_digits if app.state.enabled else None,
            "max_range_results": settings.max_range_results if app.state.enabled else None,
        }

    @app.post("/v1/contributions")
    async def submit_contribution(request: Request):
        require_enabled()
        ip = client_address(request, trust_cloudflare=settings.trust_cloudflare_client_ip)
        limit("address:" + ip, MAX_SUBMISSIONS_PER_ADDRESS_PER_WINDOW)
        content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            raise HTTPException(status_code=415, detail="Content-Type must be application/json")

        # Consume the ASGI stream with a hard cap. Checking Content-Length alone
        # is insufficient because chunked requests may omit that header.
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_BODY_BYTES:
                raise HTTPException(status_code=413, detail="Contribution exceeds the 4 MiB request limit")
            body.extend(chunk)
        try:
            payload = parse_json_bytes(bytes(body))
        except ManifestValidationError as exc:
            raise HTTPException(status_code=400, detail="Invalid contribution JSON") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("record"), dict):
            raise HTTPException(status_code=400, detail="A research-range record is required")

        contributor_id = anonymous_contributor_id(ip, settings.service_secret)
        try:
            from starlette.concurrency import run_in_threadpool
            if not app.state.verification_slot.acquire(blocking=False):
                raise HTTPException(
                    status_code=503,
                    detail="The independent verification service is at capacity; retry shortly",
                    headers={"Retry-After": "30"},
                )
            try:
                result = await run_in_threadpool(
                    app.state.publisher.submit, payload["record"], contributor_id
                )
            finally:
                app.state.verification_slot.release()
        except VerificationRejected as exc:
            submission_id = submission_fingerprint(payload["record"])
            if app.state.quarantine_store is not None:
                app.state.quarantine_store.save(submission_id, contributor_id, payload["record"], str(exc))
            return JSONResponse(
                {
                    "status": "quarantined",
                    "submission_id": submission_id,
                    "reason": str(exc),
                    "published": False,
                },
                status_code=202,
            )
        except SubmissionConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except VerificationUnavailable:
            raise HTTPException(status_code=503, detail="Independent Arb verification is temporarily unavailable; nothing was published")
        except ManifestValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except ServiceConfigurationError:
            raise HTTPException(status_code=503, detail="The owner-configured GitHub publisher is temporarily unavailable")
        except ResearchNetworkError:
            # Keep internal exception messages out of public responses. The
            # underlying cause may contain request/response or stack details.
            raise HTTPException(
                status_code=502,
                detail="The research publication service encountered an internal error; nothing was published",
            ) from None
        return result

    @app.get("/v1/submissions/{submission_id}")
    def submission_status(submission_id: str):
        if len(submission_id) != 64 or any(char not in "0123456789abcdef" for char in submission_id):
            raise HTTPException(status_code=404, detail="Submission not found")
        store = app.state.quarantine_store
        item = store.get(submission_id) if store is not None else None
        if item is None:
            raise HTTPException(status_code=404, detail="Submission not found")
        return item

    return app


app = create_app()
