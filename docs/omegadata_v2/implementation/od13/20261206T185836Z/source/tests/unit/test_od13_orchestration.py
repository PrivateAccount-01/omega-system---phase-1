"""Anonymous structural controls, literal state/digest oracles; no financial sessions."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from omegadata.identity import Evidence
from omegadata.orchestration.contracts import (
    Effect,
    JobDefinition,
    OrchestrationError,
    ResourcePolicy,
    RetryPolicy,
    UpstreamReference,
    canonical,
    digest,
)
from omegadata.orchestration.executor import (
    Runner,
    StageExecutor,
    structural_verifier,
    validate_graph,
)
from omegadata.orchestration.monitoring import (
    Metrics,
    PublicationExpectation,
    assurance,
    freshness,
    quantile,
    zero_error_upper_bound,
)
from omegadata.orchestration.planning import Planner
from omegadata.orchestration.repository import Ledger
from omegadata.session_calendar import SessionClaim, VerifiedCalendar
from omegadata.track_a.source_rights import load_policy_register

D = date(2001, 1, 1)
K = datetime(2001, 1, 1, tzinfo=UTC)


class Clock:
    def __init__(self, at=K):
        self.at = at

    def __call__(self):
        return self.at

    def advance(self, seconds):
        self.at += timedelta(seconds=seconds)


def control_calendar(kind="REGULAR"):
    evidence = Evidence(
        "control-calendar", "NON_MARKET_CANARY", "UNVERIFIED", "PERMITTED", "NON_MARKET_ONLY"
    )
    opening = (
        datetime(2001, 1, 1, 0, 15, tzinfo=timezone(timedelta(hours=5, minutes=30)))
        if kind != "CLOSED"
        else None
    )
    claim = SessionClaim(
        "control-session",
        "CONTROL-X",
        D,
        kind,
        "Asia/Kolkata",
        "calendar/v1",
        evidence,
        K,
        None,
        opening,
    )
    return VerifiedCalendar((claim,))


def job(**changes):
    cal = control_calendar()
    return replace(
        JobDefinition(
            "control-job",
            "job/v1",
            "CONTROL",
            "CONTROL",
            "ANONYMOUS_CONTROL",
            "NON_MARKET_CONTROL",
            "0" * 64,
            "CONTROL-X",
            (D, D + timedelta(days=1)),
            "calendar/v1",
            digest(cal.claims),
            D,
            D + timedelta(days=1),
            K,
            (),
            "NON_MARKET_CONTROL",
            "control",
            "executor/v1",
            "retry/v1",
            "resource/v1",
        ),
        **changes,
    )


def effect():
    return Effect("NON_MARKET_CONTROL", "control/v1", '{"count":1,"kind":"ANONYMOUS_SCALAR"}')


def setup(root, **kw):
    clock = Clock()
    ledger = Ledger(root / "ledger.sqlite", disposable_root=root, **kw)
    planner = Planner(control_calendar(), load_policy_register(), control_calendar=True)
    executor = StageExecutor("control", "executor/v1", lambda j, lease: effect())
    return ledger, clock, Runner(ledger, planner, {"control": executor}, clock)


@pytest.mark.parametrize(
    "field,value",
    [
        ("source_policy_revision", "1" * 64),
        ("calendar_snapshot_digest", "2" * 64),
        ("knowledge_cutoff", K + timedelta(seconds=1)),
        ("executor_version", "executor/v2"),
        ("instrument_partition", "partition-2"),
        ("calendar_version", "calendar/v2"),
    ],
)
def test_semantic_revisions_change_identity(field, value):
    assert replace(job(), **{field: value}).task_id != job().task_id


def test_task_digest_independent_literal_serialization():
    j = job(calendar_snapshot_digest="a" * 64)
    # Independent wire-contract literal: production serialization cannot supply its oracle.
    wire = {
        "job_definition_id": "control-job",
        "job_definition_version": "job/v1",
        "job_type": "CONTROL",
        "pipeline_stage": "CONTROL",
        "source_id": "ANONYMOUS_CONTROL",
        "source_operation": "NON_MARKET_CONTROL",
        "source_policy_revision": "0" * 64,
        "exchange": "CONTROL-X",
        "session_date_or_window": ["2001-01-01", "2001-01-02"],
        "calendar_version": "calendar/v1",
        "calendar_snapshot_digest": "a" * 64,
        "valid_from": "2001-01-01",
        "valid_to": "2001-01-02",
        "knowledge_cutoff": "2001-01-01T00:00:00+00:00",
        "upstream_output_references": [],
        "expected_output_domain": "NON_MARKET_CONTROL",
        "executor_identity": "control",
        "executor_version": "executor/v1",
        "retry_policy_version": "retry/v1",
        "resource_policy_version": "resource/v1",
        "execution_namespace": "OD13_NON_MARKET",
        "instrument_partition": "CONTROL",
    }
    serialized = json.dumps(wire, sort_keys=True, separators=(",", ":"))
    assert j.task_id == hashlib.sha256(serialized.encode()).hexdigest()
    assert JobDefinition.from_json(canonical(j)) == j
    assert (
        replace(j, knowledge_cutoff=K.astimezone(timezone(timedelta(hours=5, minutes=30)))).task_id
        == j.task_id
    )
    with pytest.raises(FrozenInstanceError):
        j.source_id = "changed"
    with pytest.raises(OrchestrationError):
        canonical(1.25)


def test_schedule_idempotent_restart_and_operation_conflict(tmp_path):
    db, clock, runner = setup(tmp_path)
    task = runner.schedule(job(), "operation-1")
    assert runner.schedule(job(), "operation-1") == task
    again = Ledger(tmp_path / "ledger.sqlite", disposable_root=tmp_path)
    assert again.schedule(job(), "ELIGIBLE", clock(), operation_id="operation-1") == task
    assert db.counts() == {"ELIGIBLE": 1}
    with pytest.raises(OrchestrationError, match="OPERATION_ID_REUSE"):
        runner.schedule(job(source_policy_revision="1" * 64), "operation-1")


@pytest.mark.parametrize(
    "kind,status,state",
    [
        ("REGULAR", "VERIFIED_SESSION", "ELIGIBLE"),
        ("SPECIAL", "VERIFIED_SPECIAL_SESSION", "ELIGIBLE"),
        ("CLOSED", "VERIFIED_CLOSED_SESSION", "WAITING_FOR_REVIEW"),
    ],
)
def test_explicit_calendar_holiday_special_timezone(kind, status, state):
    cal = control_calendar(kind)
    planner = Planner(cal, load_policy_register(), control_calendar=True)
    p = planner.plan(job(calendar_snapshot_digest=digest(cal.claims)), K)
    assert (p.calendar_status, p.state) == (status, state)
    if kind != "CLOSED":
        assert p.exchange_local_open.date() == D
        assert p.utc_open.date() == D - timedelta(days=1)
    assert not cal.query("CONTROL-X", D, K, "CANARY_ONLY").financial_eligible


def test_unknown_and_later_calendar_correction(tmp_path):
    db, clock, runner = setup(tmp_path)
    assert runner.schedule(job(calendar_snapshot_digest="f" * 64))
    assert db.counts() == {"BLOCKED_CALENDAR": 1}
    old = control_calendar().claims[0]
    corrected = replace(
        old,
        claim_id="corrected",
        session_type="SPECIAL",
        known_from=K + timedelta(days=1),
        supersedes_claim_id=old.claim_id,
    )
    cal = control_calendar().append_correction(corrected)
    assert cal.query("CONTROL-X", D, K, "CANARY_ONLY").claims == (old,)
    assert cal.query("CONTROL-X", D, K + timedelta(days=1), "CANARY_ONLY").claims == (corrected,)
    assert (
        job().task_id
        != job(
            knowledge_cutoff=K + timedelta(days=1), calendar_snapshot_digest=digest((corrected,))
        ).task_id
    )


def test_all_pending_source_permissions_remain_blocked(tmp_path):
    db, clock, runner = setup(tmp_path)
    policies = load_policy_register().policies
    assert len(policies) == 13
    for p in policies:
        task = runner.schedule(
            job(
                source_id=p.source_key,
                source_operation="READ_CACHED",
                source_policy_revision=p.revision_hash,
            )
        )
        assert db.task(task)["state"] == "BLOCKED_SOURCE_RIGHTS"
        assert runner.run_one("control-worker", task_id=task) is None
        assert db.task(task)["attempts"] == 0


@pytest.mark.parametrize(
    "graph,error",
    [
        ({"a": ("b",), "b": ("a",)}, "DEPENDENCY_CYCLE"),
        ({"a": ("missing",)}, "DEPENDENCY_MISSING"),
        ({"a": ("a",)}, "DEPENDENCY_CYCLE"),
    ],
)
def test_invalid_graph_refused(graph, error):
    with pytest.raises(OrchestrationError, match=error):
        validate_graph(graph)


def test_dependency_output_digest_schema_future_and_status(tmp_path):
    db, clock, runner = setup(tmp_path)
    parent = runner.schedule(job())
    identity = runner.run_one("worker", task_id=parent)
    output = db.output(parent)
    ref = UpstreamReference(parent, identity, output["manifest_digest"], "control/v1", K)
    child = job(job_definition_id="child", upstream_output_references=(ref,))
    assert runner.dependencies(child, K)
    assert not runner.dependencies(
        replace(
            child, upstream_output_references=(replace(ref, upstream_manifest_digest="f" * 64),)
        ),
        K,
    )
    assert not runner.dependencies(
        replace(
            child, upstream_output_references=(replace(ref, upstream_schema_version="wrong/v1"),)
        ),
        K,
    )
    with pytest.raises(OrchestrationError, match="FUTURE_KNOWN_INPUT"):
        job(
            upstream_output_references=(
                replace(ref, upstream_knowledge_cutoff=K + timedelta(seconds=1)),
            )
        )
    with db.transaction() as c:
        c.execute(
            text("UPDATE task SET state='BLOCKED_SOURCE_RIGHTS' WHERE task_id=:t"), {"t": parent}
        )
    assert not runner.dependencies(child, K)
    with pytest.raises(OrchestrationError):
        UpstreamReference(parent, identity, "", "control/v1", K)


def test_missing_dependency_can_be_refreshed_only_after_committed_output(tmp_path):
    db, clock, runner = setup(tmp_path)
    parent = runner.schedule(job())
    expected_effect_digest = digest(effect())
    expected_output = digest((parent, expected_effect_digest))
    child = job(
        job_definition_id="child",
        upstream_output_references=(
            UpstreamReference(parent, expected_output, expected_effect_digest, "control/v1", K),
        ),
    )
    child_id = runner.schedule(child)
    assert db.task(child_id)["state"] == "BLOCKED_DEPENDENCY"
    runner.run_one("worker", task_id=parent)
    runner.refresh(child_id)
    assert runner.run_one("worker", task_id=child_id)
    assert db.task(child_id)["state"] == "COMPLETED"


def test_concurrent_claim_single_winner(tmp_path):
    db, clock, runner = setup(tmp_path)
    task = runner.schedule(job())
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(lambda w: db.claim(w, clock(), task_id=task), ("worker-a", "worker-b"))
        )
    assert sum(r is not None for r in results) == 1
    assert db.task(task)["attempts"] == 1


def test_expired_lease_stale_worker_fenced_at_commit_and_ack(tmp_path):
    db, clock, runner = setup(tmp_path)
    task = runner.schedule(job())
    a = db.claim("a", clock(), task_id=task)
    clock.advance(61)
    b = db.claim("b", clock(), task_id=task)
    assert b.fencing_epoch == a.fencing_epoch + 1 and b.attempt_id != a.attempt_id
    with pytest.raises(OrchestrationError, match="STALE_LEASE"):
        db.commit_effect(a, effect(), clock())
    db.commit_effect(b, effect(), clock())
    with pytest.raises(OrchestrationError, match="STALE_LEASE"):
        db.complete(a, clock(), structural_verifier)
    assert db.complete(b, clock(), structural_verifier) == digest((task, digest(effect())))
    with db.engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM effect")).scalar_one() == 1
        assert c.execute(text("SELECT count(*) FROM attempt")).scalar_one() == 2
        assert (
            c.execute(
                text("SELECT count(*) FROM attempt_event WHERE state='LEASE_EXPIRED'")
            ).scalar_one()
            == 1
        )


def test_completion_requires_verified_durable_effect(tmp_path):
    db, clock, runner = setup(tmp_path)
    task = runner.schedule(job())
    lease = db.claim("worker", clock(), task_id=task)
    with pytest.raises(OrchestrationError, match="INVALID_MANIFEST"):
        db.complete(lease, clock(), structural_verifier)
    db.commit_effect(lease, effect(), clock())
    with pytest.raises(OrchestrationError, match="INVALID_MANIFEST"):
        db.complete(lease, clock(), lambda _: False)
    assert db.task(task)["state"] == "OUTPUT_COMMITTED"


@pytest.mark.parametrize(
    "reason",
    [
        "SOURCE_RIGHTS_DENIED",
        "SOURCE_AUTHORITY_UNKNOWN",
        "INVALID_MANIFEST",
        "FINANCIAL_HARD_BLOCK",
        "PRODUCTION_PUBLICATION_DISABLED",
    ],
)
def test_hard_denial_not_retried(tmp_path, reason):
    db, clock, runner = setup(tmp_path)
    task = runner.schedule(job())
    lease = db.claim("worker", clock(), task_id=task)
    assert db.fail(lease, reason, clock()) in {"FAILED_TERMINAL", "BLOCKED_SOURCE_RIGHTS"}
    clock.advance(10)
    assert db.claim("worker", clock(), task_id=task) is None


def test_bounded_retry_survives_restart_preserves_failed_attempts(tmp_path):
    db, clock, runner = setup(tmp_path)
    task = runner.schedule(job())
    for i in range(3):
        lease = db.claim("worker", clock(), task_id=task)
        assert db.fail(lease, "TRANSIENT_WORKER_FAILURE", clock()) == (
            "DEAD_LETTERED" if i == 2 else "RETRY_SCHEDULED"
        )
        if i < 2:
            assert db.claim("worker", clock(), task_id=task) is None
            clock.advance(2 ** (i + 1))
            db = Ledger(tmp_path / "ledger.sqlite", disposable_root=tmp_path)
    assert db.claim("worker", clock(), task_id=task) is None
    with db.engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM attempt")).scalar_one() == 3
        assert (
            c.execute(text("SELECT count(*) FROM alert WHERE kind='RETRY_EXHAUSTED'")).scalar_one()
            == 1
        )


def test_retry_deadline_and_policy_identity(tmp_path):
    retry = RetryPolicy(total_retry_deadline=2)
    db, clock, runner = setup(tmp_path, retry=retry)
    task = runner.schedule(job())
    lease = db.claim("worker", clock(), task_id=task)
    assert db.fail(lease, "TRANSIENT_LOCK_CONTENTION", clock()) == "DEAD_LETTERED"
    with pytest.raises(OrchestrationError, match="POLICY_VERSION_REUSE"):
        Ledger(tmp_path / "ledger.sqlite", disposable_root=tmp_path, retry=RetryPolicy())


def test_checkpoint_restart_fencing_and_no_regression(tmp_path):
    db, clock, runner = setup(tmp_path)
    task = runner.schedule(job())
    old = db.claim("a", clock(), task_id=task)
    db.save_checkpoint(old, 1000, "a" * 64, clock())
    with pytest.raises(OrchestrationError, match="CHECKPOINT_REGRESSION"):
        db.save_checkpoint(old, 999, "b" * 64, clock())
    again = Ledger(tmp_path / "ledger.sqlite", disposable_root=tmp_path)
    assert again.load_checkpoint(task) == {"cursor": 1000, "content_digest": "a" * 64, "epoch": 1}
    clock.advance(61)
    new = again.claim("b", clock(), task_id=task)
    with pytest.raises(OrchestrationError, match="STALE_LEASE"):
        db.save_checkpoint(old, 2000, "b" * 64, clock())
    again.save_checkpoint(new, 2000, "b" * 64, clock())
    assert again.load_checkpoint(task)["epoch"] == 2
    assert again.load_checkpoint(job(source_policy_revision="f" * 64).task_id) is None


def test_unverified_window_tail_is_blocked(tmp_path):
    db, clock, runner = setup(tmp_path)
    task = runner.schedule(job(session_date_or_window=(D, D + timedelta(days=2))))
    assert db.task(task)["state"] == "BLOCKED_CALENDAR"


def test_batch_budget_refuses_before_any_schedule(tmp_path):
    db, clock, runner = setup(tmp_path, resources=ResourcePolicy(maximum_batch=1))
    with pytest.raises(OrchestrationError, match="BATCH_RESOURCE_LIMIT"):
        runner.schedule_batch(job(job_definition_id=str(i)) for i in range(1000000))
    assert db.counts() == {}


def test_runner_emits_only_bounded_stage_metrics(tmp_path):
    db, clock, runner = setup(tmp_path)
    task = runner.schedule(job())
    runner.run_one("worker", task_id=task)
    assert {k[0] for k in runner.metrics.snapshot()} == {
        "PLAN",
        "CLAIM",
        "EXECUTE",
        "COMMIT",
        "VERIFY",
    }
    identity = db.persist_metrics(runner.metrics.snapshot(), clock())
    assert identity == db.persist_metrics(runner.metrics.snapshot(), clock())
    with db.engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM metric_snapshot")).scalar_one() == 1


def test_missing_parent_never_invokes_executor(tmp_path):
    db, clock, runner = setup(tmp_path)
    ref = UpstreamReference("a" * 64, "b" * 64, "c" * 64, "control/v1", K)
    task = runner.schedule(job(upstream_output_references=(ref,)))
    assert db.task(task)["state"] == "BLOCKED_DEPENDENCY"
    assert runner.run_one("worker", task_id=task) is None


def test_postcommit_recovery_never_reinvokes_executor(tmp_path):
    db, clock, runner = setup(tmp_path)
    task = runner.schedule(job())
    lease = db.claim("worker-a", clock(), task_id=task)
    output = db.commit_effect(lease, effect(), clock())
    clock.advance(61)

    def must_not_run(j, lease):
        raise AssertionError("NON_IDEMPOTENT_RERUN")

    runner.executors["control"] = StageExecutor("control", "executor/v1", must_not_run)
    assert runner.run_one("worker-b", task_id=task) == output
    assert db.task(task)["state"] == "COMPLETED"


def test_backfill_every_session_counted_and_restart(tmp_path):
    db, clock, runner = setup(tmp_path)
    ids = [runner.schedule(job(job_definition_id="job-" + str(i))) for i in range(3)]
    sessions = tuple(("session-" + str(i), task) for i, task in enumerate(ids))
    db.backfill("plan-1", sessions, clock())
    assert db.backfill_progress("plan-1") == {"PLANNED": 3}
    with pytest.raises(OrchestrationError):
        db.backfill_state("plan-1", "session-0", "COMPLETED_TECHNICALLY", clock())
    runner.run_one("worker", task_id=ids[0])
    db.backfill_state("plan-1", "session-0", "COMPLETED_TECHNICALLY", clock())
    db.backfill_state("plan-1", "session-1", "WAITING_FOR_SOURCE", clock())
    again = Ledger(tmp_path / "ledger.sqlite", disposable_root=tmp_path)
    assert again.backfill_progress("plan-1") == {
        "PLANNED": 1,
        "WAITING_FOR_SOURCE": 1,
        "COMPLETED_TECHNICALLY": 1,
    }
    with pytest.raises(OrchestrationError):
        db.backfill("plan-1", sessions[:-1], clock())
    with pytest.raises(OrchestrationError):
        db.backfill_state("plan-1", "session-0", "FINANCIALLY_ACCEPTED", clock())


def test_local_alert_dedup_review_no_webhook(tmp_path, monkeypatch):
    import socket

    monkeypatch.setattr(
        socket, "create_connection", lambda *a, **k: pytest.fail("EXTERNAL_WEBHOOK")
    )
    db, clock, runner = setup(tmp_path)
    task = runner.schedule(job())
    first = db.alert(task, "BACKFILL_STALLED", clock())
    assert first == db.alert(task, "BACKFILL_STALLED", clock())
    db.review_alert(first, "ACKNOWLEDGED", clock())
    db.review_alert(first, "RESOLVED", clock())
    with db.engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM alert")).scalar_one() == 1
        assert c.execute(text("SELECT count(*) FROM alert_review")).scalar_one() == 2


def test_resource_backpressure_worker_and_output_limits(tmp_path):
    db, clock, runner = setup(
        tmp_path, resources=ResourcePolicy(maximum_pending=2, maximum_workers=1, maximum_batch=1)
    )
    one = runner.schedule(job())
    runner.schedule(job(job_definition_id="two"))
    with pytest.raises(OrchestrationError, match="QUEUE_BACKPRESSURE"):
        runner.schedule(job(job_definition_id="three"))
    assert db.claim("a", clock(), task_id=one)
    assert db.claim("b", clock()) is None
    with pytest.raises(OrchestrationError, match="RESOURCE_OUTPUT_LIMIT"):
        Effect("NON_MARKET_CONTROL", "control/v1", canonical({"value": "x" * 65536}))
    with pytest.raises(OrchestrationError):
        ResourcePolicy(maximum_workers=3)


@pytest.mark.parametrize(
    "table",
    [
        "definition",
        "operation",
        "transition",
        "attempt",
        "attempt_event",
        "effect",
        "alert",
        "backfill_plan",
        "backfill_session",
        "backfill_event",
        "release_observation",
    ],
)
def test_append_only_records_cannot_be_deleted(tmp_path, table):
    db, clock, runner = setup(tmp_path)
    task = runner.schedule(job())
    runner.run_one("worker", task_id=task)
    db.alert(task, "BACKFILL_STALLED", clock())
    db.backfill("p", (("s", task),), clock())
    db.release_observation("expected", "EXPECTED_RELEASE", clock())
    with pytest.raises(IntegrityError), db.transaction() as c:
        c.execute(text("DELETE FROM " + table))


def test_no_automatic_operational_construction_and_publication(tmp_path, monkeypatch):
    from omegadata.orchestration.compatibility import publication_authorized, verify_reprocessing
    from omegadata.track_a.download_manager import DownloadManager

    monkeypatch.setattr(
        DownloadManager, "__init__", lambda *a, **k: pytest.fail("OPERATIONAL_CONSTRUCTOR")
    )
    db, clock, runner = setup(tmp_path)
    task = runner.schedule(job())
    runner.run_one("worker", task_id=task)
    assert not publication_authorized()
    assert not verify_reprocessing(None, None, None, K)
    with pytest.raises(OrchestrationError):
        job(execution_namespace="PRODUCTION")
    with pytest.raises(OrchestrationError):
        db.release_observation("expected", "SUCCESSFUL_VERIFIED_RELEASE", K, "a" * 64)
    with pytest.raises(OrchestrationError):
        Runner(
            db,
            runner.planner,
            {"bad": StageExecutor("bad", "v1", lambda j, lease: effect(), False)},
            clock,
        )


@pytest.mark.parametrize(
    "available,verified,at,expected",
    [
        (None, False, K - timedelta(seconds=1), "NOT_EXPECTED_YET"),
        (None, False, K, "EXPECTED_MISSING"),
        (K, False, K, "AVAILABLE_UNVERIFIED"),
        (K, True, K, "AVAILABLE_VERIFIED"),
        (K, True, K + timedelta(seconds=11), "STALE"),
    ],
)
def test_freshness_distinguishes_expectation_and_authenticity(available, verified, at, expected):
    assert (
        freshness(
            PublicationExpectation(K, 10, True, True),
            at,
            available_at=available,
            independently_verified=verified,
        )
        == expected
    )


def test_unknown_timing_denial_and_metrics_labels():
    assert (
        freshness(
            PublicationExpectation(None, None, True, True),
            K,
            available_at=None,
            independently_verified=False,
        )
        == "COVERAGE_UNKNOWN"
    )
    assert (
        freshness(
            PublicationExpectation(K, 10, False, True),
            K,
            available_at=K,
            independently_verified=True,
        )
        == "UNAUTHORIZED"
    )
    metrics = Metrics()
    metrics.observe("CLAIM", "SUCCESS", 17)
    assert metrics.snapshot() == {("CLAIM", "SUCCESS"): (1, 17)}
    with pytest.raises(OrchestrationError):
        metrics.observe("/raw/SECRET", "SUCCESS", 1)


def test_benchmark_denominators_uncertainty_and_failed_requests():
    assert assurance(0, 0, 1000, 0)["status"] == "INSUFFICIENT_SAMPLE"
    assert assurance(600, 0, 1000, 600)["status"] == "FAIL"
    assert assurance(600, 0, 600, 600)["status"] == "PASS_TARGET"
    assert assurance(600, 0, 600, 1)["status"] == "INSUFFICIENT_SAMPLE"
    assert zero_error_upper_bound(600) < 0.005 and zero_error_upper_bound(3000) < 0.001
    assert quantile([0.1] * 18 + [5, 5], 0.95) == 5
    with pytest.raises(OrchestrationError):
        assurance(1, 2, 1, 1)


def test_exact_od10_commit_reference_verified(tmp_path):
    from test_od10_canonical_storage import commit, database

    from omegadata.canonical_storage.contracts import fingerprint
    from omegadata.orchestration.compatibility import CanonicalVerifier

    store = database(tmp_path)
    version = commit(store)
    manifest = store.manifest(version)
    payload = {
        "operation_id": "operation-1",
        "dataset_version_id": version,
        "manifest_digest": fingerprint(manifest),
        "schema_version": "canonical/v1",
    }
    verifier = CanonicalVerifier(store)
    assert verifier(Effect("OD10_AUDIT", "od10.output/v1", canonical(payload)))
    assert not verifier(
        Effect("OD10_AUDIT", "od10.output/v1", canonical({**payload, "operation_id": "other"}))
    )
    assert not verifier(
        Effect("OD10_AUDIT", "od10.output/v1", canonical({**payload, "manifest_digest": "f" * 64}))
    )
    entry = manifest["file_entries"][0]
    original = store.root / entry["relative_path"]
    original.write_bytes(b"NON_MARKET_TAMPER_CONTROL")
    assert not verifier(Effect("OD10_AUDIT", "od10.output/v1", canonical(payload)))


def test_rights_missing_price_refuses_and_dividend_basis_separate():
    from omegadata.adjustments.contracts import Dividend, Policy, Reference, Rights
    from omegadata.adjustments.factors import factor

    reference = Reference(Decimal("100"), D, K, "control-artifact", "CONTROL")
    rights = Rights(Decimal("4"), Decimal("1"), None, reference, "CONTROL", True)
    policy = Policy("PRICE_RETURN", "BACKWARD")
    assert factor("RIGHTS", rights, policy).status == "INVALID_PARAMETERS"
    exact = factor("RIGHTS", replace(rights, subscription_price=Decimal("50")), policy)
    assert exact.price_factor == Decimal("0.9")
    assert (
        factor("DIVIDEND_CASH", Dividend(Decimal("2"), "CONTROL", None, None), policy).status
        == "NOT_APPLICABLE"
    )


def test_verified_previous_session_skips_closed_control_dates():
    from omegadata.session_calendar import CoverageClaim

    base = control_calendar().claims[0]
    # Anonymous calendar bookkeeping; this is not a claim about any real exchange.
    claims = tuple(
        replace(
            base,
            claim_id="day-" + str(i),
            session_date=D + timedelta(days=i),
            session_type="CLOSED" if i in {-2, -1} else "REGULAR",
            opens_at=None,
        )
        for i in range(-3, 1)
    )
    coverage = CoverageClaim(
        "coverage",
        "CONTROL-X",
        D - timedelta(days=3),
        D + timedelta(days=1),
        K,
        None,
        base.evidence,
        "calendar/v1",
        "COMPLETE",
    )
    calendar = VerifiedCalendar(claims, (coverage,))
    assert D.weekday() == 0
    assert calendar.previous_session("CONTROL-X", D, K, "CANARY_ONLY").claims[
        0
    ].session_date == D - timedelta(days=3)
    with pytest.raises(ValueError, match="CALENDAR_COVERAGE_REQUIRED"):
        replace(calendar, coverage=()).previous_session("CONTROL-X", D, K, "CANARY_ONLY")


def test_benchmark_framework_refuses_structural_certification_and_partial_gate():
    from omegadata.orchestration.benchmarks import Measurement, evaluate, product_gate

    threshold = {
        "benchmark_id": "B13",
        "direction": "max",
        "floor": 3600,
        "target": 900,
        "stretch": 300,
    }
    decision = evaluate(threshold, Measurement(value=Decimal("1"), sample_size=1000000))
    assert decision["acceptance_status"] == "NOT_EXECUTED"
    assert not product_gate((decision,), production_authorized=False)
    release = evaluate(
        {**threshold, "benchmark_id": "B14_RELEASE"},
        Measurement(value=Decimal("1"), sample_size=90),
    )
    assert release["acceptance_status"] == "INSUFFICIENT_OBSERVATION_PERIOD"


def test_benchmark_framework_empty_assurance_and_latency_failures():
    from omegadata.orchestration.benchmarks import Measurement, evaluate

    threshold = {
        "benchmark_id": "B4",
        "direction": "max",
        "floor": 0.01,
        "target": 0.005,
        "stretch": 0.001,
    }
    # Numerical evaluator plumbing only: no financial corpus or authority is asserted.
    fixture = Measurement(
        value=Decimal("0"),
        measurement_scope="AUTHENTIC_PRODUCT",
        sample_size=600,
        independent_sample_size=0,
        runtime_environment="NUMERICAL_PLUMBING_CONTROL",
        evidence_digest="a" * 64,
        independent_oracle_verified=True,
        source_authorized=True,
        security_cleared=True,
        heldout_verified=True,
    )
    assert evaluate(threshold, fixture)["acceptance_status"] == "INSUFFICIENT_SAMPLE"
    bad = evaluate(
        {**threshold, "benchmark_id": "B14_API"}, replace(fixture, value=Decimal(".01"), errors=1)
    )
    assert bad["acceptance_status"] == "FAIL"


def test_unknown_existing_database_not_mutated(tmp_path):
    import sqlite3

    path = tmp_path / "unknown.sqlite"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE untouched(value TEXT)")
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(OrchestrationError, match="LEDGER_OWNERSHIP_REQUIRED"):
        Ledger(path, disposable_root=tmp_path)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_dynamic_resource_admission_defers_without_claim(tmp_path):
    db, clock, runner = setup(tmp_path)
    task = runner.schedule(job())
    runner.resource_admission = lambda: False
    assert runner.run_one("worker", task_id=task) is None
    assert db.task(task)["attempts"] == 0
    runner.resource_admission = lambda: True
    assert runner.run_one("worker", task_id=task)


def test_structural_output_cannot_impersonate_financial_records():
    assert not structural_verifier(Effect("NON_MARKET_CONTROL", "control/v1", '{"price":100}'))
    assert not structural_verifier(
        Effect("NON_MARKET_CONTROL", "control/v1", '{"count":true,"kind":"ANONYMOUS_SCALAR"}')
    )


def test_canonical_scheduled_commit_checks_actual_knowledge_and_validity(tmp_path):
    from test_od10_canonical_storage import D as storage_day
    from test_od10_canonical_storage import K as storage_known
    from test_od10_canonical_storage import commit, database

    from omegadata.canonical_storage.contracts import fingerprint
    from omegadata.orchestration.compatibility import CanonicalVerifier

    store_root = tmp_path / "canonical"
    store_root.mkdir()
    store = database(store_root)
    version = commit(store)
    manifest = store.manifest(version)
    committed = Effect(
        "OD10_AUDIT",
        "od10.output/v1",
        canonical(
            {
                "operation_id": "operation-1",
                "dataset_version_id": version,
                "manifest_digest": fingerprint(manifest),
                "schema_version": "canonical/v1",
            }
        ),
    )
    ledger, clock, runner = setup(tmp_path)
    clock.at = storage_known
    claim = replace(control_calendar().claims[0], session_date=storage_day, opens_at=None)
    calendar = VerifiedCalendar((claim,))
    runner.planner = Planner(calendar, load_policy_register(), control_calendar=True)
    runner.verifier = CanonicalVerifier(store)
    runner.executors["control"] = StageExecutor(
        "control", "executor/v1", lambda j, lease: committed
    )
    definition = job(
        expected_output_domain="OD10_AUDIT",
        knowledge_cutoff=storage_known,
        session_date_or_window=(storage_day, storage_day + timedelta(days=1)),
        valid_from=storage_day,
        valid_to=storage_day + timedelta(days=1),
        calendar_snapshot_digest=digest(calendar.claims),
    )
    task = runner.schedule(definition)
    assert runner.run_one("worker", task_id=task) == digest((task, digest(committed)))
    assert ledger.task(task)["state"] == "COMPLETED"
    assert not runner.verifier.verify_for_job(
        committed, replace(definition, knowledge_cutoff=storage_known - timedelta(seconds=1))
    )
    assert not runner.verifier.verify_for_job(
        committed,
        replace(definition, valid_from=storage_day - timedelta(days=1), valid_to=storage_day),
    )
    runner.verifier = lambda effect: True
    assert not runner.verified(committed, definition)


def test_future_requested_knowledge_is_blocked_until_available(tmp_path):
    ledger, clock, runner = setup(tmp_path)
    task = runner.schedule(job(knowledge_cutoff=K + timedelta(seconds=1)))
    assert ledger.task(task)["state"] == "BLOCKED_DEPENDENCY"
