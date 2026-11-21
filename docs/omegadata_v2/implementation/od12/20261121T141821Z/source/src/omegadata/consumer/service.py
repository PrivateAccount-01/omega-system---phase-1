"""Read-only request composition. No legacy app, path discovery or authority fallback."""

from __future__ import annotations

import re
from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from omegadata.canonical_storage.contracts import Query, fingerprint, token
from omegadata.canonical_storage.store import CanonicalStore
from omegadata.consumer import contracts as c
from omegadata.consumer.authority import CapabilityProvider
from omegadata.consumer.pagination import CursorRegistry, Key
from omegadata.publication.contracts import ApprovedRelease, ReleaseManifest
from omegadata.publication.repository import PublicationRepository
from omegadata.universe.contracts import EligibilityPolicy, UniverseContext, UniverseSnapshot
from omegadata.universe.snapshots import get_universe_as_of


def translate(error: Exception) -> c.ConsumerError:
    code = getattr(error, "reason_code", "DEPENDENCY_UNAVAILABLE")
    mapping = {
        "PUBLICATION_REFERENCE_MISSING": "UNKNOWN_RELEASE",
        "APPROVED_RELEASE_UNAVAILABLE": "UNKNOWN_RELEASE",
        "UNPUBLISHED_CANDIDATE": "UNPUBLISHED_RELEASE",
        "PUBLICATION_NOT_YET_KNOWN": "UNPUBLISHED_RELEASE",
        "RELEASE_REVOKED": "REVOKED_RELEASE",
        "CURRENT_RELEASE_REQUIREMENTS_BLOCKED": "RELEASE_REQUIREMENTS_BLOCKED",
        "CONSUMER_PROFILE_PURPOSE_MISMATCH": "WRONG_CONSUMER_PURPOSE",
        "PRODUCTION_CONSUMER_CAPABILITY_DISABLED": "PRODUCTION_CAPABILITY_DISABLED",
        "SOURCE_SCOPE_BLOCKED": "SOURCE_RIGHTS_BLOCKED",
        "UNKNOWN_DATASET_VERSION": "DATASET_NOT_IN_RELEASE",
        "AVAILABILITY_UNKNOWN": "HISTORICAL_INFORMATION_SCOPE_UNSUPPORTED",
        "UPSTREAM_PIN_MISSING_OR_CHANGED": "UNIVERSE_SNAPSHOT_UNAVAILABLE",
    }
    if "MANIFEST" in code:
        code = "MANIFEST_INTEGRITY_FAILURE"
    return c.ConsumerError(mapping.get(code, code))


class PinnedUniverses:
    def __init__(
        self,
        store: CanonicalStore,
        entries: tuple[tuple[str, UniverseContext, EligibilityPolicy, tuple[str, str, str]], ...],
    ):
        if (
            not store.read_only
            or type(entries) is not tuple
            or len(entries) > 64
            or len({e[0] for e in entries}) != len(entries)
        ):
            raise c.ConsumerError("READ_ONLY_DEPENDENCIES_REQUIRED")
        self._store = store
        self._entries = entries

    def resolve(
        self,
        manifest: ReleaseManifest,
        snapshot_id: str,
        universe_id: str,
        policy_version: str,
        valid_at: date,
        known_at: datetime,
        granularity: str,
        view: str,
    ) -> UniverseSnapshot:
        choices = [e for e in self._entries if e[0] == snapshot_id]
        if len(choices) != 1:
            raise c.ConsumerError("UNIVERSE_SNAPSHOT_UNAVAILABLE")
        identity, x, policy, reference = choices[0]
        if not any(
            (p.domain, p.dataset_version, p.manifest_digest) == reference
            and p.storage_kind == "TRANSACTIONAL_METADATA"
            for p in manifest.dataset_references
        ):
            raise c.ConsumerError("UNIVERSE_SNAPSHOT_UNAVAILABLE")
        if x.mode != "CANARY_ONLY":
            raise c.ConsumerError("SOURCE_RIGHTS_BLOCKED")
        try:
            snapshot = self._store.read_domain(reference, known_at)
        except (ValueError, OSError, KeyError) as error:
            raise translate(error) from None
        if (
            type(snapshot) is not UniverseSnapshot
            or snapshot.universe_snapshot_id != identity
            or snapshot.universe_id != universe_id
            or snapshot.policy_version != policy_version
            or x.definition.identity_granularity != granularity
            or snapshot.valid_at != valid_at
            or snapshot.known_at != known_at
        ):
            raise c.ConsumerError("UNIVERSE_SCOPE_MISMATCH")
        required = {
            "MEMBERSHIP_VIEW": "MEMBERSHIP",
            "RESEARCH_ELIGIBILITY_VIEW": "RESEARCH",
            "EXECUTION_ELIGIBILITY_VIEW": "EXECUTION",
        }
        if required.get(view) != policy.view:
            raise c.ConsumerError("UNIVERSE_VIEW_UNSUPPORTED")
        expected = get_universe_as_of(x, valid_at, known_at, policy, x.source_snapshot_id)
        if expected.canonical_json != snapshot.canonical_json:
            raise c.ConsumerError("UNIVERSE_SCOPE_MISMATCH")
        if snapshot.coverage_state != "COMPLETE_FOR_DECLARED_NON_MARKET_SCOPE":
            raise c.ConsumerError("UNIVERSE_COVERAGE_UNKNOWN")
        return snapshot


