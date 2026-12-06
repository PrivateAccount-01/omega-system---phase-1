"""Bounded metrics, independent freshness and benchmark calculations; no transports."""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta

from omegadata.orchestration.contracts import OrchestrationError, aware

STAGES = frozenset(
    {"PLAN", "CLAIM", "EXECUTE", "VERIFY", "COMMIT", "RETRY", "RECOVER", "BACKFILL", "QUERY"}
)
OUTCOMES = frozenset({"SUCCESS", "BLOCKED", "FAILED", "RETRY"})


class Metrics:
    def __init__(self) -> None:
        self._values: dict[tuple[str, str], tuple[int, int]] = {}
        self._lock = threading.Lock()

    def observe(self, stage: str, outcome: str, elapsed_ns: int) -> None:
        if (
            stage not in STAGES
            or outcome not in OUTCOMES
            or type(elapsed_ns) is not int
            or elapsed_ns < 0
        ):
            raise OrchestrationError("METRIC_LABEL_INVALID")
        with self._lock:
            count, total = self._values.get((stage, outcome), (0, 0))
            self._values[stage, outcome] = (count + 1, total + elapsed_ns)

    def snapshot(self) -> dict[tuple[str, str], tuple[int, int]]:
        with self._lock:
            return dict(self._values)


@dataclass(frozen=True)
class PublicationExpectation:
    expected_at: datetime | None
    stale_after_seconds: int | None
    authorized: bool
    calendar_known: bool


def freshness(
    expectation: PublicationExpectation,
    at: datetime,
    *,
    available_at: datetime | None,
    independently_verified: bool,
) -> str:
    aware(at)
    if not expectation.authorized:
        return "UNAUTHORIZED"
    if (
        not expectation.calendar_known
        or expectation.expected_at is None
        or expectation.stale_after_seconds is None
    ):
        return "COVERAGE_UNKNOWN"
    aware(expectation.expected_at)
    if type(expectation.stale_after_seconds) is not int or expectation.stale_after_seconds <= 0:
        raise OrchestrationError("FRESHNESS_POLICY_INVALID")
    if available_at is not None:
        aware(available_at)
        if available_at > at:
            raise OrchestrationError("FUTURE_KNOWN_INPUT")
    if at < expectation.expected_at:
        return "NOT_EXPECTED_YET"
    if available_at is None:
        return "EXPECTED_MISSING"
    if at > expectation.expected_at + timedelta(seconds=expectation.stale_after_seconds):
        return "STALE"
    return "AVAILABLE_VERIFIED" if independently_verified else "AVAILABLE_UNVERIFIED"


def quantile(values: list[float], percentile: float) -> float:
    if not values or not 0 < percentile <= 1 or any(not math.isfinite(v) or v < 0 for v in values):
        raise OrchestrationError("BENCHMARK_SAMPLE_INVALID")
    return sorted(values)[math.ceil(percentile * len(values)) - 1]


def zero_error_upper_bound(independent_positives: int) -> float:
    if type(independent_positives) is not int or independent_positives <= 0:
        raise OrchestrationError("INSUFFICIENT_SAMPLE")
    return -math.expm1(math.log(0.05) / independent_positives)


def assurance(
    positives: int, incorrect: int, eligible: int, independent_positives: int
) -> dict[str, object]:
    if (
        any(
            type(n) is not int or n < 0
            for n in (positives, incorrect, eligible, independent_positives)
        )
        or not incorrect <= positives <= eligible
        or independent_positives > positives
    ):
        raise OrchestrationError("BENCHMARK_DENOMINATOR")
    if not positives or not eligible or not independent_positives:
        return {"status": "INSUFFICIENT_SAMPLE", "false_confidence": None, "coverage": None}
    upper = zero_error_upper_bound(independent_positives) if incorrect == 0 else None
    # Nonzero-error statistical acceptance requires an external exact CI; never infer PASS.
    status = (
        "PASS_TARGET"
        if upper is not None
        and independent_positives >= 600
        and upper <= 0.005
        and positives / eligible >= 0.92
        else "INSUFFICIENT_SAMPLE"
    )
    if incorrect / positives > 0.005 or positives / eligible < 0.92:
        status = "FAIL"
    return {
        "status": status,
        "false_confidence": incorrect / positives,
        "coverage": positives / eligible,
        "error_upper_95": upper,
        "independent_positives": independent_positives,
    }
