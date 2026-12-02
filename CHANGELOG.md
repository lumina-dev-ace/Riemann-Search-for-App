# Changelog

Notable changes to the public research-network repository.

## 2026-11-14 — canonical network migration

- Reconciled the desktop manifest/range contract as the single public checkpoint format.
- Retained PR #1's security workflow, CodeQL analysis, Dependabot, issue forms, support guidance, and security policy.
- Updated CI and Pages paths for `data/`, `progress/`, and the canonical validators.
- Added the optional server-side GitHub App proposal-service source; the feature remains disabled until maintainers deploy and configure it.
- Preserved the approved first-required index of 10 trillion with no accepted results and a null completed checkpoint.

## 2026-11-14 — repository hardening

- Added CodeQL security analysis, Dependabot updates, structured issue forms, and repository guidance.
- Updated validation and Pages workflows with minimal permissions and concurrency controls.

## 2026-12-02 — service hardening

- Added strict duplicate-key JSON rejection and streaming request-size enforcement.
- Bounded active numerical verification to prevent unbounded CPU work queues.
- Added trusted Render edge client-IP handling and tests.
- Added a paid, persistent-disk Render Blueprint; deployment remains pending owner configuration and approval.
