"""Versioned immutable publication metadata; production capability is disabled."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import Any

from omegadata.canonical_storage.contracts import StorageError, timestamp, token
from omegadata.universe.repository import pack

VERSION = "od11/v1"
CHECKS = (
    "source_rights",
    "source_authenticity",
    "identity_resolution",
    "session_coverage",
    "adjustment_correctness",
    "universe_completeness",
    "observation_availability",
    "reconciliation_status",
    "anomaly_status",
    "review_status",
    "reprocess_status",
    "reference_validation",
)


class PublicationError(StorageError):
    pass


def at(value: datetime) -> None:
    timestamp(value)
    if value is None:
        raise PublicationError("EXPLICIT_EVALUATION_TIME_REQUIRED")


def digest(value: Any) -> str:
    return hashlib.sha256(pack(value).encode()).hexdigest()


def bytes_digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def bounded(value: tuple[Any, ...], limit: int = 256) -> None:
    if type(value) is not tuple or len(value) > limit:
        raise PublicationError("PUBLICATION_RESOURCE_LIMIT")


def halfopen(start: datetime, end: datetime | None, value: datetime) -> bool:
    at(start)
    at(value)
    if end is not None:
        at(end)
    return start <= value and (end is None or value < end)


@dataclass(frozen=True)
class DomainRule:
    domain: str
    schema_versions: tuple[str, ...]
    price_basis: str = "RAW_UNADJUSTED"
    volume_basis: str | None = None
    consumer_profile: str = "AUDIT"


@dataclass(frozen=True)
class ReleaseProfilePolicy:
    profile_id: str
    profile_version: str
    consumer_scope: tuple[str, ...]
    required_datasets: tuple[DomainRule, ...]
    optional_datasets: tuple[DomainRule, ...]
    known_from: datetime
    namespace: str = "PRODUCTION"
    valid_from: date = date(1900, 1, 1)
    valid_to: date | None = None
    known_to: datetime | None = None
    required_evidence_types: tuple[str, ...] = ("quality",)
    required_evidence_category: str = "AUTHENTIC_FINANCIAL_REFERENCE"
    required_checks: tuple[str, ...] = CHECKS
    not_applicable: tuple[str, ...] = ()
    maximum_evidence_age_seconds: int = 3600
    signature_policy: str = "REQUIRED"
    warehouse_policy: str = "REQUIRED"
    quarantine_policy: tuple[str, ...] = ()
    maximum_permitted_exclusions: int = 0
    required_review_states: tuple[str, ...] = ("REPROCESS_VERIFIED", "CLOSED")
    required_reprocess_states: tuple[str, ...] = ("VERIFIED",)
    blocking_severity_policy: tuple[str, ...] = ("P0", "P1")
    required_source_permissions: tuple[str, ...] = ("PUBLICATION",)
    required_source_authority: str = "AUTHENTIC_VERIFIED"
    version: str = VERSION

    def __post_init__(self) -> None:
        token(self.profile_id)
        token(self.profile_version)
        at(self.known_from)
        for v in (
            self.consumer_scope,
            self.required_datasets,
            self.optional_datasets,
            self.required_checks,
            self.not_applicable,
            self.required_evidence_types,
        ):
            bounded(v, 64)
        domains = [r.domain for r in self.required_datasets + self.optional_datasets]
        if len(set(domains)) != len(domains) or not self.required_datasets:
            raise PublicationError("PROFILE_DOMAIN_ACCOUNTING")
        if (
            self.namespace not in {"PRODUCTION", "NON_MARKET_TEST"}
            or self.signature_policy not in {"REQUIRED", "NOT_REQUIRED"}
            or self.warehouse_policy not in {"REQUIRED", "OPTIONAL", "NOT_APPLICABLE"}
        ):
            raise PublicationError("PROFILE_POLICY")
        if (
            type(self.maximum_evidence_age_seconds) is not int
            or not 0 <= self.maximum_evidence_age_seconds <= 604800
        ):
            raise PublicationError("FRESHNESS_RESOURCE_LIMIT")
        if set(self.required_checks) != set(CHECKS):
            raise PublicationError("MANDATORY_CHECK_OMITTED")
        if self.namespace == "PRODUCTION" and self.not_applicable:
            raise PublicationError("PRODUCTION_SCOPE_WAIVER_NOT_AUTHORIZED")

    @property
    def digest(self) -> str:
        return digest(self)


@dataclass(frozen=True)
class ObservationScope:
    scope_id: str
    dataset_version: str
    domain: str
    valid_from: date
    valid_to: date
    known_at: datetime
    required_revisions: tuple[tuple[str, str], ...]
    coverage_state: str = "COMPLETE_FOR_DECLARED_NON_MARKET_SCOPE"

    def __post_init__(self) -> None:
        token(self.scope_id)
        at(self.known_at)
        bounded(self.required_revisions, 100000)
        if len({r[0] for r in self.required_revisions}) != len(self.required_revisions):
            raise PublicationError("DUPLICATE_REQUIRED_REVISION")
        if self.valid_to <= self.valid_from:
            raise PublicationError("SCOPE_INTERVAL")


@dataclass(frozen=True)
class DatasetPin:
    domain: str
    dataset_version: str
    manifest_digest: str
    schema_fingerprint: str
    scope_id: str
    storage_kind: str = "PARQUET"


@dataclass(frozen=True)
class MetadataScope:
    scope_id: str
    domain: str
    reference: tuple[str, str, str]
    known_at: datetime
    payload_digest: str
    schema_version: str
    schema_fingerprint: str


@dataclass(frozen=True)
class Exclusion:
    record_id: str
    scope: str
    reason: str
    reduced_dataset_version: str


@dataclass(frozen=True)
class ReleaseCandidate:
    profile_id: str
    profile_version: str
    profile_digest: str
    financial_as_of: date
    knowledge_cutoff: datetime
    created_at: datetime
    datasets: tuple[DatasetPin, ...]
    namespace: str = "PRODUCTION"
    parent_release_id: str | None = None
    source_authority_digest: str = "0" * 64
    source_rights_policy_digest: str = "0" * 64
    upstream_references: tuple[tuple[str, str, str], ...] = ()
    exclusions: tuple[Exclusion, ...] = ()
    dependency_coverage_state: str = "UNKNOWN"
    candidate_version: str = VERSION

    def __post_init__(self) -> None:
        at(self.knowledge_cutoff)
        at(self.created_at)
        bounded(self.datasets, 64)
        bounded(self.upstream_references)
        bounded(self.exclusions)
        if self.namespace not in {"PRODUCTION", "NON_MARKET_TEST"}:
            raise PublicationError("NAMESPACE")
        if len({p.domain for p in self.datasets}) != len(self.datasets):
            raise PublicationError("DUPLICATE_DATASET")

    @property
    def digest(self) -> str:
        return digest(self)

    @property
    def candidate_id(self) -> str:
        return "candidate-" + self.digest


@dataclass(frozen=True)
class BlockScope:
    kind: str = "RELEASE"
    identities: tuple[str, ...] = ()
    valid_from: date | None = None
    valid_to: date | None = None

    def __post_init__(self) -> None:
        bounded(self.identities)
        if self.kind not in {"RECORD", "FORWARD_SERIES", "INSTRUMENT", "RELEASE"}:
            raise PublicationError("BLOCK_SCOPE")
        if self.valid_to and (self.valid_from is None or self.valid_to <= self.valid_from):
            raise PublicationError("BLOCK_INTERVAL")


@dataclass(frozen=True)
class CheckClaim:
    check_id: str
    state: str = "CONTROL_PASS"
    scope: BlockScope = BlockScope()
    severity: str = "P1"


@dataclass(frozen=True)
class ReleaseEvidence:
    evidence_id: str
    evidence_type: str
    candidate_id: str
    candidate_digest: str
    profile_digest: str
    dataset_manifest_digests: tuple[str, ...]
    generated_at: datetime
    evaluation_cutoff: datetime
    producer_identity: str
    body_json: str
    category: str = "NON_MARKET_STRUCTURAL_CONTROL"
    authority_reference: str | None = None
    limitations: tuple[str, ...] = ("NOT_AUTHENTIC_FINANCIAL_EVIDENCE",)
    evidence_version: str = VERSION

    def __post_init__(self) -> None:
        token(self.evidence_id)
        at(self.generated_at)
        at(self.evaluation_cutoff)
        if len(self.body_json.encode()) > 1000000:
            raise PublicationError("EVIDENCE_RESOURCE_LIMIT")

    @property
    def artifact_digest(self) -> str:
        return bytes_digest(self.body_json.encode())

    @property
    def digest(self) -> str:
        return digest(self)


@dataclass(frozen=True)
class ReadinessCheck:
    check_id: str
    observed_state: str
    outcome: str
    affected_scope: BlockScope = BlockScope()
    required_state: str = "PASS"
    reason_codes: tuple[str, ...] = ()
    evidence_references: tuple[str, ...] = ()
    check_version: str = VERSION


@dataclass(frozen=True)
class DatasetAccounting:
    required_present: tuple[str, ...]
    required_missing: tuple[str, ...]
    optional_present: tuple[str, ...]
    optional_missing: tuple[str, ...]
    unexpected: tuple[str, ...]


@dataclass(frozen=True)
class ReadinessEvaluation:
    candidate_id: str
    candidate_digest: str
    profile_digest: str
    evaluation_at: datetime
    evidence_references: tuple[tuple[str, str], ...]
    dataset_receipts: tuple[tuple[str, str], ...]
    checks: tuple[ReadinessCheck, ...]
    accounting: DatasetAccounting
    namespace: str
    version: str = VERSION

    @property
    def digest(self) -> str:
        return digest(self)

    @property
    def eligible(self) -> bool:
        return (
            bool(self.checks)
            and all(c.outcome in {"PASS", "WARN", "NOT_APPLICABLE"} for c in self.checks)
            and self.namespace == "NON_MARKET_TEST"
        )

    @property
    def financial_eligible(self) -> bool:
        return False


@dataclass(frozen=True)
class ReleaseManifest:
    candidate_id: str
    candidate_digest: str
    profile_id: str
    profile_version: str
    profile_digest: str
    financial_as_of: date
    knowledge_cutoff: datetime
    dataset_references: tuple[DatasetPin, ...]
    readiness_evaluation_digest: str
    quality_report_digest: str
    lineage_report_digest: str
    source_rights_digest: str
    source_authority_digest: str
    review_state_digest: str
    reprocess_state_digest: str
    dependency_coverage_digest: str
    exclusion_accounting: tuple[Exclusion, ...]
    parent_release_id: str | None
    creation_timestamp: datetime
    namespace: str
    manifest_version: str = VERSION

    @property
    def digest(self) -> str:
        return digest(self)

    @property
    def release_id(self) -> str:
        return "release-" + self.digest

    @property
    def canonical_bytes(self) -> bytes:
        return pack(self).encode()


@dataclass(frozen=True)
class ReleaseApproval:
    approval_id: str
    candidate_id: str
    candidate_digest: str
    evaluation_digest: str
    manifest_digest: str
    profile_digest: str
    source_rights_digest: str
    source_authority_digest: str
    approval_at: datetime
    approved_purpose: str
    authority_reference: str
    kind: str = "EXTERNAL_AUTHORITY"
    expires_at: datetime | None = None
    target_release: str | None = None
    revoked: bool = False
    reviewer_identity: str | None = None
    reviewer_attestation: Any = None

    @property
    def digest(self) -> str:
        return digest(self)


@dataclass(frozen=True)
class SignatureReceipt:
    manifest_digest: str
    verification_state: str
    signer_identity: str
    verified_at: datetime
    expires_at: datetime | None = None
    revoked: bool = False


@dataclass(frozen=True)
class WarehouseReceipt:
    candidate_id: str
    candidate_digest: str
    dataset_versions: tuple[str, ...]
    manifest_digests: tuple[str, ...]
    expected_row_counts: tuple[int, ...]
    actual_row_counts: tuple[int, ...]
    synchronization_time: datetime
    synchronization_status: str
    warehouse_target_identity: str = "NON_MARKET_CONTROL"
    warehouse_schema_version: str = VERSION
    integrity_evidence: str | None = None


@dataclass(frozen=True)
class ApprovedRelease:
    release_id: str
    manifest_digest: str
    profile_id: str
    profile_version: str
    publication_state: str
    financial_as_of: date
    knowledge_cutoff: datetime
    approved_dataset_versions: tuple[str, ...]
    consumer_purpose: str
    namespace: str
    financial_eligible: bool = field(default=False, init=False)


def control_profile(known_from: datetime) -> ReleaseProfilePolicy:
    return ReleaseProfilePolicy(
        "non-market-control",
        "control-v1",
        ("CONTROL",),
        (DomainRule("source_observations", ("canonical/v1", "canonical/v2")),),
        (DomainRule("optional-control", ("canonical/v1",)),),
        known_from,
        namespace="NON_MARKET_TEST",
        required_evidence_category="NON_MARKET_STRUCTURAL_CONTROL",
        signature_policy="NOT_REQUIRED",
        warehouse_policy="NOT_APPLICABLE",
    )


def control_evidence(
    candidate: ReleaseCandidate,
    policy: ReleaseProfilePolicy,
    generated_at: datetime,
    *,
    claims: tuple[CheckClaim, ...] = (),
    omit: tuple[str, ...] = (),
    suffix: str = "quality",
) -> ReleaseEvidence:
    overrides = {c.check_id: c for c in claims}
    body: dict[str, Any] = {
        "candidate_id": candidate.candidate_id,
        "candidate_digest": candidate.digest,
        "profile_digest": policy.digest,
        "dataset_manifests": [p.manifest_digest for p in candidate.datasets],
        "checks": [],
    }
    for key in CHECKS:
        if key not in omit:
            claim = overrides.get(key, CheckClaim(key))
            scope = asdict(claim.scope)
            for k in ("valid_from", "valid_to"):
                if scope[k] is not None:
                    scope[k] = scope[k].isoformat()
            body["checks"].append(
                {
                    "check_id": claim.check_id,
                    "state": claim.state,
                    "scope": scope,
                    "severity": claim.severity,
                }
            )
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return ReleaseEvidence(
        "evidence-" + digest((candidate.digest, generated_at, suffix, raw)),
        "quality",
        candidate.candidate_id,
        candidate.digest,
        policy.digest,
        tuple(p.manifest_digest for p in candidate.datasets),
        generated_at,
        candidate.knowledge_cutoff,
        "NON_MARKET_TEST_RUNNER",
        raw,
    )
