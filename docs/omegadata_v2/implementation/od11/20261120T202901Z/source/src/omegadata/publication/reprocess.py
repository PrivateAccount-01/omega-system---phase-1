"""OD09 reprocess integration: supplied output accounting is not impact coverage."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from omegadata.publication import contracts as c
from omegadata.reconciliation.dependencies import UpstreamProof, verify_upstream
from omegadata.reconciliation.reviews import (
    CorrectionRevision,
    ReprocessCompletion,
    ReprocessRequest,
    ReviewRevision,
    verify_completion,
)


@dataclass(frozen=True)
class ImpactScope:
    scope_id: str
    known_from: datetime
    required_outputs: tuple[tuple[str, str], ...]
    required_dataset_versions: tuple[str, ...]
    coverage_state: str = "UNKNOWN"
    authority_reference: str | None = None
    review: ReviewRevision | None = None
    correction: CorrectionRevision | None = None
    proofs: tuple[UpstreamProof, ...] = ()


@dataclass(frozen=True)
class ReprocessDecision:
    structural_allowed: bool
    financial_allowed: bool = False
    reasons: tuple[str, ...] = ()


def reprocess_allowed(
    request: ReprocessRequest | None,
    completion: ReprocessCompletion | None,
    scope: ImpactScope | None,
    attestation: Any,
    at: datetime,
    *,
    authority: Any = None,
    namespace: str = "PRODUCTION",
    candidate_versions: tuple[str, ...] = (),
) -> ReprocessDecision:
    c.at(at)
    if request is None or completion is None or scope is None:
        return ReprocessDecision(False, reasons=("IMPACT_COMPLETENESS_UNKNOWN",))
    if scope.known_from > at or scope.coverage_state not in {
        "COMPLETE_FOR_DECLARED_NON_MARKET_SCOPE",
        "AUTHENTIC_COMPLETE",
    }:
        return ReprocessDecision(False, reasons=("IMPACT_COMPLETENESS_UNKNOWN",))
    if (
        request.expected_output_identities != scope.required_outputs
        or len(set(scope.required_outputs)) != len(scope.required_outputs)
        or not scope.required_outputs
    ):
        return ReprocessDecision(False, reasons=("INCOMPLETE_REQUIRED_OUTPUTS",))
    if set(scope.required_dataset_versions) - set(candidate_versions):
        return ReprocessDecision(False, reasons=("CORRECTED_DATASET_NOT_ADOPTED",))
    if (
        scope.review is None
        or scope.correction is None
        or scope.review.state
        not in {
            "APPROVED",
            "REPROCESS_REQUIRED",
            "REPROCESS_PENDING",
            "REPROCESS_VERIFIED",
            "CLOSED",
        }
    ):
        return ReprocessDecision(False, reasons=("CORRECTION_REVIEW_REQUIRED",))
    if (
        scope.correction.correction_id != request.approved_correction_id
        or scope.correction.proposed_revision_digest != scope.review.proposed_revision_digest
        or not scope.correction.evidence_references
    ):
        return ReprocessDecision(False, reasons=("CORRECTION_SCOPE_MISMATCH",))
    if any(not verify_upstream(p, at) for p in scope.proofs):
        return ReprocessDecision(False, reasons=("UPSTREAM_REPLAY_FAILED",))
    if {p.output_identity for p in scope.proofs} != {
        v for kind, v in scope.required_outputs if kind in {"ADJUSTMENT", "UNIVERSE"}
    }:
        return ReprocessDecision(False, reasons=("REQUIRED_PROOF_MISSING",))
    structural = (
        verify_completion(request, completion, mode="CANARY_ONLY", at=at) == "COMPLETED_UNVERIFIED"
    )
    if (
        namespace == "NON_MARKET_TEST"
        and scope.coverage_state == "COMPLETE_FOR_DECLARED_NON_MARKET_SCOPE"
    ):
        return ReprocessDecision(structural, reasons=("NON_MARKET_SCOPE_ONLY",))
    verify_completion(
        request, completion, mode="STRICT", authority=authority, attestation=attestation, at=at
    )
    return ReprocessDecision(False, reasons=("INDEPENDENT_PUBLICATION_AUTHORITY_REQUIRED",))