def numeric(row: dict[str, Any]) -> c.NumericValue:
    value = row["value"]
    state = row["value_state"]
    if value is None:
        return c.NumericValue(numeric_type="NULL", state=state)
    if type(value) is not Decimal or not value.is_finite():
        raise c.ConsumerError("INVALID_REQUEST_CONTRACT")
    numerator = row.get("rational_numerator")
    denominator = row.get("rational_denominator")
    return c.NumericValue(
        numeric_type="RATIONAL" if numerator is not None else "DECIMAL",
        decimal=str(value),
        numerator=numerator,
        denominator=denominator,
        state=state,
    )


def wire_record(row: dict[str, Any]) -> c.ConsumerRecord:
    if (
        row["source_rights_state"] != "NON_MARKET_CONTROL"
        or row["observation_classification"] != "NON_MARKET_STRUCTURAL_CONTROL"
        or "SOURCE_RIGHTS_DENIED" in row["hard_block_reasons"]
    ):
        raise c.ConsumerError("SOURCE_RIGHTS_BLOCKED")
    try:
        for name in (
            "observation_id",
            "observation_revision_id",
            "security_id",
            "listing_id",
            "exchange",
            "currency",
            "price_unit",
            "volume_unit",
            "source_artifact_identity",
            "source_record_identity",
            "field_semantics",
            "price_basis",
            "volume_basis",
        ):
            if row[name] is not None:
                token(row[name])
        for label in (row["quality_state"], *row["hard_block_reasons"]):
            if not isinstance(label, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,127}", label):
                raise ValueError("UNSAFE_DISCLOSURE_LABEL")
        for kind, identity, digest in row["lineage"]:
            token(kind)
            token(identity)
            if not re.fullmatch(r"[a-f0-9]{64}", digest):
                raise ValueError("UNSAFE_DISCLOSURE_REFERENCE")
    except (ValueError, TypeError, KeyError):
        raise c.ConsumerError("SOURCE_AUTHORITY_UNVERIFIED") from None
    return c.ConsumerRecord(
        observation_id=row["observation_id"],
        observation_revision_id=row["observation_revision_id"],
        security_id=row["security_id"],
        listing_id=row["listing_id"],
        exchange=row["exchange"],
        trade_date=row["trade_date"],
        session_date=row["session_date"],
        field_semantics=row["field_semantics"],
        value=numeric(row),
        currency=row["currency"],
        price_unit=row["price_unit"],
        volume_unit=row["volume_unit"],
        price_basis=row["price_basis"],
        volume_basis=row["volume_basis"],
        known_from=row["known_from"],
        known_to=row["known_to"],
        source_artifact_reference=row["source_artifact_identity"],
        source_record_reference=row["source_record_identity"],
        source_row_ordinal=row["source_row_ordinal"],
        observation_classification=row["observation_classification"],
        quality_state=row["quality_state"],
        hard_block_reasons=row["hard_block_reasons"],
        lineage=tuple(
            c.LineageReference(kind=k, identity=i, digest=d) for k, i, d in row["lineage"]
        ),
    )


