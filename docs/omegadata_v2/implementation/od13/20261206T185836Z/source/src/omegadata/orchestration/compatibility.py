"""Read-only OD09/OD10 proof adapters; OD11/OD12 authority stays separate."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from omegadata.canonical_storage.contracts import fingerprint
from omegadata.canonical_storage.store import CanonicalStore
from omegadata.orchestration.contracts import Effect, JobDefinition
from omegadata.orchestration.executor import structural_verifier
from omegadata.publication.reprocess import ImpactScope, reprocess_allowed
from omegadata.reconciliation.reviews import ReprocessCompletion, ReprocessRequest


class CanonicalVerifier:
    def __init__(self, store: CanonicalStore):
        if type(store) is not CanonicalStore:
            raise ValueError("EXACT_CANONICAL_STORE_REQUIRED")
        self.store = store

    def __call__(self, effect: Effect) -> bool:
        if effect.domain == "NON_MARKET_CONTROL":
            return structural_verifier(effect)
        if effect.domain != "OD10_AUDIT" or effect.schema_version != "od10.output/v1":
            return False
        try:
            value = json.loads(effect.payload_json)
            if set(value) != {
                "operation_id",
                "dataset_version_id",
                "manifest_digest",
                "schema_version",
            }:
                return False
            version = value["dataset_version_id"]
            if self.store.operation_version(value["operation_id"]) != version:
                return False
            manifest = self.store.manifest(version)
            verified = self.store.verify(version)
            return bool(
                verified["verified"]
                and manifest["commit_operation_id"] == value["operation_id"]
                and verified["manifest_digest"] == value["manifest_digest"] == fingerprint(manifest)
                and manifest["schema_version"] == value["schema_version"]
            )
        except (ValueError, KeyError, OSError, TypeError):
            return False

    def verify_for_job(self, effect: Effect, job: JobDefinition) -> bool:
        if not self(effect):
            return False
        if effect.domain == "NON_MARKET_CONTROL":
            return True
        try:
            from datetime import date

            import pyarrow as pa  # type: ignore[import-untyped]
            import pyarrow.parquet as pq  # type: ignore[import-untyped]

            value = json.loads(effect.payload_json)
            manifest = self.store.manifest(value["dataset_version_id"])
            if (
                manifest["consumer_profile"] != "AUDIT"
                or manifest["source_rights_state"] != "NON_MARKET_CONTROL"
                or manifest["financial_acceptance_state"] != "BLOCKED_REAL_DATA"
                or manifest["publication_state"] != "NOT_AUTHORIZED"
            ):
                return False
            first, last = (date.fromisoformat(d) for d in manifest["valid_time_scope"])
            if first < job.valid_from or last >= job.valid_to:
                return False
            if (
                manifest["total_rows"] > 100000
                or len(manifest["file_entries"]) > 64
                or sum(e["byte_length"] for e in manifest["file_entries"]) > 64 * 1024**2
            ):
                return False
            captured: dict[str, bytes] = {}
            self.store.verify(value["dataset_version_id"], _captured=captured)
            for raw in captured.values():
                stamps = (
                    pq.read_table(pa.BufferReader(raw), columns=["known_from"])
                    .column("known_from")
                    .to_pylist()
                )
                if any(t is None or t > job.knowledge_cutoff for t in stamps):
                    return False
            return True
        except (ValueError, KeyError, OSError, TypeError):
            return False


def verify_reprocessing(
    request: ReprocessRequest | None,
    completion: ReprocessCompletion | None,
    scope: ImpactScope | None,
    at: datetime,
    versions: tuple[str, ...] = (),
) -> bool:
    return reprocess_allowed(
        request,
        completion,
        scope,
        None,
        at,
        namespace="NON_MARKET_TEST",
        candidate_versions=versions,
    ).structural_allowed


def publication_authorized(*_: Any, **__: Any) -> bool:
    return False
