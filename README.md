# RiemannSearch Global Research Network

[![Research validation](https://github.com/lumina-dev-ace/Riemann-Search-for-App/actions/workflows/validate.yml/badge.svg?branch=main)](https://github.com/lumina-dev-ace/Riemann-Search-for-App/actions/workflows/validate.yml)
[![CodeQL](https://github.com/lumina-dev-ace/Riemann-Search-for-App/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/lumina-dev-ace/Riemann-Search-for-App/actions/workflows/codeql.yml)

This public repository is the single source of shared RiemannSearch progress. The desktop application performs numerical computation and keeps local research in each user's database. Public synchronization is read-only and works without a GitHub account or token.

## Current approved boundary

- First required zero index: `10,000,000,000,000`.
- Global completed checkpoint: `null`.
- Accepted ranges: `0`.

The first required index is the owner-approved starting boundary for this network, not a completed result. The legacy desktop has local results through `10,000,000,002,277`, but those results have not been imported as accepted global records and do not move the global starting boundary. The first published range must begin at `10,000,000,000,000`; no global progress is claimed until a valid, consecutive range has passed independent server-side FLINT/Arb indexed-zero verification and has been published to the canonical manifest.

## Canonical layout

- `data/global_manifest.json`: authoritative checkpoint and range references.
- `data/ranges/`: immutable accepted result records.
- `data/schema/`: versioned manifest and result schemas.
- `progress/`: static view of the manifest and referenced records.
- `research_network.py`: public read, validation, and export functions used by the optional service.
- `services/contribution_api/`: optional GitHub App automatic contribution service; disabled until the repository owner configures and deploys it.
- `tools/` and `tests/`: repository validation and bounded regression checks.

The obsolete `global/`, `records/`, `schemas/`, `riemann_network/`, and `website/` formats are removed from this migration branch. Do not reintroduce a competing checkpoint representation.

## Local validation

Python 3.10 or later is required for the standard-library validator and reader tests. Optional contribution-service tests require the pinned dependencies in `services/contribution_api/requirements-test.txt`.

```powershell
python -m pip install -r services/contribution_api/requirements-test.txt
python -m compileall -q tools research_network.py services
python tools/validate_research_repository.py
python -m unittest discover -s tests -p "test_*.py" -v
python tools/validate_website.py
node --check progress/app.js
```

The Pages workflow validates and publishes the public progress site after a change reaches `main`, including automatically accepted research ranges; it can also be run manually.

## Access and contributions

Anyone can install and use the desktop app, synchronize public data, compute locally, save results, and export JSON without a GitHub account. In-app research submissions are also anonymous: contributors do not sign in to GitHub. A central service, configured once by the repository owner, independently recomputes each indexed zero with FLINT/Arb and automatically publishes a valid consecutive range using a GitHub App held only on the server. Uncertain numerical submissions are quarantined; invalid submissions do not advance the checkpoint. See [publishing](docs/PUBLISHING.md), [contributing](docs/CONTRIBUTING.md), and the [contribution service setup](services/contribution_api/README.md).

## Scientific integrity

Repository validation checks the declared schema, integrity hashes, result/index association, candidate-generation provenance, independent Arb-verification metadata, and consecutive coverage. The candidate-generation algorithm may use a backend other than FLINT/Arb; the accepted record must still carry independent Arb verification metadata. Odlyzko–Schönhage records include an explicit algorithm implementation version. Repository validation does not itself recompute a zero or establish a theorem. A numerical approximation or finite interval recheck is not a proof of the Riemann Hypothesis.

## License

No software or research-data license has been selected. See [LICENSE-STATUS.md](LICENSE-STATUS.md); public visibility does not grant reuse rights.
