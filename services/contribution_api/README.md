# RiemannSearch automatic contribution service

This service is the single server-side GitHub integration for the RiemannSearch research network. It is not required for public synchronization or local computation. It becomes available only after the repository owner configures the GitHub App, server secrets, and persistent storage.

## Contributor experience

Contributors do not need GitHub accounts, GitHub Device Flow, personal access tokens, or individual service sessions. They POST a research range to `/v1/contributions` without an Authorization header.

The service enforces a 4 MiB streaming request-body limit, requires JSON, rejects duplicate JSON keys, rate-limits by client address, and assigns a pseudonymous contributor ID. It validates the record and independently recomputes its indexed zeros with python-flint/Arb. It accepts only narrow submitted enclosures that contain the server-recomputed Arb zeros. Client verification labels and residuals are not trusted; server verification metadata and residuals replace them. Expensive verification is bounded to one active submission per service instance; excess requests receive HTTP 503 with `Retry-After` rather than accumulating an unbounded work queue.

A valid consecutive range is published through one non-forced fast-forward update to the canonical branch. No proposal branch, pull request, manual approval, or contributor GitHub sign-in is involved. A duplicate retry is idempotent. Failed numerical comparisons are stored in a bounded, time-limited quarantine and are never published. If verification or GitHub is unavailable, the API fails closed.

## Owner-only GitHub setup

Create and install a GitHub App on only `lumina-dev-ace/Riemann-Search-for-App`.

Required permissions:
- Repository metadata: read-only default.
- Repository contents: read and write.

Do not grant Pull requests, Actions, administration, or user-account permissions.

Because the service fast-forwards the canonical branch directly, add this exact GitHub App as a bypass actor to the `main` ruleset that otherwise blocks direct updates. Keep force pushes disabled. The service implementation only writes the range file and canonical manifest paths.

Configure the following server environment variables:

- `RIEMANNSEARCH_GITHUB_APP_ID`
- `RIEMANNSEARCH_GITHUB_INSTALLATION_ID`
- `RIEMANNSEARCH_GITHUB_APP_PRIVATE_KEY` (or protected `RIEMANNSEARCH_GITHUB_APP_PRIVATE_KEY_PATH`)
- `RIEMANNSEARCH_SERVICE_SECRET` (at least 32 random bytes)
- `RIEMANNSEARCH_RATE_LIMIT_DATABASE` (persistent SQLite path)
- `RIEMANNSEARCH_VERIFICATION_PRECISION_DIGITS` (default 320; range 80–1000)
- `RIEMANNSEARCH_MAX_RANGE_RESULTS` (default 128; range 1–128)

Never put the App private key or service secret in the desktop app or Git repository.

## Run

Install the pinned service dependencies and start the ASGI app:

```bash
python -m pip install -r services/contribution_api/requirements.txt
uvicorn services.contribution_api.app:app --host 0.0.0.0 --port 8000
```

Deploy behind HTTPS with durable storage. The SQLite implementation is intended for one service instance; use a shared transactional database before horizontal scaling. The supplied Render Blueprint enables `RIEMANNSEARCH_TRUST_CLOUDFLARE_CLIENT_IP` and uses the edge-provided `CF-Connecting-IP` header, which the API validates. It ignores caller-supplied `X-Forwarded-For`. On another host, keep that setting disabled unless the platform documents a trusted client-IP header that its edge overwrites; test the trust boundary before enabling it.

## API

- `GET /health`: service and publication readiness.
- `GET /v1/config`: public repository, auth-required flag, verification precision, and maximum range size.
- `POST /v1/contributions`: body `{"record": <research-range>}`; no Authorization header required.
- `GET /v1/submissions/{sha256}`: status/reason for a quarantined submission ID.

A successful response includes `status: accepted`, `publication: published`, commit SHA, record path, verification method, and new global checkpoint. A retry after a successful but unacknowledged update returns `status: already_published`.

A failed independent numerical comparison returns HTTP 202 with `status: quarantined`; malformed or structurally invalid input returns 4xx; temporary verifier or GitHub failure returns 503/502 without modifying the canonical branch.

## Scientific boundary

The verifier calls python-flint's Arb-backed `acb.zeta_zeros` to recompute the requested consecutive indexed zeros at server precision. Each accepted submitted enclosure must contain the corresponding independent Arb zero enclosure. This verifies the indexed values represented by this service; it is not a proof of the Riemann Hypothesis or an assertion that all nontrivial zeros lie on the critical line.
