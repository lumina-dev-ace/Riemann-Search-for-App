# Desktop integration

The desktop reads the public repository `lumina-dev-ace/Riemann-Search-for-App` without authorization. It resolves the manifest commit, fetches immutable content by commit SHA, validates every accepted-range file, and stores a validated cache separately from local research. If live import fails, the UI reports the error and retains the prior local database and cache as stale display data.

Global research begins at the manifest's `first_required_index`. That boundary does not mean the index has been computed. The manifest checkpoint remains `null` until the first consecutive range has passed the server-side verifier and been published. Desktop indexes are exact decimal strings throughout JSON and range validation.

Local experiments run and persist when GitHub is unavailable. Public reads run in a worker thread so they do not block the UI. Export writes a validated JSON record without publishing it. Local-only experiments remain separate from the global sequence and cannot be submitted as a global continuation.

## Anonymous contribution

Optional contribution uses the central HTTPS API. Contributors do not sign in to GitHub, use GitHub Device Flow, paste a PAT, or configure an individual service session. The desktop sends a selected validated range to the service without an Authorization header.

The service is configured once by the repository owner. Its GitHub App installation credential and private key stay on the server and are scoped to this repository. The service validates the submitted range, independently recomputes every indexed zero with FLINT/Arb, replaces client-supplied verification claims, and publishes only a valid consecutive range through a non-forced fast-forward update to the canonical branch. Routine valid submissions do not open a pull request and do not require per-submission maintainer approval.

A failed numerical comparison is quarantined and never advances the checkpoint. Invalid structure is rejected. If the service is unavailable, local computation and saving continue normally; the client reports the submission failure without deleting or changing local results. A stale checkpoint conflict requires a fresh public import before retrying. A successful response means GitHub accepted the canonical update and includes the resulting commit and checkpoint.

The GitHub App must never be embedded in the desktop executable. The public read path remains read-only and anonymous, regardless of whether the optional contribution service is deployed.

## Current network state

The canonical manifest starts at `10,000,000,000,000`, has a null global checkpoint, and has no accepted ranges. The local results ending at `10,000,000,002,277` are not represented as globally published research and do not move the approved boundary. The desktop must not silently import or promote local records into global coverage.

The repository validator checks structure, declared verification metadata, content hashes, and consecutive coverage. The server independently recomputes indexed zeros before publication. Neither finite numerical computation nor interval rechecking proves the Riemann Hypothesis.