def order(row: c.ConsumerRecord) -> Key:
    return (
        row.trade_date.isoformat(),
        row.security_id or "",
        row.listing_id or "",
        row.observation_revision_id,
    )


class ConsumerService:
    def __init__(
        self,
        publication: PublicationRepository,
        store: CanonicalStore,
        universe: PinnedUniverses | None,
        capabilities: CapabilityProvider,
        policy: c.RuntimePolicy,
    ):
        if publication.read_only is not True or store.read_only is not True:
            raise c.ConsumerError("READ_ONLY_DEPENDENCIES_REQUIRED")
        self._publication = publication
        self._store = store
        self._universe = universe
        self._capabilities = capabilities
        self._policy = policy
        self._cursors = CursorRegistry(policy)

    def resolve(
        self, authorization: str | None, release_id: str, q: c.AccessRequest
    ) -> tuple[c.Capability, ReleaseManifest, ApprovedRelease, datetime]:
        now = c.utc(self._policy.clock())
        if authorization is None:
            raise c.ConsumerError("CONSUMER_AUTHENTICATION_REQUIRED")
        if not authorization.startswith("Bearer "):
            raise c.ConsumerError("CONSUMER_AUTHENTICATION_INVALID")
        cap = self._capabilities.authenticate(authorization[7:], now)
        if cap.purpose != "NON_MARKET_CONTROL" or cap.namespace != "NON_MARKET_TEST":
            raise c.ConsumerError("PRODUCTION_CAPABILITY_DISABLED")
        if (
            release_id not in cap.release_ids
            or (q.release_profile_id, q.release_profile_version) not in cap.profiles
        ):
            raise c.ConsumerError("UNKNOWN_RELEASE")
        if q.access_at > now:
            raise c.ConsumerError("FUTURE_INFORMATION")
        try:
            token(release_id)
            approved = self._publication.resolve(
                q.release_profile_id,
                "NON_MARKET_TEST",
                q.access_at,
                purpose="CONTROL",
                release_id=release_id,
            )
            current = self._publication.resolve(
                q.release_profile_id,
                "NON_MARKET_TEST",
                now,
                purpose="CONTROL",
                release_id=release_id,
            )
            m = self._publication.read_manifest(release_id)
            if (
                m.digest != q.release_manifest_digest
                or current.manifest_digest != m.digest
                or approved.manifest_digest != m.digest
                or m.profile_version != q.release_profile_version
            ):
                raise c.ConsumerError("MANIFEST_INTEGRITY_FAILURE")
            return cap, m, approved, now
        except c.ConsumerError:
            raise
        except (ValueError, OSError, KeyError) as error:
            raise translate(error) from None

    def release(
        self, authorization: str | None, release_id: str, q: c.AccessRequest
    ) -> dict[str, Any]:
        cap, m, approved, now = self.resolve(authorization, release_id, q)
        return {
            "api_contract_version": c.CONTRACT,
            "release_id": approved.release_id,
            "release_profile": m.profile_id,
            "release_profile_version": m.profile_version,
            "release_manifest_digest": m.digest,
            "publication_namespace": "NON_MARKET_TEST",
            "publication_state": approved.publication_state,
            "financial_as_of": m.financial_as_of.isoformat(),
            "dataset_knowledge_cutoff": m.knowledge_cutoff.isoformat(),
            "access_at": q.access_at.isoformat(),
            "financial_eligible": False,
            "exclusion_accounting": [
                {"record_id": e.record_id, "scope": e.scope, "reason": e.reason}
                for e in m.exclusion_accounting
            ],
        }

    def _dataset(self, cap: c.Capability, m: ReleaseManifest, dataset_id: str) -> dict[str, Any]:
        if dataset_id not in cap.dataset_ids:
            raise c.ConsumerError("DATASET_NOT_IN_RELEASE")
        found = []
        try:
            for pin in m.dataset_references:
                if pin.storage_kind != "PARQUET":
                    continue
                manifest = self._store.manifest(pin.dataset_version)
                if manifest["dataset_id"] == dataset_id:
                    if (
                        fingerprint(manifest) != pin.manifest_digest
                        or manifest["schema_fingerprint"] != pin.schema_fingerprint
                    ):
                        raise c.ConsumerError("MANIFEST_INTEGRITY_FAILURE")
                    found.append(manifest)
        except (ValueError, OSError, KeyError) as error:
            raise translate(error) from None
        if len(found) != 1:
            raise c.ConsumerError("DATASET_NOT_IN_RELEASE")
        manifest = found[0]
        if manifest["source_rights_state"] != "NON_MARKET_CONTROL":
            raise c.ConsumerError("SOURCE_RIGHTS_BLOCKED")
        if (
            manifest["total_rows"] > self._policy.maximum_rows
            or len(manifest["file_entries"]) > self._policy.maximum_files
        ):
            raise c.ConsumerError("QUERY_RESOURCE_LIMIT")
        return manifest

    def datasets(
        self, authorization: str | None, release_id: str, q: c.AccessRequest
    ) -> dict[str, Any]:
        cap, m, approved, now = self.resolve(authorization, release_id, q)
        items = []
        for identity in cap.dataset_ids:
            try:
                manifest = self._dataset(cap, m, identity)
            except c.ConsumerError as error:
                if error.reason_code == "DATASET_NOT_IN_RELEASE":
                    continue
                raise
            items.append(
                {
                    "dataset_id": identity,
                    "dataset_version_id": manifest["dataset_version_id"],
                    "schema_version": manifest["schema_version"],
                    "dataset_manifest_digest": fingerprint(manifest),
                    "price_basis": manifest["price_basis"],
                    "volume_basis": manifest["volume_basis"],
                    "coverage_status": manifest["coverage_state"],
                }
            )
        self.resolve(authorization, release_id, q)
        return {
            "api_contract_version": c.CONTRACT,
            "release_id": release_id,
            "release_manifest_digest": m.digest,
            "datasets": items,
            "visibility_scope": "CAPABILITY_FILTERED",
            "financial_eligible": False,
        }

    def observations(
        self, authorization: str | None, release_id: str, dataset_id: str, q: c.ObservationRequest
    ) -> c.ConsumerPage:
        cap, m, approved, now = self.resolve(authorization, release_id, q)
        if not cap.allow_payload:
            raise c.ConsumerError("PAYLOAD_DISCLOSURE_NOT_PERMITTED")
        manifest = self._dataset(cap, m, dataset_id)
        if (manifest["dataset_version_id"], manifest["schema_version"]) != (
            q.dataset_version_id,
            q.schema_version,
        ):
            raise c.ConsumerError("DATASET_VERSION_MISMATCH")
        if manifest["price_basis"] != q.price_basis:
            raise c.ConsumerError("PRICE_BASIS_MISMATCH")
        requested_volume = None if q.volume_basis == "NONE" else q.volume_basis
        if manifest["volume_basis"] != requested_volume:
            raise c.ConsumerError("VOLUME_BASIS_MISMATCH")
        if q.decision_known_at > m.knowledge_cutoff or q.decision_known_at > q.access_at:
            raise c.ConsumerError("HISTORICAL_INFORMATION_SCOPE_UNSUPPORTED")
        if q.page_size > self._policy.maximum_page_size:
            raise c.ConsumerError("QUERY_RESOURCE_LIMIT")
        membership = None
        if q.universe_snapshot_id is not None:
            if "universe_snapshots" not in cap.dataset_ids:
                raise c.ConsumerError("DATASET_NOT_IN_RELEASE")
            if self._universe is None:
                raise c.ConsumerError("UNIVERSE_SNAPSHOT_UNAVAILABLE")
            if (
                q.membership_knowledge_cutoff != q.decision_known_at
                or q.valid_to != q.valid_from + timedelta(days=1)
            ):
                raise c.ConsumerError("UNIVERSE_SCOPE_MISMATCH")
            membership = self._universe.resolve(
                m,
                q.universe_snapshot_id,
                q.universe_id or "",
                q.membership_policy_version or "",
                q.valid_from,
                q.decision_known_at,
                q.identity_granularity or "",
                q.universe_view,
            )
            if any(v.security_id is None or v.listing_id is None for v in membership.decisions):
                raise c.ConsumerError("UNIVERSE_COVERAGE_UNKNOWN")
        binding = fingerprint(
            (
                cap,
                m.digest,
                q.dataset_version_id,
                fingerprint(manifest),
                q.filter_digest,
                self._policy.version,
            )
        )
        last = self._cursors.resume(q.cursor, binding, now)
        query = Query(
            q.dataset_version_id,
            dataset_id,
            q.valid_from,
            q.valid_to,
            q.decision_known_at,
            q.price_basis,
            "AUDIT",
            q.security_ids,
            q.listing_ids,
            q.exchange,
            maximum_rows=self._policy.maximum_rows,
            maximum_files=self._policy.maximum_files,
        )
        try:
            result = self._store.query(query)
        except (ValueError, OSError, KeyError) as error:
            raise translate(error) from None
        exclusions: list[dict[str, Any]] = []
        for item in result.excluded:
            reason = (
                "UNKNOWN_INFORMATION_AVAILABILITY"
                if item["reason"] == "AVAILABILITY_UNKNOWN"
                else item["reason"]
            )
            exclusions.append({"reason_code": reason, "retrospective_audit_only": True})
        rows = []
        for row in result.rows:
            # Independent disclosure/temporal checks remain even with injected query dependencies.
            if (
                row["known_from"] is None
                or row["known_from"] > q.decision_known_at
                or any(
                    row[t] is not None and row[t] > q.decision_known_at
                    for t in ("published_at", "observed_at")
                )
            ):
                raise c.ConsumerError("FUTURE_INFORMATION")
            if row["price_basis"] != q.price_basis or row["volume_basis"] != requested_volume:
                raise c.ConsumerError(
                    "PRICE_BASIS_MISMATCH"
                    if row["price_basis"] != q.price_basis
                    else "VOLUME_BASIS_MISMATCH"
                )
            if membership is not None:
                key = (
                    row["security_id"]
                    if q.identity_granularity == "SECURITY"
                    else row["listing_id"]
                )
                identities = (
                    membership.member_identities
                    if q.universe_view == "MEMBERSHIP_VIEW"
                    else membership.included_member_ids
                )
                if key not in identities:
                    exclusions.append(
                        {
                            "reason_code": "EXCLUDED_BY_UNIVERSE",
                            "observation_revision_id": row["observation_revision_id"],
                        }
                    )
                    continue
            if manifest["layer"] == "DERIVED" and not {
                "raw_observation",
                "adjustment_context",
                "adjustment_result",
                "action_history",
                "parameter_availability",
            } <= {ref[0] for ref in row["lineage"]}:
                raise c.ConsumerError("ADJUSTMENT_CONTEXT_MISMATCH")
            rows.append(wire_record(row))
        rows.sort(key=order)
        if len({order(r) for r in rows}) != len(rows):
            raise c.ConsumerError("MANIFEST_INTEGRITY_FAILURE")
        if last is not None and last not in {order(r) for r in rows}:
            raise c.ConsumerError("PAGINATION_CURSOR_INVALID")
        remaining = [r for r in rows if last is None or order(r) > last]
        selected = remaining[: q.page_size]
        cursor = (
            self._cursors.issue(binding, order(selected[-1]), now, cap.expires_at)
            if len(remaining) > len(selected)
            else None
        )
        historical = False
        if cap.valid_from <= q.decision_known_at < cap.expires_at:
            try:
                self._publication.resolve(
                    m.profile_id,
                    "NON_MARKET_TEST",
                    q.decision_known_at,
                    purpose="CONTROL",
                    release_id=release_id,
                )
                historical = True
            except (ValueError, OSError, KeyError):
                pass
        self.resolve(authorization, release_id, q)
        return c.ConsumerPage(
            release_id=release_id,
            release_profile=m.profile_id,
            release_profile_version=m.profile_version,
            release_manifest_digest=m.digest,
            dataset_id=dataset_id,
            dataset_version_id=q.dataset_version_id,
            schema_version=q.schema_version,
            financial_as_of=m.financial_as_of,
            access_at=q.access_at,
            decision_known_at=q.decision_known_at,
            dataset_knowledge_cutoff=m.knowledge_cutoff,
            valid_from=q.valid_from,
            valid_to=q.valid_to,
            price_basis=q.price_basis,
            volume_basis=requested_volume,
            records=tuple(selected),
            excluded_records=tuple(exclusions),
            exclusion_summary=dict(Counter(e["reason_code"] for e in exclusions)),
            provenance_summary={
                "dataset_manifest_digest": fingerprint(manifest),
                "release_manifest_digest": m.digest,
                "query_filter_digest": q.filter_digest,
                "source_classification": "NON_MARKET_STRUCTURAL_CONTROL",
                "files_verified": result.files_verified,
                "files_scanned": result.files_scanned,
                "candidate_knowledge_cutoff": m.knowledge_cutoff.isoformat(),
                "universe_snapshot_id": q.universe_snapshot_id,
                "registered_upstream_references": tuple(
                    sorted({(v.kind, v.identity, v.digest) for r in selected for v in r.lineage})
                ),
                "dataset_lineage_digest": fingerprint(manifest["upstream_references"]),
            },
            coverage_status=manifest["coverage_state"]
            if rows
            else "NO_ELIGIBLE_OBSERVATIONS_NOT_VERIFIED_ABSENCE",
            historical_information_replay=q.decision_known_at < q.access_at,
            actual_historical_publication_availability=historical,
            pagination=c.Pagination(
                page_size=q.page_size, total_eligible_records=len(rows), next_cursor=cursor
            ),
        )

    def universe(
        self, authorization: str | None, release_id: str, q: c.UniverseRequest
    ) -> dict[str, Any]:
        cap, m, approved, now = self.resolve(authorization, release_id, q)
        if "universe_snapshots" not in cap.dataset_ids:
            raise c.ConsumerError("DATASET_NOT_IN_RELEASE")
        if self._universe is None:
            raise c.ConsumerError("UNIVERSE_SNAPSHOT_UNAVAILABLE")
        if q.decision_known_at > m.knowledge_cutoff or q.decision_known_at > q.access_at:
            raise c.ConsumerError("HISTORICAL_INFORMATION_SCOPE_UNSUPPORTED")
        snap = self._universe.resolve(
            m,
            q.universe_snapshot_id,
            q.universe_id,
            q.membership_policy_version,
            q.valid_at,
            q.decision_known_at,
            q.identity_granularity,
            q.universe_view,
        )
        self.resolve(authorization, release_id, q)
        return {
            "api_contract_version": c.CONTRACT,
            "release_id": release_id,
            "universe_snapshot_id": snap.universe_snapshot_id,
            "universe_id": snap.universe_id,
            "identity_granularity": q.identity_granularity,
            "membership_policy_version": snap.policy_version,
            "membership_knowledge_cutoff": snap.known_at.isoformat(),
            "coverage_state": snap.coverage_state,
            "selected_claims": len(snap.selected_revision_ids),
            "decisions": [
                {
                    "revision_id": v.revision_id,
                    "security_id": v.security_id,
                    "listing_id": v.listing_id,
                    "status": v.status,
                    "reasons": v.reasons,
                }
                for v in snap.decisions
            ],
            "member_identities": snap.member_identities,
            "financial_eligible": False,
        }
