# Repository architecture

The GitHub repository is the only public source for shared progress. Desktop clients fetch the manifest and referenced immutable range records without authentication. They validate schema versions, hashes, exact index strings, consecutive coverage, candidate-generation provenance, and independent Arb verification metadata before displaying a live checkpoint.

Local computation, persistence, and export remain usable offline and do not depend on the contribution service.

```text
Desktop computation (e.g. Odlyzko–Schönhage)
                 |
                 v
       local FLINT/Arb recheck
                 |
                 v
      anonymous HTTPS submission
                 |
                 v
central contribution service (owner-configured GitHub App)
                 |
                 v
independent server FLINT/Arb indexed-zero recomputation
                 |
          +------+------+
          |             |
       verified      uncertain
          |             |
          v             v
 fast-forward push   private quarantine
          |
          v
data/global_manifest.json + data/ranges/
          |
          v
public desktop synchronization and progress site
```

The range contract separates candidate generation from verification. The computation backend and algorithm describe how a candidate was found; `algorithm_version` is required for Odlyzko–Schönhage records. The independent verification method at range and result level must identify Arb. The server recomputes the requested indexed zeros with python-flint/Arb and requires each submitted narrow enclosure to contain the corresponding independently recomputed zero. The public repository validator then checks schema, hashes, and consecutive coverage; it does not itself recompute zeros.

The GitHub App is configured once by the repository owner and its private key is held only by the central service. Contributors do not sign in to GitHub. The App receives only repository-scoped Contents write permission and the service uses it to update only `data/ranges/` and `data/global_manifest.json` through a non-forced fast-forward ref update. A concurrent stale publication is rejected rather than overwriting another commit. The canonical manifest remains the only checkpoint authority.

The configured first-required index is `10,000,000,000,000`; the global checkpoint remains null until a range beginning there is independently verified and published. The legacy local range ending at `10,000,000,002,277` has not been imported as accepted global research and does not move the network boundary. Finite numerical work is not a proof of the Riemann Hypothesis.
