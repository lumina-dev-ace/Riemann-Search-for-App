# Repository setup

## Public access

The repository is public. Reading the global manifest and accepted range records, synchronizing research, running local computations, saving results, and exporting data do not require a GitHub account or token. Ordinary researchers never configure GitHub credentials.

## Protect the canonical branch

Configure a ruleset for `main` with these controls:

- Require pull requests for ordinary repository changes.
- Require the successful **validate canonical manifest and ranges** status check.
- Block force pushes and branch deletion.
- Restrict bypass actors. The only non-human bypass should be the dedicated RiemannSearch GitHub App described in [Automatic publication](PUBLISHING.md), and only because it must append a verified range and advance the manifest using a non-forced fast-forward update.
- Do not grant this bypass to contributors, the desktop application, or personal access tokens.

The GitHub App must be installed only on `lumina-dev-ace/Riemann-Search-for-App` and granted repository Contents read/write. It must not receive Actions, Pull requests, administration, or user-account permissions. Its private key and installation credentials belong only in the contribution service's secret manager.

## GitHub Pages

Set **Settings → Pages → Build and deployment → Source** to **GitHub Actions**. The Pages workflow validates the canonical manifest and accepted ranges before publishing the `progress/` site. It runs after validated changes reach `main`, or by explicit `workflow_dispatch`.

## Security controls

Enable Dependabot alerts and security updates, secret scanning and push protection, and private vulnerability reporting where available. Keep Actions' default token permissions read-only. CodeQL runs for Python and JavaScript on `main`, `hardening/**`, and `codex/**` changes.

## Automatic contribution service

The service is optional for local computation and public synchronization. Once deployed and configured, contributors submit anonymously over HTTPS. The service validates the record, independently recomputes the indexed zeros using FLINT/Arb, and automatically publishes only a valid consecutive range. No maintainer approval is required for each submission, and the service does not open a pull request for routine research data.

The server-side GitHub App is the only GitHub write credential. Do not put its private key, installation token, service secret, or any PAT in the desktop application or repository. See [Automatic publication and owner setup](PUBLISHING.md).

Use durable storage for the service's SQLite rate-limit and quarantine database. Keep a single service instance while using SQLite; do not horizontally scale it without migrating to a shared transactional database. The service fails closed if required configuration, verification, or GitHub publication is unavailable.

## Current research boundary

The canonical manifest currently sets `first_required_index` to `10,000,000,002,278`, leaves `global_checkpoint_index` null, and contains no accepted ranges. The first-required index is a network boundary, not a completed result. The prior local range ending at `10,000,000,002,277` has not been accepted into the public network and must not be represented as globally published research.
