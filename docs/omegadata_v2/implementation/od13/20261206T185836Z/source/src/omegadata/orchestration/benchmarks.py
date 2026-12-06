"""Frozen-threshold evaluation; structural timings never certify authentic products."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from omegadata.orchestration.contracts import OrchestrationError

KEYS = frozenset(
    {
        "B1",
        "B2",
        "B3",
        "B4",
        "B5",
        "B6",
        "B7",
        "B8",
        "B9_PIT",
        "B9_DELISTED",
        "B10",
        "B11",
        "B12",
        "B13",
        "B14_RELEASE",
        "B14_API",
    }
)


def load_thresholds(path: Path, expected_digest: str) -> dict[str, Any]:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_digest:
        raise OrchestrationError("BENCHMARK_DEFINITION_CHANGED")
    value = json.loads(raw, parse_float=Decimal)
    if (
        value.get("schema_version") != "od.bench.thresholds/v1"
        or {r["benchmark_id"] for r in value["thresholds"]} != KEYS
        or len(value["thresholds"]) != 16
    ):
        raise OrchestrationError("BENCHMARK_DEFINITION_INVALID")
    return dict(value)


@dataclass(frozen=True)
class Measurement:
    value: Decimal | None = None
    measurement_scope: str = "STRUCTURAL"
    sample_size: int = 0
    independent_sample_size: int = 0
    uncertainty_interval: tuple[Decimal, Decimal] | None = None
    runtime_environment: str | None = None
    evidence_digest: str | None = None
    independent_oracle_verified: bool = False
    source_authorized: bool = False
    security_cleared: bool = False
    heldout_verified: bool = False
    actual_observation_days: int = 0
    clean_rebuilds: int = 0
    errors: int = 0
    timeouts: int = 0
    comparable_baseline: bool = False
    remaining_blocker: str | None = None

    def __post_init__(self) -> None:
        if self.value is not None and (
            type(self.value) is not Decimal or not self.value.is_finite() or self.value < 0
        ):
            raise OrchestrationError("BENCHMARK_VALUE_INVALID")
        if (
            any(
                type(v) is not int or v < 0
                for v in (
                    self.sample_size,
                    self.independent_sample_size,
                    self.actual_observation_days,
                    self.clean_rebuilds,
                    self.errors,
                    self.timeouts,
                )
            )
            or self.independent_sample_size > self.sample_size
        ):
            raise OrchestrationError("BENCHMARK_SAMPLE_INVALID")
        if self.uncertainty_interval is not None:
            low, high = self.uncertainty_interval
            if (
                any(type(v) is not Decimal or not v.is_finite() for v in (low, high))
                or low < 0
                or high < low
            ):
                raise OrchestrationError("BENCHMARK_INTERVAL_INVALID")


def evaluate(
    row: dict[str, Any], measurement: Measurement, *, previous: Decimal | None = None
) -> dict[str, Any]:
    key = row["benchmark_id"]
    if key not in KEYS:
        raise OrchestrationError("BENCHMARK_UNKNOWN")
    status = "NOT_EXECUTED"
    blocker = measurement.remaining_blocker
    value = measurement.value
    if key == "B14_RELEASE" and measurement.actual_observation_days < 90:
        status = "INSUFFICIENT_OBSERVATION_PERIOD"
        blocker = "Actual consecutive 90-day verified observation ledger required"
    elif measurement.measurement_scope != "AUTHENTIC_PRODUCT":
        status = "NOT_EXECUTED"
        blocker = "Structural controls do not satisfy authentic product thresholds"
    elif not (measurement.source_authorized and measurement.security_cleared):
        status = "BLOCKED_AUTHORIZATION"
        blocker = "Source and security owner decisions required"
    elif not measurement.independent_oracle_verified or not measurement.heldout_verified:
        status = "BLOCKED_REAL_DATA"
        blocker = "Independent authentic oracle and heldout evidence required"
    elif value is None:
        status = "NOT_EXECUTED"
    elif (
        (
            measurement.sample_size == 0
            or not measurement.evidence_digest
            or not measurement.runtime_environment
        )
        or key == "B10"
        and measurement.clean_rebuilds < 2
    ):
        status = "INSUFFICIENT_SAMPLE"
    elif key == "B8" and not measurement.comparable_baseline:
        status = "BLOCKED_REAL_DATA"
        blocker = "Comparable baseline assurance semantics and nonzero exposure required"
    elif key == "B14_API" and (measurement.errors or measurement.timeouts):
        status = "FAIL"
        blocker = "Errors and timeouts cannot be dropped from latency acceptance"
    else:
        tested = value
        if key == "B4":
            if measurement.independent_sample_size == 0 or measurement.uncertainty_interval is None:
                status = "INSUFFICIENT_SAMPLE"
            else:
                tested = measurement.uncertainty_interval[1]

        def passes(level: str) -> bool:
            threshold = Decimal(str(row[level]))
            if key == "B4" and measurement.independent_sample_size < (
                3000 if level == "stretch" else 600 if level == "target" else 300
            ):
                return False
            return tested <= threshold if row["direction"] == "max" else tested >= threshold

        if status != "INSUFFICIENT_SAMPLE":
            status = (
                "PASS_STRETCH"
                if passes("stretch")
                else "PASS_TARGET"
                if passes("target")
                else "PASS_FLOOR_ONLY"
                if passes("floor")
                else "FAIL"
            )
    regression = "NOT_EXECUTED"
    if value is not None and previous is not None:
        worsened = value > previous if row["direction"] == "max" else value < previous
        regression = "FAIL" if worsened else "PASS_TARGET"
    return {
        "benchmark_id": key,
        "benchmark_definition_version": "1.0.0",
        "required_floor": row["floor"],
        "required_target": row["target"],
        "required_stretch": row["stretch"],
        "previous_verified_measurement": previous,
        "current_measurement": value,
        "measurement_scope": measurement.measurement_scope,
        "sample_size": measurement.sample_size,
        "independent_sample_size": measurement.independent_sample_size,
        "uncertainty_interval": measurement.uncertainty_interval,
        "runtime_environment": measurement.runtime_environment,
        "evidence_digest": measurement.evidence_digest,
        "regression_status": regression,
        "acceptance_status": status,
        "remaining_blocker": blocker,
    }


def product_gate(rows: tuple[dict[str, Any], ...], *, production_authorized: bool) -> bool:
    return bool(
        production_authorized
        and len(rows) == 16
        and {r["benchmark_id"] for r in rows} == KEYS
        and all(
            r["acceptance_status"] in {"PASS_TARGET", "PASS_STRETCH"}
            and r["regression_status"] != "FAIL"
            for r in rows
        )
    )
