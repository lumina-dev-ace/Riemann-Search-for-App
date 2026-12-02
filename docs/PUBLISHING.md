# Automatic publication and owner setup

## Public use

The research manifest and accepted range records are public and unauthenticated. Installing RiemannSearch, synchronizing public data, computing locally, saving results, and exporting JSON do not require a GitHub account.

## Anonymous contribution flow

Contributors submit a range to the central HTTPS contribution API. They do not sign in to GitHub and do not receive a GitHub token.

For each submission, the service:

1. Applies request-size and address-based rate limits.
2. Validates the canonical range structure, exact consecutive indices, integrity metadata, and candidate-algorithm provenance.
3. Independently recomputes the submitted indexed zeros in a server-side FLINT/Arb verifier using `acb.zeta_zeros` at the configured precision.
4. Requires each submitted narrow real/imaginary enclosure to contain the independently recomputed Arb zero.
5. Replaces client-supplied verification claims with the server's own verifier method, precision, status, and residual.
6. Checks the range begins at the current canonical next index.
7. Creates the immutable range record and updated manifest.
8. Uses the owner-installed GitHub App to make one fast-forward-only update to the canonical branch.

A successful response means GitHub accepted the canonical branch update. The response includes the commit SHA and new global checkpoint.

Invalid structure or a failed numerical comparison is rejected or quarantined. If the verifier or GitHub service is unavailable, the API fails closed and publishes nothing. Duplicate retries are idempotent: an already-published submission returns its existing publication result.

The server independently recomputes indexed zeros; it does not trust contributor-provided hashes, residuals, interval flags, verification labels, or contributor identities. A finite numerical verification is not a proof of the Riemann Hypothesis.

## One-time GitHub App setup (repository owner only)

Create one GitHub App for this service and install it on **only**:

`lumina-dev-ace/Riemann-Search-for-App`

Configure these permissions:

- Repository metadata: read-only (GitHub's default).
- Repository contents: read and write.
- Do not grant Pull requests, Actions, administration, issues, or account permissions.

The service creates Git blobs, trees, and commits, then updates the canonical branch using a non-forced fast-forward ref update. It does not create proposal branches or pull requests.

Because publication updates the canonical branch directly, configure the repository ruleset for `main` to permit this exact GitHub App as a bypass actor for the required update restriction. Keep force pushes disabled. Do not grant this bypass to ordinary users. The application server writes only `data/ranges/*.json` and `data/global_manifest.json`; keep the App installed on this single repository.

Install the App once and record its App ID and installation ID. Store its private key only in the hosting provider's secret manager.

## Server environment

Configure these environment variables on the contribution service:

| Variable | Purpose |
|---|---|
| `RIEMANNSEARCH_GITHUB_APP_ID` | Owner-created GitHub App ID |
| `RIEMANNSEARCH_GITHUB_INSTALLATION_ID` | Installation ID for the target repository |
| `RIEMANNSEARCH_GITHUB_APP_PRIVATE_KEY` | GitHub App private key, stored as a server secret; alternatively use the protected `RIEMANNSEARCH_GITHUB_APP_PRIVATE_KEY_PATH` |
| `RIEMANNSEARCH_SERVICE_SECRET` | Random secret of at least 32 bytes used to pseudonymize contributor addresses and salt rate-limit keys |
| `RIEMANNSEARCH_RATE_LIMIT_DATABASE` | SQLite path on durable persistent storage |
| `RIEMANNSEARCH_VERIFICATION_PRECISION_DIGITS` | Server-side Arb precision; default 320, allowed 80–1000 |
| `RIEMANNSEARCH_MAX_RANGE_RESULTS` | Maximum zeros independently recomputed per request; default 128 |

The App private key and service secret must never be placed in desktop configuration, source control, logs, or application binaries.

Use a persistent disk for the SQLite database. It stores rate-limit counters and a bounded, time-limited quarantine of uncertain numerical submissions. Keep a single service instance when using local SQLite storage; use a shared transactional database before scaling horizontally.

## Deployment and verification

A Render Blueprint is provided in the repository root as `render.yaml`. It defines a single-instance Singapore web service on the paid Starter plan with a 1 GB persistent disk for the SQLite rate-limit and quarantine database. It waits for repository checks before automatic deploys. The Blueprint is infrastructure-as-code only: creating or planning it does not deploy resources. Review the Render plan and recurring costs before approving the first sync.

The Blueprint requests the GitHub App ID, installation ID, and private key as manual secret values. Supply those directly in Render's secure environment-variable UI; do not paste private keys into chat, GitHub files, or desktop settings. Render generates the service secret. After the first deployment, verify the secrets are configured and `/health` reports `contributions_enabled: true`.

For a local run, install `services/contribution_api/requirements.txt` and execute:

```bash
uvicorn services.contribution_api.app:app --host 0.0.0.0 --port 8000
```

Expose the service only over HTTPS. The supplied Render Blueprint sets `RIEMANNSEARCH_TRUST_CLOUDFLARE_CLIENT_IP=true`; the API then uses the edge-provided `CF-Connecting-IP` header and validates it as an IP address. It deliberately ignores caller-controlled `X-Forwarded-For`. For a different hosting provider, leave this setting false unless that provider documents a client-IP header that its trusted edge overwrites; adapt and test the trust boundary before enabling it. Keep one instance while using SQLite. The service bounds request bodies and permits only one active verification per instance; excess submissions receive a retryable 503 rather than creating an unbounded CPU work queue.

Check:

- `GET /health` reports `contributions_enabled: true`.
- `GET /v1/config` reports `authentication_required: false` and automatic publication mode.
- A normal RiemannSearch installation can POST `{"record": ...}` to `/v1/contributions` without an Authorization header.
- A valid test submission is independently recomputed and appears in the canonical manifest and `data/ranges/`.
- A wrong-index or non-containing interval is quarantined and does not change the manifest.
- Repeating the same valid request returns `already_published` rather than creating a duplicate.
- A concurrent stale update is rejected and must be resynchronized and retried.

## Current network boundary

The configured first-required index remains `10,000,000,000,000`. The global checkpoint remains null until the first independently verified range beginning at that index is published. The legacy local range ending at `10,000,000,002,277` has not been imported as public accepted research and does not move the network boundary.
