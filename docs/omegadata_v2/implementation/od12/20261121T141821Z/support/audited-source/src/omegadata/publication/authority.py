"""Reuse OD06/OD09 authority; test permits are never human approvals."""

from __future__ import annotations

from datetime import datetime

from omegadata.identity_authority import EvidenceAuthority
from omegadata.publication import contracts as c
from omegadata.reconciliation.reviews import reviewer_authorized


def approval_allowed(
    a: c.ReleaseApproval | None,
    candidate: c.ReleaseCandidate,
    evaluation_digest: str,
    manifest_digest: str,
    profile: c.ReleaseProfilePolicy,
    at: datetime,
    purpose: str,
    authority: EvidenceAuthority | None = None,
) -> bool:
    try:
        c.at(at)
        if a is None:
            return False
        c.at(a.approval_at)
        if a.expires_at is not None:
            c.at(a.expires_at)
        if a.revoked or a.approval_at > at or a.expires_at is not None and at >= a.expires_at:
            return False
        if (
            a.candidate_id,
            a.candidate_digest,
            a.evaluation_digest,
            a.manifest_digest,
            a.profile_digest,
            a.source_rights_digest,
            a.source_authority_digest,
            a.approved_purpose,
        ) != (
            candidate.candidate_id,
            candidate.digest,
            evaluation_digest,
            manifest_digest,
            profile.digest,
            candidate.source_rights_policy_digest,
            candidate.source_authority_digest,
            purpose,
        ):
            return False
        if candidate.namespace == "NON_MARKET_TEST" and profile.namespace == "NON_MARKET_TEST":
            return (
                a.kind == "NON_MARKET_CONTROL"
                and a.authority_reference == "CONTROL_NOT_HUMAN"
                and a.reviewer_identity is None
            )
        if (
            a.kind != "EXTERNAL_AUTHORITY"
            or a.reviewer_identity is None
            or a.reviewer_attestation is None
        ):
            return False
        # No production release capability is configured. Even a valid upstream
        # research attestation cannot authorize publication under another purpose.
        reviewer_authorized(
            a.reviewer_attestation,
            authority,
            a.reviewer_identity,
            "publication-reviewer",
            at,
            c.digest(a),
        )
        return False
    except (ValueError, TypeError, AttributeError):
        return False
