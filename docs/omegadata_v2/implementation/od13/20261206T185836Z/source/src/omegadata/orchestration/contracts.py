"""Immutable semantic identities and bounded policies; no operational defaults."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, is_dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any


class OrchestrationError(ValueError):
    """Only bounded reason codes cross the worker/log boundary."""


def token(value: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,160}", value):
        raise OrchestrationError("IDENTIFIER_INVALID")


def sha(value: str) -> None:
    if not isinstance(value, str) or not re.fullmatch("[a-f0-9]{64}", value):
        raise OrchestrationError("DIGEST_INVALID")


def aware(value: datetime) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise OrchestrationError("TIMEZONE_REQUIRED")


def normalized(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return normalized(asdict(value))
    if isinstance(value, datetime):
        aware(value)
        return value.astimezone(UTC).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise OrchestrationError("NUMERIC_INVALID")
        return str(value)
    if isinstance(value, dict):
        if any(type(k) is not str for k in value):
            raise OrchestrationError("CANONICAL_KEYS")
        return {k: normalized(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [normalized(v) for v in value]
    if value is None or type(value) in {str, int, bool}:
        return value
    raise OrchestrationError("CANONICAL_TYPE")


def canonical(value: Any) -> str:
    return json.dumps(normalized(value), sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


@dataclass(frozen=True)
class UpstreamReference:
    upstream_task_identity: str
    upstream_output_identity: str
    upstream_manifest_digest: str
    upstream_schema_version: str
    upstream_knowledge_cutoff: datetime
    upstream_acceptance_state: str = "NON_MARKET_VERIFIED"

    def __post_init__(self) -> None:
        for v in (
            self.upstream_task_identity,
            self.upstream_output_identity,
            self.upstream_manifest_digest,
        ):
            sha(v)
        token(self.upstream_schema_version)
        aware(self.upstream_knowledge_cutoff)
        if self.upstream_acceptance_state != "NON_MARKET_VERIFIED":
            raise OrchestrationError("FINANCIAL_HARD_BLOCK")


@dataclass(frozen=True)
class JobDefinition:
    job_definition_id: str
    job_definition_version: str
    job_type: str
    pipeline_stage: str
    source_id: str
    source_operation: str
    source_policy_revision: str
    exchange: str
    session_date_or_window: tuple[date, date]
    calendar_version: str
    calendar_snapshot_digest: str
    valid_from: date
    valid_to: date
    knowledge_cutoff: datetime
    upstream_output_references: tuple[UpstreamReference, ...]
    expected_output_domain: str
    executor_identity: str
    executor_version: str
    retry_policy_version: str
    resource_policy_version: str
    execution_namespace: str = "OD13_NON_MARKET"
    instrument_partition: str = "CONTROL"

    def __post_init__(self) -> None:
        for name in (
            "job_definition_id",
            "job_definition_version",
            "job_type",
            "pipeline_stage",
            "source_id",
            "source_operation",
            "exchange",
            "calendar_version",
            "expected_output_domain",
            "executor_identity",
            "executor_version",
            "retry_policy_version",
            "resource_policy_version",
            "instrument_partition",
        ):
            token(getattr(self, name))
        for v in (self.source_policy_revision, self.calendar_snapshot_digest):
            sha(v)
        aware(self.knowledge_cutoff)
        if self.execution_namespace != "OD13_NON_MARKET" or self.expected_output_domain not in {
            "NON_MARKET_CONTROL",
            "OD10_AUDIT",
        }:
            raise OrchestrationError("PRODUCTION_PUBLICATION_DISABLED")
        if type(self.session_date_or_window) is not tuple or len(self.session_date_or_window) != 2:
            raise OrchestrationError("SESSION_WINDOW")
        a, b = self.session_date_or_window
        if (
            any(type(x) is not date for x in (a, b, self.valid_from, self.valid_to))
            or not a < b
            or not self.valid_from < self.valid_to
            or (b - a).days > 3660
        ):
            raise OrchestrationError("SESSION_WINDOW")
        if (
            type(self.upstream_output_references) is not tuple
            or len(self.upstream_output_references) > 64
        ):
            raise OrchestrationError("DEPENDENCY_RESOURCE_LIMIT")
        if any(type(r) is not UpstreamReference for r in self.upstream_output_references):
            raise OrchestrationError("DEPENDENCY_TYPE")
        ordered = tuple(
            sorted(self.upstream_output_references, key=lambda r: r.upstream_task_identity)
        )
        if len({r.upstream_task_identity for r in ordered}) != len(ordered):
            raise OrchestrationError("DUPLICATE_DEPENDENCY")
        if any(r.upstream_knowledge_cutoff > self.knowledge_cutoff for r in ordered):
            raise OrchestrationError("FUTURE_KNOWN_INPUT")
        object.__setattr__(self, "upstream_output_references", ordered)

    @property
    def definition_digest(self) -> str:
        return digest(self)

    @property
    def task_id(self) -> str:
        return self.definition_digest

    @classmethod
    def from_json(cls, raw: str) -> JobDefinition:
        x = json.loads(raw)
        x["knowledge_cutoff"] = datetime.fromisoformat(x["knowledge_cutoff"])
        for n in ("valid_from", "valid_to"):
            x[n] = date.fromisoformat(x[n])
        x["session_date_or_window"] = tuple(
            date.fromisoformat(s) for s in x["session_date_or_window"]
        )
        x["upstream_output_references"] = tuple(
            UpstreamReference(
                **{
                    **r,
                    "upstream_knowledge_cutoff": datetime.fromisoformat(
                        r["upstream_knowledge_cutoff"]
                    ),
                }
            )
            for r in x["upstream_output_references"]
        )
        return cls(**x)


@dataclass(frozen=True)
class RetryPolicy:
    version: str = "retry/v1"
    maximum_attempts: int = 3
    initial_delay: int = 2
    backoff_multiplier: int = 2
    maximum_delay: int = 30
    total_retry_deadline: int = 300
    attempt_timeout: int = 60
    jitter_policy: str = "NONE"

    def __post_init__(self) -> None:
        token(self.version)
        values = (
            self.maximum_attempts,
            self.initial_delay,
            self.backoff_multiplier,
            self.maximum_delay,
            self.total_retry_deadline,
            self.attempt_timeout,
        )
        if (
            any(type(v) is not int or v <= 0 for v in values)
            or self.maximum_attempts > 10
            or self.jitter_policy != "NONE"
            or self.maximum_delay < self.initial_delay
        ):
            raise OrchestrationError("RETRY_POLICY_INVALID")

    def delay(self, attempt: int) -> int:
        if type(attempt) is not int or not 1 <= attempt <= 10:
            raise OrchestrationError("RETRY_ATTEMPT_INVALID")
        return int(
            min(self.maximum_delay, self.initial_delay * self.backoff_multiplier ** (attempt - 1))
        )


@dataclass(frozen=True)
class ResourcePolicy:
    version: str = "resource/v1"
    maximum_pending: int = 10000
    maximum_workers: int = 2
    maximum_batch: int = 1000
    maximum_output_bytes: int = 65536

    def __post_init__(self) -> None:
        token(self.version)
        if (
            any(
                type(v) is not int or v <= 0
                for v in (
                    self.maximum_pending,
                    self.maximum_workers,
                    self.maximum_batch,
                    self.maximum_output_bytes,
                )
            )
            or self.maximum_pending > 10000
            or self.maximum_workers > 2
            or self.maximum_batch > 1000
            or self.maximum_output_bytes > 65536
        ):
            raise OrchestrationError("RESOURCE_POLICY_INVALID")


@dataclass(frozen=True)
class Lease:
    task_id: str
    attempt_id: str
    lease_id: str
    worker_identity: str
    fencing_epoch: int
    lease_acquired_at: datetime
    lease_expires_at: datetime


@dataclass(frozen=True)
class Effect:
    domain: str
    schema_version: str
    payload_json: str

    def __post_init__(self) -> None:
        token(self.schema_version)
        if self.domain not in {"NON_MARKET_CONTROL", "OD10_AUDIT"}:
            raise OrchestrationError("PRODUCTION_PUBLICATION_DISABLED")
        if canonical(json.loads(self.payload_json)) != self.payload_json:
            raise OrchestrationError("INVALID_MANIFEST")
        if len(self.payload_json.encode()) > 65536:
            raise OrchestrationError("RESOURCE_OUTPUT_LIMIT")


RETRYABLE = frozenset(
    {"TRANSIENT_WORKER_FAILURE", "TRANSIENT_LOCK_CONTENTION", "TEMPORARY_DEPENDENCY_UNAVAILABLE"}
)
HARD_BLOCKS = frozenset(
    {
        "SOURCE_RIGHTS_DENIED",
        "SOURCE_AUTHORITY_UNKNOWN",
        "CALENDAR_COVERAGE_UNKNOWN",
        "INVALID_SOURCE_EVIDENCE",
        "INVALID_MANIFEST",
        "FINANCIAL_HARD_BLOCK",
        "PRODUCTION_PUBLICATION_DISABLED",
    }
)
