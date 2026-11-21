"""Anonymous storage/release controls only; no authentic financial observations."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

K = datetime(2020, 1, 3, tzinfo=UTC)
D = date(2020, 1, 2)
GROUPS = [
    "P01",
    "P02",
    "P03",
    "P04",
    "C01",
    "C02",
    "C03",
    "C04",
    "E01",
    "E02",
    "E03",
    "E04",
    "F01",
    "F02",
    "F03",
    "F04",
    "G01",
    "G02",
    "G03",
    "G04",
    "G05",
    "R01",
    "R02",
    "R03",
    "R04",
    "R05",
    "A01",
    "A02",
    "A03",
    "A04",
    "S01",
    "S02",
    "S03",
    "W01",
    "W02",
    "W03",
    "T01",
    "T02",
    "T03",
    "T04",
    "T05",
    "T06",
    "B01",
    "B02",
    "B03",
    "B04",
    "B05",
    "I01",
    "I02",
    "I03",
    "I04",
]


def setup_control(root):
    from test_od10_canonical_storage import commit, database

    from omegadata.publication import contracts as c
    from omegadata.publication.repository import PublicationRepository

    storage = database(root)
    v = commit(storage)
    repo = PublicationRepository(root / "publication", storage=storage, disposable_root=root)
    policy = c.control_profile(K)
    repo.register_profile(policy)
    scope = repo.capture_scope("control-scope", v, D, D + timedelta(days=1), K)
    pin = repo.dataset_pin(v, scope.scope_id)
    candidate = c.ReleaseCandidate(
        policy.profile_id,
        policy.profile_version,
        policy.digest,
        D,
        K,
        K,
        (pin,),
        namespace="NON_MARKET_TEST",
    )
    repo.create_candidate(candidate)
    report = c.control_evidence(candidate, policy, K)
    repo.add_evidence(report)
    return repo, storage, policy, candidate, report


def evaluated(repo, candidate, policy, at=K, evidence=None):
    ids = (evidence.evidence_id,) if evidence is not None else None
    return repo.evaluate(candidate.candidate_id, at, evidence_ids=ids)


def authorized(repo, candidate, policy, at=K, purpose="PROMOTE", release=None):
    ev = evaluated(repo, candidate, policy, at)
    manifest = repo.build_manifest(candidate.candidate_id, ev.digest, at)
    grant = repo.authorize_control(
        candidate.candidate_id,
        ev.digest,
        manifest.digest,
        at,
        purpose=purpose,
        target_release=release,
    )
    return ev, manifest, grant


def promote(repo, candidate, policy, operation="promote", previous=None, at=K):
    ev, m, g = authorized(repo, candidate, policy, at)
    return repo.promote_release(
        candidate.candidate_id,
        candidate.digest,
        ev.digest,
        g.approval_id,
        policy.profile_version,
        previous,
        operation,
        at,
    )


@pytest.mark.parametrize("group", GROUPS)
def test_publication_contract(group, tmp_path):
    from omegadata.publication import contracts as c
    from omegadata.publication.authority import approval_allowed
    from omegadata.publication.gates import freshness, verify_signature, verify_warehouse
    from omegadata.publication.repository import PublicationRepository

    repo, storage, policy, candidate, evidence = setup_control(tmp_path)
    if group == "P01":
        bad = replace(candidate, datasets=())
        repo.create_candidate(bad)
        assert not repo.evaluate(bad.candidate_id, K).eligible
    elif group == "P02":
        with pytest.raises(c.PublicationError):
            repo.create_candidate(replace(candidate, profile_digest="a" * 64))
    elif group == "P03":
        ev = evaluated(repo, candidate, policy)
        assert ev.accounting.optional_missing == ("optional-control",) and ev.eligible
    elif group == "P04":
        bad = replace(
            candidate, datasets=(replace(candidate.datasets[0], schema_fingerprint="f" * 64),)
        )
        repo.create_candidate(bad)
        assert not repo.evaluate(bad.candidate_id, K).eligible
    elif group == "C01":
        assert (
            candidate.candidate_id
            != replace(candidate, created_at=K + timedelta(seconds=1)).candidate_id
        )
    elif group == "C02":
        first = promote(repo, candidate, policy)
        other = replace(candidate, created_at=K + timedelta(seconds=1))
        repo.create_candidate(other)
        repo.add_evidence(c.control_evidence(other, policy, K + timedelta(seconds=1)))
        second = promote(repo, other, policy, "second", first, at=K + timedelta(seconds=1))
        assert first != second and repo.read_manifest(first).candidate_id == candidate.candidate_id
    elif group == "C03":
        ev, m, g = authorized(repo, candidate, policy)
        with pytest.raises(c.PublicationError):
            repo.admit_manifest(replace(m, candidate_digest="a" * 64))
    elif group == "C04":
        from test_od10_canonical_storage import commit, record

        competing = replace(record(), observation_revision_id="competing")
        v = commit(
            storage, (record(), competing), "competing", candidate.datasets[0].dataset_version
        )
        scope = repo.capture_scope("competing-scope", v, D, D + timedelta(days=1), K)
        bad = replace(candidate, datasets=(repo.dataset_pin(v, scope.scope_id),))
        repo.create_candidate(bad)
        repo.add_evidence(c.control_evidence(bad, policy, K))
        assert not repo.evaluate(bad.candidate_id, K).eligible
    elif group == "E01":
        assert not repo.evaluate(candidate.candidate_id, K, evidence_ids=()).eligible
    elif group == "E02":
        with pytest.raises(c.PublicationError):
            repo.add_evidence(replace(evidence, candidate_digest="a" * 64, evidence_id="wrong"))
    elif group == "E03":
        changed = replace(
            evidence, evidence_id="asserted-authentic", category="AUTHENTIC_FINANCIAL_REFERENCE"
        )
        repo.add_evidence(changed)
        assert not repo.evaluate(
            candidate.candidate_id, K, evidence_ids=(changed.evidence_id,)
        ).eligible
    elif group == "E04":
        changed = replace(evidence, evidence_id="replay", category="HISTORICAL_REPLAY_EVIDENCE")
        repo.add_evidence(changed)
        assert not repo.evaluate(
            candidate.candidate_id, K, evidence_ids=(changed.evidence_id,)
        ).eligible
    elif group == "F01":
        assert freshness(K, K, 3600) == "PASS"
    elif group == "F02":
        assert freshness(K - timedelta(seconds=3601), K, 3600) == "BLOCKED"
    elif group == "F03":
        assert freshness(K + timedelta(microseconds=1), K, 3600) == "BLOCKED"
    elif group == "F04":
        assert (
            freshness("bad", K, 3600) == "BLOCKED"
            and freshness(K.replace(tzinfo=None), K, 3600) == "BLOCKED"
        )
        assert freshness(K - timedelta(seconds=3600), K, 3600) == "PASS"
    elif group in {"G01", "G02", "G04"}:
        scope = c.BlockScope(
            "RELEASE" if group == "G01" else "FORWARD_SERIES",
            ("anonymous-record",),
            D,
            D + timedelta(days=1),
        )
        blocked = c.control_evidence(
            candidate,
            policy,
            K,
            claims=(c.CheckClaim("anomaly_status", "FAIL", scope, "P0"),),
            suffix=group,
        )
        repo.add_evidence(blocked)
        ev = repo.evaluate(candidate.candidate_id, K, evidence_ids=(blocked.evidence_id,))
        assert not ev.eligible and any(check.affected_scope == scope for check in ev.checks)
    elif group == "G03":
        missing = c.control_evidence(
            candidate, policy, K, omit=("review_status",), suffix="missing-check"
        )
        repo.add_evidence(missing)
        assert not repo.evaluate(
            candidate.candidate_id, K, evidence_ids=(missing.evidence_id,)
        ).eligible
    elif group == "G05":
        with pytest.raises(c.PublicationError):
            repo.create_candidate(
                replace(
                    candidate,
                    exclusions=(
                        c.Exclusion("missing", "RELEASE", "not-authorized", "fake-version"),
                    ),
                )
            )
    elif group.startswith("R"):
        from omegadata.publication.reprocess import reprocess_allowed

        request, completion, scope = reprocess_controls(candidate.datasets[0].dataset_version)
        if group == "R01":
            scope = replace(scope, review=replace(scope.review, state="OPEN"))
        elif group == "R02":
            scope = replace(
                scope, correction=replace(scope.correction, proposed_revision_digest="c" * 64)
            )
        elif group == "R03":
            scope = replace(scope, coverage_state="UNKNOWN")
        elif group == "R04":
            completion = replace(completion, output_identities=())
        elif group == "R05":
            scope = replace(scope, required_dataset_versions=("old-output",))
        result = reprocess_allowed(
            request,
            completion,
            scope,
            None,
            K,
            namespace="NON_MARKET_TEST",
            candidate_versions=(candidate.datasets[0].dataset_version,),
        )
        assert not result.financial_allowed and not result.structural_allowed
    elif group == "A01":
        assert not approval_allowed(None, candidate, "x" * 64, "y" * 64, policy, K, "PROMOTE")
    elif group in {"A02", "A03"}:
        ev, m, g = authorized(repo, candidate, policy)
        bad = (
            replace(g, candidate_digest="a" * 64)
            if group == "A02"
            else replace(g, expires_at=K - timedelta(seconds=1))
        )
        assert not approval_allowed(bad, candidate, ev.digest, m.digest, policy, K, "PROMOTE")
    elif group == "A04":
        with pytest.raises(TypeError):
            repo.authorize_control(candidate.candidate_id, "a" * 64, "b" * 64, K, is_admin=True)
    elif group == "S01":
        assert (
            verify_signature(None, b"manifest", "REQUIRED", K) == "SIGNATURE_VERIFICATION_BLOCKED"
        )
    elif group == "S02":
        assert (
            verify_signature(
                c.SignatureReceipt("a" * 64, "INVALID", "control", K), b"manifest", "REQUIRED", K
            )
            == "SIGNATURE_INVALID"
        )
    elif group == "S03":
        assert (
            verify_signature(
                c.SignatureReceipt("a" * 64, "VALID", "control", K), b"manifest", "REQUIRED", K
            )
            == "SIGNATURE_SCOPE_MISMATCH"
        )
    elif group == "W01":
        assert verify_warehouse(None, candidate, "REQUIRED", K) == "BLOCKED_EXTERNAL"
    elif group in {"W02", "W03"}:
        receipt = c.WarehouseReceipt(
            "wrong" if group == "W02" else candidate.candidate_id,
            candidate.digest,
            (),
            (),
            (),
            (),
            K,
            "COMPLETED_UNVERIFIED",
        )
        assert verify_warehouse(receipt, candidate, "REQUIRED", K) != "VERIFIED"
    elif group == "T01":
        release = promote(repo, candidate, policy)
        resolved = repo.resolve(policy.profile_id, "NON_MARKET_TEST", K, purpose="CONTROL")
        assert resolved.release_id == release and not resolved.financial_eligible
    elif group in {"T02", "I02"}:
        promote(repo, candidate, policy)
        with pytest.raises(c.PublicationError):
            repo.resolve(policy.profile_id, "PRODUCTION", K, purpose="RESEARCH")
    elif group == "T03":
        ev, m, g = authorized(repo, candidate, policy)
        args = (
            candidate.candidate_id,
            candidate.digest,
            ev.digest,
            g.approval_id,
            policy.profile_version,
            None,
            "op",
            K,
        )
        first = repo.promote_release(*args)
        assert repo.promote_release(*args) == first
        with pytest.raises(c.PublicationError):
            repo.promote_release(*args[:-1], K + timedelta(seconds=1))
    elif group == "T04":
        first = promote(repo, candidate, policy)
        with pytest.raises(c.PublicationError):
            promote(repo, candidate, policy, "competing", None)
        assert (
            repo.resolve(policy.profile_id, "NON_MARKET_TEST", K, purpose="CONTROL").release_id
            == first
        )
    elif group == "T05":
        ev, m, g = authorized(repo, candidate, policy)

        def fail(phase):
            if phase == "during_catalog_transaction":
                raise RuntimeError("INJECTED_NON_MARKET_FAILURE")

        with pytest.raises(RuntimeError):
            repo.promote_release(
                candidate.candidate_id,
                candidate.digest,
                ev.digest,
                g.approval_id,
                policy.profile_version,
                None,
                "fault",
                K,
                hook=fail,
            )
        with pytest.raises(c.PublicationError):
            repo.resolve(policy.profile_id, "NON_MARKET_TEST", K, purpose="CONTROL")
        repo.close()
        repo = PublicationRepository(
            tmp_path / "publication", storage=storage, disposable_root=tmp_path
        )
        assert repo.promote_release(
            candidate.candidate_id,
            candidate.digest,
            ev.digest,
            g.approval_id,
            policy.profile_version,
            None,
            "fault",
            K,
        )
    elif group == "T06":
        with pytest.raises(c.PublicationError):
            repo.resolve(policy.profile_id, "NON_MARKET_TEST", K, purpose="CONTROL")
    elif group in {"B01", "B02", "B05"}:
        release = promote(repo, candidate, policy)
        old = repo.read_manifest(release)
        permit = repo.control_action_authority(release, "REVOKE", K)
        repo.revoke(release, "source-rights-denied", "control-evidence", permit.approval_id, K)
        assert repo.read_manifest(release) == old
        with pytest.raises(c.PublicationError):
            repo.resolve(policy.profile_id, "NON_MARKET_TEST", K, purpose="CONTROL")
    elif group in {"B03", "B04"}:
        first = promote(repo, candidate, policy)
        other = replace(candidate, created_at=K + timedelta(seconds=1))
        repo.create_candidate(other)
        repo.add_evidence(c.control_evidence(other, policy, K + timedelta(seconds=1)))
        second = promote(repo, other, policy, "second", first, at=K + timedelta(seconds=1))
        permit = repo.control_action_authority(first, "ROLLBACK", K + timedelta(seconds=2))
        if group == "B04":
            repo.revoke(
                first,
                "revoked",
                "control-evidence",
                repo.control_action_authority(first, "REVOKE", K).approval_id,
                K,
            )
            with pytest.raises(c.PublicationError):
                repo.rollback(
                    first, second, permit.approval_id, "rollback", K + timedelta(seconds=2)
                )
        else:
            assert (
                repo.rollback(
                    first, second, permit.approval_id, "rollback", K + timedelta(seconds=2)
                )
                == first
            )
            assert (
                repo.resolve(
                    policy.profile_id,
                    "NON_MARKET_TEST",
                    K + timedelta(seconds=2),
                    purpose="CONTROL",
                ).release_id
                == first
            )
    elif group == "I01":
        ev = evaluated(repo, candidate, policy)
        altered = replace(ev, checks=())
        with pytest.raises(c.PublicationError):
            repo.admit_evaluation(altered)
    elif group == "I03":
        import od05x_isolated_runner as boundary

        assert boundary.assert_boundary()["verified"]
        with pytest.raises(OSError), open("/mnt/e/omega system - phase 1/NON_MARKET_CANARY", "rb"):
            pass
    elif group == "I04":
        assert storage.verify(candidate.datasets[0].dataset_version)["rows"] == 1
    repo.close()
    storage.close()


def test_legacy_release_id_collision_is_retained_not_promoted():
    from omegadata.domain import ReleaseProfile
    from omegadata.track_b.release_manager import ReleaseManager

    assert ReleaseManager._build_release_id(
        None, ReleaseProfile.EQUITY_CORE, D
    ) == ReleaseManager._build_release_id(None, ReleaseProfile.EQUITY_CORE, D)


def test_legacy_future_artifact_acceptance_reproduced():
    from omegadata.track_b.release_readiness import ReleaseReadinessService

    future = datetime.now(UTC) + timedelta(days=2)
    assert ReleaseReadinessService._artifact_check(
        name="non-market-timestamp", artifact={"generated_at": future.isoformat()}, max_age_hours=1
    ).passed


@pytest.mark.parametrize(
    "case",
    ["profile-version", "cancelled", "publication-time", "selector-history", "metadata-domain"],
)
def test_exact_publication_dependencies(case, tmp_path):
    from omegadata.publication import contracts as c

    repo, storage, p, candidate, e = setup_control(tmp_path)
    if case == "profile-version":
        with pytest.raises(c.PublicationError):
            repo.register_profile(replace(p, maximum_evidence_age_seconds=30))
    elif case == "cancelled":
        ev, m, g = authorized(repo, candidate, p)
        repo.transition(candidate.candidate_id, "CANCELLED", K)
        with pytest.raises(c.PublicationError):
            repo.promote_release(
                candidate.candidate_id,
                candidate.digest,
                ev.digest,
                g.approval_id,
                p.profile_version,
                None,
                "cancelled",
                K,
            )
    elif case == "publication-time":
        rid = promote(repo, candidate, p, at=K + timedelta(seconds=1))
        with pytest.raises(c.PublicationError):
            repo.resolve(p.profile_id, "NON_MARKET_TEST", K, purpose="CONTROL", release_id=rid)
    elif case == "selector-history":
        first = promote(repo, candidate, p)
        other = replace(candidate, created_at=K + timedelta(seconds=1))
        repo.create_candidate(other)
        repo.add_evidence(c.control_evidence(other, p, K + timedelta(seconds=1)))
        second = promote(repo, other, p, "second", first, at=K + timedelta(seconds=1))
        assert (
            repo.resolve(p.profile_id, "NON_MARKET_TEST", K, purpose="CONTROL").release_id == first
        )
        assert (
            repo.resolve(
                p.profile_id, "NON_MARKET_TEST", K + timedelta(seconds=1), purpose="CONTROL"
            ).release_id
            == second
        )
    else:
        from omegadata.identity import Issuer

        payload = Issuer("anonymous-issuer")
        ref = storage.pin_domain("instrument_identity_revisions", "anonymous-issuer", payload, K)
        pin = repo.metadata_pin(ref, "metadata-scope", K)
        rule = c.DomainRule(
            "instrument_identity_revisions", ("logical:Issuer/v1",), price_basis="NOT_APPLICABLE"
        )
        new = replace(
            p,
            profile_version="control-metadata-v1",
            required_datasets=p.required_datasets + (rule,),
        )
        repo.register_profile(new)
        other = replace(
            candidate,
            profile_version=new.profile_version,
            profile_digest=new.digest,
            datasets=candidate.datasets + (pin,),
        )
        repo.create_candidate(other)
        repo.add_evidence(c.control_evidence(other, new, K))
        assert repo.evaluate(other.candidate_id, K).eligible


def reprocess_controls(version="control-dataset-version"):
    from omegadata.publication.reprocess import ImpactScope
    from omegadata.reconciliation.reviews import (
        CorrectionRevision,
        ReprocessCompletion,
        ReprocessRequest,
        ReviewRevision,
    )

    review = ReviewRevision(
        "control-review-v1",
        "control-review",
        "control-discrepancy",
        "APPROVED",
        K,
        "control-role",
        ("control-new-evidence",),
        "control-review-policy",
        None,
        ("control-record",),
        "P1",
        proposed_revision_digest="b" * 64,
    )
    correction = CorrectionRevision(
        "control-correction",
        review.revision_id,
        "a" * 64,
        "b" * 64,
        review.affected_scope,
        review.evidence_references,
        K,
    )
    outputs = (("CANONICAL_DATASET", version),)
    request = ReprocessRequest(
        "control-request",
        correction.correction_id,
        ("anonymous-listing",),
        (D,),
        ("control-source-revision",),
        (),
        (),
        (),
        (("control-dependency", "v1"),),
        outputs,
    )
    completion = ReprocessCompletion(
        "control-completion",
        request.request_id,
        request.request_digest,
        correction.correction_id,
        request.source_record_revisions,
        (),
        (),
        (),
        request.required_dependency_versions,
        "COMPLETED_UNVERIFIED",
        ("control-replay",),
        outputs,
    )
    scope = ImpactScope(
        "control-impact",
        K,
        outputs,
        (version,),
        "COMPLETE_FOR_DECLARED_NON_MARKET_SCOPE",
        review=review,
        correction=correction,
    )
    return request, completion, scope


def test_reprocess_complete_control_remains_nonfinancial():
    from omegadata.publication.reprocess import reprocess_allowed

    r, x, s = reprocess_controls()
    result = reprocess_allowed(
        r,
        x,
        s,
        None,
        K,
        namespace="NON_MARKET_TEST",
        candidate_versions=("control-dataset-version",),
    )
    assert result.structural_allowed and not result.financial_allowed


def test_critical_persisted_review_cannot_hide_behind_green_report(tmp_path):
    from omegadata.publication import contracts as c

    repo, storage, p, candidate, e = setup_control(tmp_path)
    r, x, s = reprocess_controls(candidate.datasets[0].dataset_version)
    pending = replace(s.review, state="OPEN")
    ref = storage.pin_domain("review_revisions", pending.revision_id, pending, K)
    bad = replace(candidate, upstream_references=(ref,))
    repo.create_candidate(bad)
    repo.add_evidence(c.control_evidence(bad, p, K))
    assert not repo.evaluate(bad.candidate_id, K).eligible


def test_backdated_promotion_cannot_rewrite_selector_history(tmp_path):
    from omegadata.publication import contracts as c

    repo, store, p, candidate, e = setup_control(tmp_path)
    first = promote(repo, candidate, p, at=K + timedelta(seconds=2))
    other = replace(candidate, created_at=K + timedelta(seconds=1))
    repo.create_candidate(other)
    repo.add_evidence(c.control_evidence(other, p, K + timedelta(seconds=1)))
    with pytest.raises(c.PublicationError):
        promote(repo, other, p, "backdated", first, K + timedelta(seconds=1))


def test_disposable_catalog_integrity_and_rollback(tmp_path):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    from omegadata.publication import contracts as c
    from omegadata.publication.repository import PublicationRepository

    repo, store, p, candidate, e = setup_control(tmp_path)
    with pytest.raises(IntegrityError), repo.transaction() as con:
        con.execute(text("INSERT INTO promotion_operation VALUES ('bad','bad','missing-release')"))
    with pytest.raises(IntegrityError), repo.transaction() as con:
        con.execute(text("UPDATE release_candidate SET digest='tampered'"))
    assert repo._get("release_candidate", candidate.candidate_id) == candidate
    with pytest.raises(c.PublicationError):
        repo.rollback_empty()
    empty = PublicationRepository(tmp_path / "empty", storage=store, disposable_root=tmp_path)
    empty.rollback_empty()
    empty.close()
    rebuilt = PublicationRepository(tmp_path / "empty", storage=store, disposable_root=tmp_path)
    rebuilt.close()
