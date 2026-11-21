"""OD12 versioned non-market consumer contracts; no import-time I/O."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from omegadata.canonical_storage.contracts import fingerprint, timestamp, token

CONTRACT = "od12/v1"
HTTP_CODES = {
    "CONSUMER_AUTHENTICATION_REQUIRED": 401,
    "CONSUMER_AUTHENTICATION_INVALID": 401,
    "WRONG_CONSUMER_PURPOSE": 403,
    "SOURCE_RIGHTS_BLOCKED": 403,
    "SOURCE_AUTHORITY_UNVERIFIED": 403,
    "PAYLOAD_DISCLOSURE_NOT_PERMITTED": 403,
    "EXPORT_NOT_PERMITTED": 403,
    "UNKNOWN_RELEASE": 404,
    "DATASET_NOT_IN_RELEASE": 404,
    "UNIVERSE_SNAPSHOT_UNAVAILABLE": 404,
    "UNPUBLISHED_RELEASE": 409,
    "REVOKED_RELEASE": 409,
    "MANIFEST_INTEGRITY_FAILURE": 409,
    "DATASET_VERSION_MISMATCH": 409,
    "SCHEMA_VERSION_UNSUPPORTED": 409,
    "PRICE_BASIS_MISMATCH": 409,
    "VOLUME_BASIS_MISMATCH": 409,
    "FUTURE_INFORMATION": 409,
    "UNIVERSE_COVERAGE_UNKNOWN": 409,
    "HISTORICAL_INFORMATION_SCOPE_UNSUPPORTED": 409,
    "ADJUSTMENT_CONTEXT_MISMATCH": 409,
    "UNRESOLVED_CRITICAL_REVIEW": 409,
    "RELEASE_REQUIREMENTS_BLOCKED": 409,
    "PAGINATION_CURSOR_INVALID": 422,
    "QUERY_RESOURCE_LIMIT": 422,
    "INVALID_REQUEST_CONTRACT": 422,
    "UNIVERSE_SCOPE_MISMATCH": 422,
    "UNIVERSE_VIEW_UNSUPPORTED": 422,
    "EXPORT_FORMAT_UNSUPPORTED": 422,
    "PRODUCTION_CAPABILITY_DISABLED": 503,
    "DEPENDENCY_UNAVAILABLE": 503,
    "READ_ONLY_DEPENDENCIES_REQUIRED": 503,
}


class ConsumerError(ValueError):
    def __init__(self, reason_code: str):
        self.reason_code = reason_code if reason_code in HTTP_CODES else "DEPENDENCY_UNAVAILABLE"
        self.http_status = HTTP_CODES[self.reason_code]
        super().__init__(self.reason_code)


def utc(value: datetime) -> datetime:
    timestamp(value)
    if value is None:
        raise ConsumerError("INVALID_REQUEST_CONTRACT")
    return value.astimezone(UTC)


@dataclass(frozen=True)
class RuntimePolicy:
    clock: Callable[[], datetime]
    maximum_page_size: int = 100
    maximum_rows: int = 100000
    maximum_files: int = 64
    maximum_export_rows: int = 10000
    maximum_export_bytes: int = 2000000
    maximum_cursors: int = 256
    cursor_lifetime_seconds: int = 300
    version: str = "od12.runtime/v1"
    production_enabled: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        bounds = (
            (self.maximum_page_size, 1, 1000),
            (self.maximum_rows, 1, 100000),
            (self.maximum_files, 1, 64),
            (self.maximum_export_rows, 1, 100000),
            (self.maximum_export_bytes, 1024, 8000000),
            (self.maximum_cursors, 1, 4096),
            (self.cursor_lifetime_seconds, 1, 3600),
        )
        if (
            not callable(self.clock)
            or any(type(v) is not int or not lo <= v <= hi for v, lo, hi in bounds)
            or self.maximum_export_rows > self.maximum_rows
        ):
            raise ConsumerError("QUERY_RESOURCE_LIMIT")


@dataclass(frozen=True)
class Capability:
    capability_id: str
    purpose: str
    namespace: str
    release_ids: tuple[str, ...]
    profiles: tuple[tuple[str, str], ...]
    dataset_ids: tuple[str, ...]
    valid_from: datetime
    expires_at: datetime
    allow_payload: bool = False
    allow_export: bool = False
    revoked: bool = False

    def __post_init__(self) -> None:
        token(self.capability_id)
        utc(self.valid_from)
        utc(self.expires_at)
        if self.expires_at <= self.valid_from or self.purpose not in {
            "NON_MARKET_CONTROL",
            "AUDIT",
            "RESEARCH",
            "BACKTEST",
            "SIGNAL_COMPUTATION",
            "LIVE_SIGNAL",
        }:
            raise ConsumerError("INVALID_REQUEST_CONTRACT")
        for values in (self.release_ids, self.profiles, self.dataset_ids):
            if (
                type(values) is not tuple
                or not 1 <= len(values) <= 64
                or len(set(values)) != len(values)
            ):
                raise ConsumerError("QUERY_RESOURCE_LIMIT")
        if any(type(v) is not bool for v in (self.allow_payload, self.allow_export, self.revoked)):
            raise ConsumerError("INVALID_REQUEST_CONTRACT")


def calendar_date(value: Any) -> date:
    if type(value) is date:
        return value
    if type(value) is str and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return date.fromisoformat(value)
    raise ValueError("CALENDAR_DATE_REQUIRED")


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AccessRequest(ContractModel):
    release_profile_id: str = Field(min_length=1, max_length=160)
    release_profile_version: str = Field(min_length=1, max_length=160)
    release_manifest_digest: str = Field(pattern="^[a-f0-9]{64}$")
    access_at: AwareDatetime

    @field_validator("access_at")
    @classmethod
    def time(cls, value: datetime) -> datetime:
        return utc(value)

    @field_validator("release_profile_id", "release_profile_version")
    @classmethod
    def identity(cls, value: str) -> str:
        token(value)
        return value


class ObservationRequest(AccessRequest):
    dataset_version_id: str = Field(min_length=1, max_length=160)
    schema_version: str = Field(min_length=1, max_length=64)
    decision_known_at: AwareDatetime
    valid_from: date
    valid_to: date
    price_basis: str = Field(min_length=1, max_length=64)
    volume_basis: str = Field(min_length=1, max_length=64)
    security_ids: tuple[str, ...] | None = Field(default=None, max_length=1000)
    listing_ids: tuple[str, ...] | None = Field(default=None, max_length=1000)
    exchange: str | None = Field(default=None, max_length=160)
    page_size: int = Field(ge=1, le=1000)
    cursor: str | None = Field(default=None, max_length=256)
    universe_snapshot_id: str | None = Field(default=None, max_length=160)
    universe_id: str | None = Field(default=None, max_length=160)
    membership_policy_version: str | None = Field(default=None, max_length=160)
    membership_knowledge_cutoff: AwareDatetime | None = None
    identity_granularity: Literal["SECURITY", "LISTING"] | None = None
    universe_view: Literal[
        "MEMBERSHIP_VIEW", "RESEARCH_ELIGIBILITY_VIEW", "EXECUTION_ELIGIBILITY_VIEW"
    ] = "MEMBERSHIP_VIEW"

    @field_validator("valid_from", "valid_to", mode="before")
    @classmethod
    def dates(cls, value: Any) -> date:
        return calendar_date(value)

    @field_validator("decision_known_at", "membership_knowledge_cutoff")
    @classmethod
    def times(cls, value: datetime | None) -> datetime | None:
        return utc(value) if value is not None else None

    @field_validator("security_ids", "listing_ids")
    @classmethod
    def ids(cls, values: tuple[str, ...] | None) -> tuple[str, ...] | None:
        if values is not None:
            if len(set(values)) != len(values):
                raise ValueError("DUPLICATE_FILTER")
            for v in values:
                token(v)
            return tuple(sorted(values))
        return None

    @field_validator("dataset_version_id", "exchange")
    @classmethod
    def tokens(cls, value: str | None) -> str | None:
        if value is not None:
            token(value)
        return value

    @model_validator(mode="after")
    def intervals(self) -> ObservationRequest:
        if self.valid_to <= self.valid_from or (self.valid_to - self.valid_from).days > 3660:
            raise ValueError("VALID_INTERVAL")
        values = (
            self.universe_id,
            self.membership_policy_version,
            self.membership_knowledge_cutoff,
            self.identity_granularity,
        )
        if self.universe_snapshot_id is not None and any(v is None for v in values):
            raise ValueError("UNIVERSE_BINDING_REQUIRED")
        if self.universe_snapshot_id is None and any(v is not None for v in values):
            raise ValueError("UNIVERSE_BINDING_REQUIRED")
        return self

    @property
    def filter_digest(self) -> str:
        return fingerprint(self.model_dump(mode="json", exclude={"cursor"}))


class ExportRequest(ObservationRequest):
    format: Literal["JSON", "ARROW"]

    @property
    def filter_digest(self) -> str:
        return fingerprint(self.model_dump(mode="json", exclude={"cursor", "format"}))


class UniverseRequest(AccessRequest):
    decision_known_at: AwareDatetime
    valid_at: date
    universe_id: str = Field(min_length=1, max_length=160)
    universe_snapshot_id: str = Field(min_length=1, max_length=160)
    membership_policy_version: str = Field(min_length=1, max_length=160)
    identity_granularity: Literal["SECURITY", "LISTING"]
    universe_view: Literal[
        "MEMBERSHIP_VIEW", "RESEARCH_ELIGIBILITY_VIEW", "EXECUTION_ELIGIBILITY_VIEW"
    ] = "MEMBERSHIP_VIEW"

    @field_validator("valid_at", mode="before")
    @classmethod
    def date_only(cls, value: Any) -> date:
        return calendar_date(value)


class NumericValue(ContractModel):
    numeric_type: Literal["DECIMAL", "RATIONAL", "NULL"]
    decimal: str | None = None
    numerator: str | None = None
    denominator: str | None = None
    state: Literal["PRESENT", "MISSING", "UNKNOWN", "UNAVAILABLE", "INVALID"]


class LineageReference(ContractModel):
    kind: str
    identity: str
    digest: str


class ConsumerRecord(ContractModel):
    observation_id: str
    observation_revision_id: str
    security_id: str | None
    listing_id: str | None
    exchange: str | None
    trade_date: date
    session_date: date
    field_semantics: str
    value: NumericValue
    currency: str | None
    price_unit: str | None
    volume_unit: str | None
    price_basis: str
    volume_basis: str | None
    known_from: AwareDatetime
    known_to: AwareDatetime | None
    source_artifact_reference: str
    source_record_reference: str
    source_row_ordinal: int | None
    observation_classification: Literal["NON_MARKET_STRUCTURAL_CONTROL"]
    quality_state: str
    hard_block_reasons: tuple[str, ...]
    lineage: tuple[LineageReference, ...]
    financial_eligible: Literal[False] = False


class Pagination(ContractModel):
    version: str = "od12.pagination/v1"
    page_size: int
    total_eligible_records: int
    next_cursor: str | None
    cursor_semantics: str = "OPAQUE_SERVER_SIDE_NON_AUTHORIZING"


class ConsumerPage(ContractModel):
    api_contract_version: str = CONTRACT
    release_id: str
    release_profile: str
    release_profile_version: str
    release_manifest_digest: str
    publication_namespace: Literal["NON_MARKET_TEST"] = "NON_MARKET_TEST"
    dataset_id: str
    dataset_version_id: str
    schema_version: str
    financial_as_of: date
    access_at: AwareDatetime
    decision_known_at: AwareDatetime
    dataset_knowledge_cutoff: AwareDatetime
    valid_from: date
    valid_to: date
    price_basis: str
    volume_basis: str | None
    consumer_profile: Literal["NON_MARKET_CONTROL"] = "NON_MARKET_CONTROL"
    canonical_query_profile: Literal["AUDIT"] = "AUDIT"
    records: tuple[ConsumerRecord, ...]
    excluded_records: tuple[dict[str, Any], ...]
    exclusion_summary: dict[str, int]
    provenance_summary: dict[str, Any]
    coverage_status: str
    financial_eligibility: Literal[False] = False
    financial_eligible: Literal[False] = False
    historical_information_replay: bool
    actual_historical_publication_availability: bool
    pagination: Pagination
