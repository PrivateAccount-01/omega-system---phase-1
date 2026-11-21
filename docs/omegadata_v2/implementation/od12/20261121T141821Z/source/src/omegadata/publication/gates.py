"""Pure timestamp, evidence-byte, signature and warehouse refusal contracts."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Any

from omegadata.publication import contracts as c


def freshness(generated: Any, evaluation: datetime, maximum_age_seconds: int) -> str:
    try:
        c.at(generated)
        c.at(evaluation)
        if type(maximum_age_seconds) is not int or not 0 <= maximum_age_seconds <= 604800:
            return "BLOCKED"
        return (
            "PASS"
            if timedelta(0) <= evaluation - generated <= timedelta(seconds=maximum_age_seconds)
            else "BLOCKED"
        )
    except (ValueError, TypeError, OverflowError):
        return "BLOCKED"


def evidence_claims(
    e: c.ReleaseEvidence, candidate: c.ReleaseCandidate, policy: c.ReleaseProfilePolicy
) -> tuple[c.CheckClaim, ...]:
    try:

        def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            out: dict[str, Any] = {}
            for k, v in pairs:
                if k in out:
                    raise ValueError("DUPLICATE_EVIDENCE_KEY")
                out[k] = v
            return out

        body = json.loads(e.body_json, object_pairs_hook=unique)
        if set(body) != {
            "candidate_id",
            "candidate_digest",
            "profile_digest",
            "dataset_manifests",
            "checks",
        }:
            raise ValueError("EVIDENCE_SCHEMA")
        if (
            body["candidate_id"],
            body["candidate_digest"],
            body["profile_digest"],
            tuple(body["dataset_manifests"]),
        ) != (
            candidate.candidate_id,
            candidate.digest,
            policy.digest,
            tuple(p.manifest_digest for p in candidate.datasets),
        ):
            raise ValueError("EVIDENCE_CONTENT_MISMATCH")
        if (e.candidate_id, e.candidate_digest, e.profile_digest, e.dataset_manifest_digests) != (
            candidate.candidate_id,
            candidate.digest,
            policy.digest,
            tuple(p.manifest_digest for p in candidate.datasets),
        ):
            raise ValueError("EVIDENCE_BINDING")
        claims = []
        if not isinstance(body["checks"], list) or len(body["checks"]) > 64:
            raise ValueError("EVIDENCE_RESOURCE_LIMIT")
        for row in body["checks"]:
            if set(row) != {"check_id", "state", "scope", "severity"}:
                raise ValueError("CHECK_SCHEMA")
            scope = row["scope"]
            if set(scope) != {"kind", "identities", "valid_from", "valid_to"}:
                raise ValueError("SCOPE_SCHEMA")
            claim = c.CheckClaim(
                row["check_id"],
                row["state"],
                c.BlockScope(
                    scope["kind"],
                    tuple(scope["identities"]),
                    date.fromisoformat(scope["valid_from"]) if scope["valid_from"] else None,
                    date.fromisoformat(scope["valid_to"]) if scope["valid_to"] else None,
                ),
                row["severity"],
            )
            if (
                claim.check_id not in c.CHECKS
                or claim.state
                not in {
                    "CONTROL_PASS",
                    "PASS",
                    "WARN",
                    "FAIL",
                    "BLOCKED",
                    "UNKNOWN",
                    "NOT_APPLICABLE",
                }
                or claim.severity not in {"P0", "P1", "P2", "P3"}
            ):
                raise ValueError("CHECK_VALUE")
            claims.append(claim)
        if len({r.check_id for r in claims}) != len(claims):
            raise ValueError("DUPLICATE_CHECK")
        return tuple(claims)
    except (KeyError, TypeError, ValueError, RecursionError) as error:
        raise c.PublicationError("EVIDENCE_CONTENT_OR_BINDING_INVALID") from error


def verify_signature(
    receipt: c.SignatureReceipt | None, manifest: bytes, policy: str, evaluation: datetime
) -> str:
    c.at(evaluation)
    if policy == "NOT_REQUIRED":
        return "SIGNATURE_NOT_REQUIRED"
    if policy != "REQUIRED":
        return "SIGNATURE_VERIFICATION_BLOCKED"
    if receipt is None:
        return "SIGNATURE_VERIFICATION_BLOCKED"
    if receipt.verification_state == "INVALID":
        return "SIGNATURE_INVALID"
    if receipt.manifest_digest != c.bytes_digest(manifest):
        return "SIGNATURE_SCOPE_MISMATCH"
    if receipt.revoked or receipt.expires_at is not None and evaluation >= receipt.expires_at:
        return "SIGNATURE_EXPIRED_OR_REVOKED"
    if freshness(receipt.verified_at, evaluation, 604800) != "PASS":
        return "SIGNATURE_VERIFICATION_BLOCKED"
    # No public-key trust anchor or verified signature bytes are supplied here.
    # A caller state string is not a cryptographic verification result.
    return "SIGNER_UNTRUSTED"


def verify_warehouse(
    receipt: c.WarehouseReceipt | None,
    candidate: c.ReleaseCandidate,
    policy: str,
    evaluation: datetime,
) -> str:
    c.at(evaluation)
    if policy == "NOT_APPLICABLE":
        return "NOT_APPLICABLE"
    if receipt is None:
        return "BLOCKED_EXTERNAL" if policy == "REQUIRED" else "OPTIONAL_MISSING"
    if (receipt.candidate_id, receipt.candidate_digest) != (
        candidate.candidate_id,
        candidate.digest,
    ):
        return "SCOPE_MISMATCH"
    if receipt.dataset_versions != tuple(
        p.dataset_version for p in candidate.datasets
    ) or receipt.manifest_digests != tuple(p.manifest_digest for p in candidate.datasets):
        return "DATASET_MISMATCH"
    if (
        receipt.expected_row_counts != receipt.actual_row_counts
        or len(receipt.actual_row_counts) != len(candidate.datasets)
        or any(type(v) is not int or v <= 0 for v in receipt.actual_row_counts)
    ):
        return "INCOMPLETE_SYNCHRONIZATION"
    if freshness(receipt.synchronization_time, evaluation, 604800) != "PASS":
        return "BLOCKED_EXTERNAL"
    return (
        "COMPLETED_UNVERIFIED"
        if receipt.synchronization_status in {"VERIFIED", "COMPLETED_UNVERIFIED"}
        else receipt.synchronization_status
    )
