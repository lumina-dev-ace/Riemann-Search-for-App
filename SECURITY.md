# Security policy

## Scope

This repository contains public research metadata, validation utilities, a static progress site, and the optional central contribution service. Private user databases and local profiles must not be committed.

## Public use and anonymous contributions

Public synchronization, local computation, saving, export, and submission to the configured contribution service do not require GitHub authentication. Contributors do not sign into GitHub, use a personal access token, or establish an individual service session.

The desktop must not contain a PAT, GitHub App private key, installation token, or service signing secret. The repository owner's GitHub App private key, installation credential, and service secret belong only in the trusted server's secret store.

## Automatic publication boundary

The contribution service independently recomputes submitted indexed zeros using its server-side FLINT/Arb verifier. Client-provided verification labels, residuals, and hashes are not accepted as proof. A range is published automatically only after the service's deterministic structural, sequence, enclosure, and indexed-zero checks pass.

Invalid submissions are rejected. Numerically uncertain submissions are stored in a bounded, time-limited quarantine and do not advance the checkpoint. If verification or GitHub publication is unavailable, the service fails closed and publishes nothing.

The service uses a repository-scoped GitHub App with Contents write permission and a non-forced fast-forward update. The owner must explicitly configure the App as a bypass actor for the canonical branch's applicable ruleset. Do not grant that bypass to ordinary users. The desktop application never receives the App credentials.

## Do not publish secrets or private data

Never commit GitHub tokens, passwords, private keys, recovery codes, private databases, application profiles, personal contact details, or unredacted diagnostic logs. Use private vulnerability reporting for security issues; do not post exploit details publicly while a vulnerability is unresolved.

## Research integrity

A passing schema/hash validator is not independent mathematical verification. The contribution service performs indexed-zero recomputation with FLINT/Arb before publication. A finite numerical computation is not a proof of the Riemann Hypothesis.
