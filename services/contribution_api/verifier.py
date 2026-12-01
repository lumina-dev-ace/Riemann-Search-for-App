"""Independent server-side indexed-zero verification using FLINT/Arb.

Client-provided verification labels and hashes are treated as untrusted metadata.
The service recomputes each submitted indexed zero with Arb before publication.
"""
from __future__ import annotations

import copy
import threading
from importlib.metadata import PackageNotFoundError, version
from typing import Any, Mapping

from flint import acb, arb, ctx

from research_network import ManifestValidationError, ResearchNetworkError, seal_document


class VerificationRejected(ManifestValidationError):
    """A submitted range failed a deterministic numerical acceptance rule."""


class VerificationUnavailable(ResearchNetworkError):
    """The independent numerical verifier could not complete safely."""


class FlintArbVerifier:
    """Recompute indexed zeros with Arb and attest only containing narrow intervals."""

    def __init__(
        self,
        precision_digits: int = 320,
        *,
        max_results: int = 128,
        max_enclosure_radius: str = "1e-20",
    ) -> None:
        if type(precision_digits) is not int or not 80 <= precision_digits <= 1000:
            raise ValueError("Verification precision must be between 80 and 1000 decimal digits")
        if type(max_results) is not int or not 1 <= max_results <= 128:
            raise ValueError("A verification batch must contain between 1 and 128 results")
        self.precision_digits = precision_digits
        self.max_results = max_results
        self.max_enclosure_radius = max_enclosure_radius
        self._lock = threading.RLock()
        try:
            self.backend_version = version("python-flint")
        except PackageNotFoundError:
            self.backend_version = "unknown"

    @property
    def method(self) -> str:
        return f"python-flint/{self.backend_version} Arb acb.zeta_zeros indexed recomputation"

    def attest(self, untrusted_record: Mapping[str, Any]) -> dict[str, Any]:
        """Return a newly sealed record only if Arb recomputes every indexed zero."""
        if not isinstance(untrusted_record, Mapping):
            raise VerificationRejected("A research range object is required")
        record = copy.deepcopy(dict(untrusted_record))
        results = record.get("results")
        if not isinstance(results, list) or not results:
            raise VerificationRejected("The range contains no results")
        if len(results) > self.max_results:
            raise VerificationRejected(
                f"A submission may contain at most {self.max_results} consecutive zeros"
            )

        try:
            start = int(record["start_index"])
            expected_indices = [start + offset for offset in range(len(results))]
            actual_indices = [int(item["zero_index"]) for item in results]
        except (KeyError, TypeError, ValueError) as exc:
            raise VerificationRejected("The range has invalid indexed-zero fields") from exc
        if actual_indices != expected_indices:
            raise VerificationRejected("Submitted zero indices are not one exact consecutive range")

        # python-flint has a process-global precision context, so serialize all
        # verifier work and restore the previous setting even after an error.
        with self._lock:
            previous_dps = ctx.dps
            try:
                ctx.dps = self.precision_digits
                try:
                    zeros = list(acb.zeta_zeros(start, len(results)))
                except Exception as exc:
                    raise VerificationUnavailable(
                        f"FLINT/Arb could not independently recompute this indexed range: {exc}"
                    ) from exc
                if len(zeros) != len(results):
                    raise VerificationRejected("FLINT/Arb returned an incomplete indexed-zero batch")

                for index, row, zero in zip(expected_indices, results, zeros):
                    try:
                        real_interval = arb(row.get("real_enclosure"))
                        imag_interval = arb(row.get("imag_enclosure"))
                        submitted_real = arb(row.get("real_part"))
                        submitted_imag = arb(row.get("imag_part"))
                    except Exception as exc:
                        raise VerificationRejected(
                            f"Zero {index} has an invalid decimal or interval enclosure"
                        ) from exc

                    if not (
                        real_interval.is_finite()
                        and imag_interval.is_finite()
                        and submitted_real.is_finite()
                        and submitted_imag.is_finite()
                    ):
                        raise VerificationRejected(f"Zero {index} contains a non-finite value")

                    radius_limit = arb(self.max_enclosure_radius)
                    if not (
                        real_interval.rad().upper() < radius_limit
                        and imag_interval.rad().upper() < radius_limit
                    ):
                        raise VerificationRejected(
                            f"Zero {index} has an enclosure that is too wide for automatic publication"
                        )

                    if not real_interval.contains(submitted_real) or not imag_interval.contains(submitted_imag):
                        raise VerificationRejected(
                            f"Zero {index} submitted midpoint is outside its declared enclosure"
                        )
                    if not real_interval.contains(zero.real) or not imag_interval.contains(zero.imag):
                        raise VerificationRejected(
                            f"Zero {index} submitted enclosure does not contain the independently recomputed Arb zero"
                        )

                    # Re-evaluate zeta at the submitted midpoint at the server's
                    # precision. This value is diagnostic; the indexed Arb zero
                    # enclosure above is the acceptance authority.
                    residual = acb(submitted_real, submitted_imag).zeta().abs_upper()
                    if not residual.is_finite():
                        raise VerificationRejected(f"Zero {index} produced a non-finite independent residual")
                    row["verification_residual"] = residual.str(self.precision_digits, radius=False)
                    row["verification_precision_digits"] = self.precision_digits
                    row["verification_status"] = "certified_interval_rechecked"
                    row["verification_method"] = self.method
                    row["certified_interval"] = True

                record["verification"] = {
                    "method": self.method,
                    "precision_digits": self.precision_digits,
                    "status": "certified_interval_rechecked",
                    "interval_verification": True,
                }
            finally:
                ctx.dps = previous_dps

        return seal_document(record)
