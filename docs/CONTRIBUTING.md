# Contributing

- For software or data-contract changes, use the pull-request template and include bounded tests.
- For a genuine numerical range, submit only consecutive committed results from RiemannSearch through the configured anonymous HTTPS contribution service. The service independently recomputes each indexed zero before publication; do not submit numerical data as a manual pull request.
- The public service does not trust client verification labels. It independently recomputes submitted indexed zeros with FLINT/Arb before automatic publication.
- Researchers submit anonymously through the HTTPS contribution endpoint. No GitHub account, personal access token, or device sign-in is required. Valid ranges are automatically published after independent server-side FLINT/Arb verification; uncertain submissions are quarantined.
- Do not edit, estimate, or fabricate numerical results. Never include a personal access token, private key, local database, logs, local notes, machine paths, or unrelated experiment data.
- A valid range is published automatically after server-side indexed-zero verification and canonical index-continuity checks. Invalid submissions are rejected; uncertain numerical submissions are quarantined and do not advance the checkpoint.

Public reading, synchronization, local computation, saving, and export remain available even when the contribution service is offline.
