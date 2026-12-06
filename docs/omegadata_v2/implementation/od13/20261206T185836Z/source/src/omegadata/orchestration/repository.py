"""SQLite WAL projection with immutable definitions, effects, attempts and events.

At-least-once attempts with idempotent, fenced and verified durable effects.
Only disposable explicitly owned local ledgers are accepted; no operational DB discovery.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection

from omegadata.orchestration.contracts import (
    HARD_BLOCKS,
    RETRYABLE,
    Effect,
    JobDefinition,
    Lease,
    OrchestrationError,
    ResourcePolicy,
    RetryPolicy,
    aware,
    canonical,
    digest,
    sha,
    token,
)

TERMINAL = frozenset({"COMPLETED", "FAILED_TERMINAL", "CANCELLED", "DEAD_LETTERED"})
STATES = frozenset(
    {
        "PLANNED",
        "BLOCKED_CALENDAR",
        "BLOCKED_SOURCE_RIGHTS",
        "BLOCKED_DEPENDENCY",
        "ELIGIBLE",
        "CLAIMED",
        "RUNNING",
        "RETRY_SCHEDULED",
        "WAITING_FOR_REVIEW",
        "OUTPUT_COMMITTED",
        *TERMINAL,
    }
)
ALERTS = frozenset(
    {
        "SOURCE_OUTAGE",
        "RETRY_EXHAUSTED",
        "WORKER_CRASH",
        "CALENDAR_UNKNOWN",
        "SOURCE_RIGHTS_BLOCKED",
        "INTEGRITY_FAILURE",
        "BACKFILL_STALLED",
    }
)
DEFAULT_RETRY = RetryPolicy()
DEFAULT_RESOURCES = ResourcePolicy()
BACKFILL_STATES = frozenset(
    {
        "PLANNED",
        "WAITING_FOR_SOURCE",
        "BLOCKED",
        "FAILED",
        "RETRY_SCHEDULED",
        "COMPLETED_TECHNICALLY",
        "FINANCIALLY_ACCEPTED",
    }
)


class Ledger:
    def __init__(
        self,
        path: Path,
        *,
        disposable_root: Path,
        retry: RetryPolicy = DEFAULT_RETRY,
        resources: ResourcePolicy = DEFAULT_RESOURCES,
        hook: Callable[[str], None] | None = None,
    ):
        root = disposable_root.resolve(strict=True)
        if (
            not root.is_dir()
            or path.is_symlink()
            or path.suffix != ".sqlite"
            or not path.resolve().is_relative_to(root)
        ):
            raise OrchestrationError("DISPOSABLE_LEDGER_REQUIRED")
        for p in path.absolute().parents:
            if p.is_symlink():
                raise OrchestrationError("DISPOSABLE_LEDGER_REQUIRED")
        if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
            raise OrchestrationError("DISPOSABLE_LEDGER_REQUIRED")
        owner = path.with_suffix(".owner.json")
        ownership = '{"class":"OD13_OWNED_DISPOSABLE_LEDGER/v1"}'
        if owner.is_symlink() or (
            owner.exists() and (not owner.is_file() or owner.stat().st_nlink != 1)
        ):
            raise OrchestrationError("LEDGER_OWNERSHIP_REQUIRED")
        if path.exists() and (not owner.exists() or owner.read_text() != ownership):
            raise OrchestrationError("LEDGER_OWNERSHIP_REQUIRED")
        if not owner.exists():
            with owner.open("x") as stream:
                stream.write(ownership)
        elif owner.read_text() != ownership:
            raise OrchestrationError("LEDGER_OWNERSHIP_REQUIRED")
        self.retry, self.resources, self.hook = retry, resources, hook
        self.engine = create_engine("sqlite:///" + str(path.resolve()), connect_args={"timeout": 3})
        with self.engine.connect() as c:
            c.exec_driver_sql("PRAGMA journal_mode=WAL")
            c.commit()
        with self.transaction() as c:
            statements = [
                "CREATE TABLE IF NOT EXISTS policy (version TEXT PRIMARY KEY, body TEXT NOT NULL)",
                "CREATE TABLE IF NOT EXISTS metric_snapshot (identity TEXT PRIMARY KEY, body TEXT NOT NULL, at REAL NOT NULL)",
                "CREATE TABLE IF NOT EXISTS definition (task_id TEXT PRIMARY KEY, body TEXT NOT NULL)",
                "CREATE TABLE IF NOT EXISTS operation (operation_id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES definition(task_id))",
                "CREATE TABLE IF NOT EXISTS task (task_id TEXT PRIMARY KEY REFERENCES definition(task_id), state TEXT NOT NULL, created REAL NOT NULL, due REAL NOT NULL, epoch INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0, first_started REAL, lease_id TEXT, worker TEXT, expires REAL, heartbeat REAL, attempt_id TEXT)",
                "CREATE INDEX IF NOT EXISTS queue_due ON task(state,due,created)",
                "CREATE TABLE IF NOT EXISTS transition (seq INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL REFERENCES definition(task_id), state TEXT NOT NULL, at REAL NOT NULL, attempt_id TEXT, epoch INTEGER, reason TEXT)",
                "CREATE TABLE IF NOT EXISTS attempt (attempt_id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES definition(task_id), worker TEXT NOT NULL, lease_id TEXT NOT NULL, epoch INTEGER NOT NULL, started REAL NOT NULL)",
                "CREATE TABLE IF NOT EXISTS attempt_event (seq INTEGER PRIMARY KEY AUTOINCREMENT, attempt_id TEXT NOT NULL REFERENCES attempt(attempt_id), state TEXT NOT NULL, at REAL NOT NULL, reason TEXT)",
                "CREATE TABLE IF NOT EXISTS effect (task_id TEXT PRIMARY KEY REFERENCES definition(task_id), output_id TEXT UNIQUE NOT NULL, manifest_digest TEXT NOT NULL, body TEXT NOT NULL, committed REAL NOT NULL, epoch INTEGER NOT NULL)",
                "CREATE TABLE IF NOT EXISTS task_checkpoint (seq INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL REFERENCES definition(task_id), cursor INTEGER NOT NULL, content_digest TEXT NOT NULL, at REAL NOT NULL, epoch INTEGER NOT NULL)",
                "CREATE INDEX IF NOT EXISTS checkpoint_latest ON task_checkpoint(task_id,seq)",
                "CREATE TABLE IF NOT EXISTS alert (alert_id TEXT PRIMARY KEY, task_id TEXT NOT NULL, kind TEXT NOT NULL, created REAL NOT NULL)",
                "CREATE TABLE IF NOT EXISTS alert_review (seq INTEGER PRIMARY KEY AUTOINCREMENT, alert_id TEXT NOT NULL REFERENCES alert(alert_id), state TEXT NOT NULL, at REAL NOT NULL)",
                "CREATE TABLE IF NOT EXISTS backfill_plan (plan_id TEXT PRIMARY KEY, body TEXT NOT NULL)",
                "CREATE TABLE IF NOT EXISTS backfill_session (plan_id TEXT NOT NULL REFERENCES backfill_plan(plan_id), session_key TEXT NOT NULL, task_id TEXT NOT NULL REFERENCES definition(task_id), PRIMARY KEY(plan_id,session_key))",
                "CREATE TABLE IF NOT EXISTS backfill_event (seq INTEGER PRIMARY KEY AUTOINCREMENT, plan_id TEXT NOT NULL, session_key TEXT NOT NULL, state TEXT NOT NULL, at REAL NOT NULL, UNIQUE(plan_id,session_key,state,at), FOREIGN KEY(plan_id,session_key) REFERENCES backfill_session(plan_id,session_key))",
                "CREATE INDEX IF NOT EXISTS backfill_latest ON backfill_event(plan_id,session_key,seq)",
                "CREATE TABLE IF NOT EXISTS release_observation (observation_id TEXT PRIMARY KEY, expected_id TEXT NOT NULL, state TEXT NOT NULL, at REAL NOT NULL, verification_digest TEXT)",
            ]
            for statement in statements:
                c.execute(text(statement))
            for table in (
                "policy",
                "metric_snapshot",
                "definition",
                "operation",
                "transition",
                "attempt",
                "attempt_event",
                "effect",
                "task_checkpoint",
                "alert",
                "alert_review",
                "backfill_plan",
                "backfill_session",
                "backfill_event",
                "release_observation",
            ):
                for action in ("UPDATE", "DELETE"):
                    c.execute(
                        text(
                            f"CREATE TRIGGER IF NOT EXISTS immutable_{table}_{action} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT, 'APPEND_ONLY'); END"
                        )
                    )
            for policy in (retry, resources):
                body = canonical(policy)
                old = c.execute(
                    text("SELECT body FROM policy WHERE version=:v"), {"v": policy.version}
                ).scalar_one_or_none()
                if old is not None and old != body:
                    raise OrchestrationError("POLICY_VERSION_REUSE")
                c.execute(
                    text("INSERT OR IGNORE INTO policy VALUES (:v,:b)"),
                    {"v": policy.version, "b": body},
                )

    @contextmanager
    def transaction(self) -> Iterator[Connection]:
        with self.engine.connect() as c:
            c.exec_driver_sql("PRAGMA foreign_keys=ON")
            c.exec_driver_sql("PRAGMA synchronous=FULL")
            c.commit()
            c.exec_driver_sql("BEGIN IMMEDIATE")
            try:
                yield c
                c.commit()
            except BaseException:
                c.rollback()
                raise

    def checkpoint(self, stage: str) -> None:
        if self.hook:
            self.hook(stage)

    def _event(
        self, c: Connection, task: str, state: str, at: datetime, reason: str | None = None
    ) -> None:
        if state not in STATES:
            raise OrchestrationError("STATE_INVALID")
        c.execute(text("UPDATE task SET state=:s WHERE task_id=:t"), {"s": state, "t": task})
        c.execute(
            text(
                "INSERT INTO transition(task_id,state,at,attempt_id,epoch,reason) SELECT task_id,:s,:a,attempt_id,epoch,:r FROM task WHERE task_id=:t"
            ),
            {"s": state, "a": at.timestamp(), "r": reason, "t": task},
        )

    def _alert(self, c: Connection, task: str, kind: str, at: datetime) -> str:
        sha(task)
        if kind not in ALERTS:
            raise OrchestrationError("ALERT_KIND")
        identity = digest((task, kind))
        c.execute(
            text("INSERT OR IGNORE INTO alert VALUES (:i,:t,:k,:a)"),
            {"i": identity, "t": task, "k": kind, "a": at.timestamp()},
        )
        return identity

    def schedule(
        self, job: JobDefinition, state: str, at: datetime, *, operation_id: str | None = None
    ) -> str:
        aware(at)
        if state not in {
            "PLANNED",
            "ELIGIBLE",
            "BLOCKED_CALENDAR",
            "BLOCKED_SOURCE_RIGHTS",
            "BLOCKED_DEPENDENCY",
            "WAITING_FOR_REVIEW",
        }:
            raise OrchestrationError("INITIAL_STATE_INVALID")
        if (
            job.retry_policy_version != self.retry.version
            or job.resource_policy_version != self.resources.version
        ):
            raise OrchestrationError("POLICY_VERSION_MISMATCH")
        task, op = job.task_id, operation_id or job.task_id
        token(op)
        with self.transaction() as c:
            prior = c.execute(
                text("SELECT task_id FROM operation WHERE operation_id=:o"), {"o": op}
            ).scalar_one_or_none()
            if prior is not None and prior != task:
                raise OrchestrationError("OPERATION_ID_REUSE")
            old = c.execute(
                text("SELECT body FROM definition WHERE task_id=:t"), {"t": task}
            ).scalar_one_or_none()
            if old is not None:
                if old != canonical(job):
                    raise OrchestrationError("DEFINITION_CONFLICT")
                c.execute(
                    text("INSERT OR IGNORE INTO operation VALUES (:o,:t)"), {"o": op, "t": task}
                )
                return task
            pending = c.execute(
                text(
                    "SELECT count(*) FROM task WHERE state NOT IN ('COMPLETED','FAILED_TERMINAL','CANCELLED','DEAD_LETTERED')"
                )
            ).scalar_one()
            if pending >= self.resources.maximum_pending:
                raise OrchestrationError("QUEUE_BACKPRESSURE")
            c.execute(
                text("INSERT INTO definition VALUES (:t,:b)"), {"t": task, "b": canonical(job)}
            )
            c.execute(text("INSERT INTO operation VALUES (:o,:t)"), {"o": op, "t": task})
            c.execute(
                text("INSERT INTO task(task_id,state,created,due) VALUES (:t,:s,:a,:a)"),
                {"t": task, "s": state, "a": at.timestamp()},
            )
            self._event(c, task, state, at)
            if state == "BLOCKED_CALENDAR":
                self._alert(c, task, "CALENDAR_UNKNOWN", at)
            if state == "BLOCKED_SOURCE_RIGHTS":
                self._alert(c, task, "SOURCE_RIGHTS_BLOCKED", at)
        return task

    def task(self, identity: str) -> dict[str, Any]:
        with self.engine.connect() as c:
            row = (
                c.execute(
                    text(
                        "SELECT t.*,d.body FROM task t JOIN definition d USING(task_id) WHERE task_id=:t"
                    ),
                    {"t": identity},
                )
                .mappings()
                .one()
            )
            return dict(row)

    def claim(self, worker: str, at: datetime, *, task_id: str | None = None) -> Lease | None:
        aware(at)
        token(worker)
        with self.transaction() as c:
            active = c.execute(
                text(
                    "SELECT count(*) FROM task WHERE state IN ('CLAIMED','RUNNING','OUTPUT_COMMITTED') AND expires>:n"
                ),
                {"n": at.timestamp()},
            ).scalar_one()
            if active >= self.resources.maximum_workers:
                return None
            row = (
                c.execute(
                    text(
                        "SELECT * FROM task WHERE ((state IN ('ELIGIBLE','RETRY_SCHEDULED') AND due<=:n) OR (state IN ('CLAIMED','RUNNING','OUTPUT_COMMITTED') AND expires<=:n)) AND (:t IS NULL OR task_id=:t) ORDER BY created,task_id LIMIT 1"
                    ),
                    {"n": at.timestamp(), "t": task_id},
                )
                .mappings()
                .first()
            )
            if row is None:
                return None
            task = row["task_id"]
            has_effect = (
                c.execute(text("SELECT 1 FROM effect WHERE task_id=:t"), {"t": task}).first()
                is not None
            )
            if row["attempt_id"] is not None and row["state"] in {
                "CLAIMED",
                "RUNNING",
                "OUTPUT_COMMITTED",
            }:
                c.execute(
                    text(
                        "INSERT INTO attempt_event(attempt_id,state,at,reason) VALUES (:i,'LEASE_EXPIRED',:n,'TRANSIENT_WORKER_FAILURE')"
                    ),
                    {"i": row["attempt_id"], "n": at.timestamp()},
                )
                self._alert(c, task, "WORKER_CRASH", at)
            first = row["first_started"] if row["first_started"] is not None else at.timestamp()
            if has_effect and row["attempts"] >= 2 * self.retry.maximum_attempts:
                self._event(c, task, "WAITING_FOR_REVIEW", at, "ACKNOWLEDGEMENT_BUDGET_EXHAUSTED")
                self._alert(c, task, "RETRY_EXHAUSTED", at)
                return None
            if not has_effect and (
                row["attempts"] >= self.retry.maximum_attempts
                or at.timestamp() >= first + self.retry.total_retry_deadline
            ):
                self._event(c, task, "DEAD_LETTERED", at, "RETRY_BUDGET_EXHAUSTED")
                self._alert(c, task, "RETRY_EXHAUSTED", at)
                return None
            epoch = row["epoch"] + 1
            attempt = digest((task, epoch, "attempt"))
            lease = digest((task, epoch, worker, "lease"))
            expires = at + timedelta(seconds=self.retry.attempt_timeout)
            c.execute(
                text(
                    "UPDATE task SET epoch=:e,attempts=attempts+1,first_started=:f,lease_id=:l,worker=:w,expires=:x,heartbeat=:n,attempt_id=:i WHERE task_id=:t"
                ),
                {
                    "e": epoch,
                    "f": first,
                    "l": lease,
                    "w": worker,
                    "x": expires.timestamp(),
                    "n": at.timestamp(),
                    "i": attempt,
                    "t": task,
                },
            )
            c.execute(
                text("INSERT INTO attempt VALUES (:i,:t,:w,:l,:e,:n)"),
                {"i": attempt, "t": task, "w": worker, "l": lease, "e": epoch, "n": at.timestamp()},
            )
            self._event(c, task, "CLAIMED", at)
            return Lease(task, attempt, lease, worker, epoch, at, expires)

    def _fence(self, c: Connection, lease: Lease, at: datetime) -> Any:
        aware(at)
        row = (
            c.execute(text("SELECT * FROM task WHERE task_id=:t"), {"t": lease.task_id})
            .mappings()
            .one()
        )
        if (
            row["lease_id"] != lease.lease_id
            or row["epoch"] != lease.fencing_epoch
            or row["worker"] != lease.worker_identity
            or row["attempt_id"] != lease.attempt_id
            or row["expires"] <= at.timestamp()
            or row["state"] not in {"CLAIMED", "RUNNING", "OUTPUT_COMMITTED"}
        ):
            raise OrchestrationError("STALE_LEASE")
        return row

    def running(self, lease: Lease, at: datetime) -> None:
        with self.transaction() as c:
            self._fence(c, lease, at)
            self._event(c, lease.task_id, "RUNNING", at)
            c.execute(
                text("INSERT INTO attempt_event(attempt_id,state,at) VALUES (:i,'RUNNING',:a)"),
                {"i": lease.attempt_id, "a": at.timestamp()},
            )

    def heartbeat(self, lease: Lease, at: datetime) -> None:
        with self.transaction() as c:
            row = self._fence(c, lease, at)
            # Heartbeats cannot extend an attempt beyond its original timeout.
            if at.timestamp() < row["heartbeat"]:
                raise OrchestrationError("CLOCK_REGRESSION")
            c.execute(
                text("UPDATE task SET heartbeat=:a WHERE task_id=:t"),
                {"a": at.timestamp(), "t": lease.task_id},
            )
            c.execute(
                text("INSERT INTO attempt_event(attempt_id,state,at) VALUES (:i,'HEARTBEAT',:a)"),
                {"i": lease.attempt_id, "a": at.timestamp()},
            )

    def commit_effect(self, lease: Lease, effect: Effect, at: datetime) -> str:
        body = canonical(effect)
        if len(body.encode()) > self.resources.maximum_output_bytes:
            raise OrchestrationError("RESOURCE_OUTPUT_LIMIT")
        with self.transaction() as c:
            self._fence(c, lease, at)
            job = JobDefinition.from_json(
                c.execute(
                    text("SELECT body FROM definition WHERE task_id=:t"), {"t": lease.task_id}
                ).scalar_one()
            )
            if effect.domain != job.expected_output_domain:
                raise OrchestrationError("OUTPUT_DOMAIN_MISMATCH")
            manifest = digest(effect)
            identity = digest((lease.task_id, manifest))
            old = (
                c.execute(text("SELECT * FROM effect WHERE task_id=:t"), {"t": lease.task_id})
                .mappings()
                .first()
            )
            if old is not None and (old["output_id"] != identity or old["body"] != body):
                raise OrchestrationError("OUTPUT_CONFLICT")
            c.execute(
                text("INSERT OR IGNORE INTO effect VALUES (:t,:i,:m,:b,:a,:e)"),
                {
                    "t": lease.task_id,
                    "i": identity,
                    "m": manifest,
                    "b": body,
                    "a": at.timestamp(),
                    "e": lease.fencing_epoch,
                },
            )
            self._event(c, lease.task_id, "OUTPUT_COMMITTED", at)
            self.checkpoint("during_state_transaction")
            return identity

    def output(self, task_id: str) -> dict[str, Any] | None:
        with self.engine.connect() as c:
            row = (
                c.execute(text("SELECT * FROM effect WHERE task_id=:t"), {"t": task_id})
                .mappings()
                .first()
            )
            if row is None:
                return None
            item = dict(row)
            effect = Effect(**json.loads(item["body"]))
            if (
                digest(effect) != item["manifest_digest"]
                or digest((task_id, item["manifest_digest"])) != item["output_id"]
            ):
                raise OrchestrationError("INVALID_MANIFEST")
            return item

    def save_checkpoint(self, lease: Lease, cursor: int, content_digest: str, at: datetime) -> None:
        sha(content_digest)
        if type(cursor) is not int or not 0 <= cursor <= 1000000:
            raise OrchestrationError("CHECKPOINT_RESOURCE_LIMIT")
        with self.transaction() as c:
            self._fence(c, lease, at)
            old = c.execute(
                text(
                    "SELECT cursor FROM task_checkpoint WHERE task_id=:t ORDER BY seq DESC LIMIT 1"
                ),
                {"t": lease.task_id},
            ).scalar_one_or_none()
            if old is not None and cursor <= old:
                raise OrchestrationError("CHECKPOINT_REGRESSION")
            c.execute(
                text(
                    "INSERT INTO task_checkpoint(task_id,cursor,content_digest,at,epoch) VALUES (:t,:p,:d,:a,:e)"
                ),
                {
                    "t": lease.task_id,
                    "p": cursor,
                    "d": content_digest,
                    "a": at.timestamp(),
                    "e": lease.fencing_epoch,
                },
            )

    def load_checkpoint(self, task_id: str) -> dict[str, Any] | None:
        with self.engine.connect() as c:
            row = (
                c.execute(
                    text(
                        "SELECT cursor,content_digest,epoch FROM task_checkpoint WHERE task_id=:t ORDER BY seq DESC LIMIT 1"
                    ),
                    {"t": task_id},
                )
                .mappings()
                .first()
            )
            return dict(row) if row is not None else None

    def complete(self, lease: Lease, at: datetime, verify: Callable[[Effect], bool]) -> str:
        # Re-read persisted content and verify commitment; never trust executor exit status.
        item = self.output(lease.task_id)
        if item is None or not verify(Effect(**json.loads(item["body"]))):
            raise OrchestrationError("INVALID_MANIFEST")
        with self.transaction() as c:
            row = self._fence(c, lease, at)
            if row["state"] != "OUTPUT_COMMITTED":
                # Recovery acknowledged the same existing durable output under a fresh lease.
                self._event(c, lease.task_id, "OUTPUT_COMMITTED", at)
            self._event(c, lease.task_id, "COMPLETED", at)
            c.execute(
                text("INSERT INTO attempt_event(attempt_id,state,at) VALUES (:i,'COMPLETED',:a)"),
                {"i": lease.attempt_id, "a": at.timestamp()},
            )
        return str(item["output_id"])

    def fail(self, lease: Lease, reason: str, at: datetime) -> str:
        if reason not in RETRYABLE | HARD_BLOCKS | {
            "RESOURCE_OUTPUT_LIMIT",
            "EXECUTOR_FAILURE",
            "ATTEMPT_TIMEOUT",
        }:
            reason = "EXECUTOR_FAILURE"
        with self.transaction() as c:
            row = self._fence(c, lease, at)
            state = "FAILED_TERMINAL"
            if reason in RETRYABLE:
                delay = self.retry.delay(row["attempts"])
                deadline = row["first_started"] + self.retry.total_retry_deadline
                state = (
                    "RETRY_SCHEDULED"
                    if row["attempts"] < self.retry.maximum_attempts
                    and at.timestamp() + delay < deadline
                    else "DEAD_LETTERED"
                )
                c.execute(
                    text("UPDATE task SET due=:d WHERE task_id=:t"),
                    {"d": at.timestamp() + delay, "t": lease.task_id},
                )
            if reason in {"SOURCE_RIGHTS_DENIED", "SOURCE_AUTHORITY_UNKNOWN"}:
                state = "BLOCKED_SOURCE_RIGHTS"
                self._alert(c, lease.task_id, "SOURCE_RIGHTS_BLOCKED", at)
            if reason == "CALENDAR_COVERAGE_UNKNOWN":
                state = "BLOCKED_CALENDAR"
                self._alert(c, lease.task_id, "CALENDAR_UNKNOWN", at)
            if reason in {"INVALID_MANIFEST", "INVALID_SOURCE_EVIDENCE", "FINANCIAL_HARD_BLOCK"}:
                self._alert(c, lease.task_id, "INTEGRITY_FAILURE", at)
            if state == "DEAD_LETTERED":
                self._alert(c, lease.task_id, "RETRY_EXHAUSTED", at)
            self._event(c, lease.task_id, state, at, reason)
            c.execute(
                text("INSERT INTO attempt_event(attempt_id,state,at,reason) VALUES (:i,:s,:a,:r)"),
                {"i": lease.attempt_id, "s": state, "a": at.timestamp(), "r": reason},
            )
            return state

    def refresh(self, task_id: str, state: str, at: datetime) -> None:
        if state not in {
            "ELIGIBLE",
            "BLOCKED_CALENDAR",
            "BLOCKED_SOURCE_RIGHTS",
            "BLOCKED_DEPENDENCY",
            "WAITING_FOR_REVIEW",
        }:
            raise OrchestrationError("STATE_INVALID")
        with self.transaction() as c:
            row = c.execute(
                text("SELECT state FROM task WHERE task_id=:t"), {"t": task_id}
            ).scalar_one()
            if row not in {
                "PLANNED",
                "BLOCKED_CALENDAR",
                "BLOCKED_SOURCE_RIGHTS",
                "BLOCKED_DEPENDENCY",
                "WAITING_FOR_REVIEW",
                "ELIGIBLE",
            }:
                raise OrchestrationError("TRANSITION_REFUSED")
            self._event(c, task_id, state, at)

    def alert(self, task_id: str, kind: str, at: datetime) -> str:
        with self.transaction() as c:
            return self._alert(c, task_id, kind, at)

    def review_alert(self, identity: str, state: str, at: datetime) -> None:
        if state not in {"OPEN", "ACKNOWLEDGED", "RESOLVED"}:
            raise OrchestrationError("ALERT_REVIEW_STATE")
        with self.transaction() as c:
            c.execute(
                text("INSERT INTO alert_review(alert_id,state,at) VALUES (:i,:s,:a)"),
                {"i": identity, "s": state, "a": at.timestamp()},
            )

    def backfill(self, plan_id: str, sessions: tuple[tuple[str, str], ...], at: datetime) -> None:
        token(plan_id)
        if (
            not sessions
            or len(sessions) > self.resources.maximum_pending
            or len({s for s, _ in sessions}) != len(sessions)
        ):
            raise OrchestrationError("BACKFILL_ACCOUNTING")
        body = canonical(sorted(sessions))
        with self.transaction() as c:
            old = c.execute(
                text("SELECT body FROM backfill_plan WHERE plan_id=:p"), {"p": plan_id}
            ).scalar_one_or_none()
            if old is not None and old != body:
                raise OrchestrationError("BACKFILL_ID_REUSE")
            c.execute(
                text("INSERT OR IGNORE INTO backfill_plan VALUES (:p,:b)"),
                {"p": plan_id, "b": body},
            )
            for session, task in sessions:
                token(session)
                c.execute(
                    text("INSERT OR IGNORE INTO backfill_session VALUES (:p,:s,:t)"),
                    {"p": plan_id, "s": session, "t": task},
                )
                c.execute(
                    text(
                        "INSERT OR IGNORE INTO backfill_event(plan_id,session_key,state,at) VALUES (:p,:s,'PLANNED',:a)"
                    ),
                    {"p": plan_id, "s": session, "a": at.timestamp()},
                )

    def backfill_state(self, plan_id: str, session: str, state: str, at: datetime) -> None:
        if state not in BACKFILL_STATES or state == "FINANCIALLY_ACCEPTED":
            raise OrchestrationError("FINANCIAL_HARD_BLOCK")
        with self.transaction() as c:
            if state == "COMPLETED_TECHNICALLY":
                status = c.execute(
                    text(
                        "SELECT t.state FROM backfill_session b JOIN task t ON b.task_id=t.task_id WHERE b.plan_id=:p AND b.session_key=:s"
                    ),
                    {"p": plan_id, "s": session},
                ).scalar_one()
                if status != "COMPLETED":
                    raise OrchestrationError("BACKFILL_OUTPUT_REQUIRED")
            c.execute(
                text(
                    "INSERT INTO backfill_event(plan_id,session_key,state,at) VALUES (:p,:s,:v,:a)"
                ),
                {"p": plan_id, "s": session, "v": state, "a": at.timestamp()},
            )

    def backfill_progress(self, plan_id: str) -> dict[str, int]:
        with self.engine.connect() as c:
            rows = c.execute(
                text(
                    "SELECT e.state,count(*) AS n FROM backfill_event e WHERE e.plan_id=:p AND e.seq=(SELECT max(x.seq) FROM backfill_event x WHERE x.plan_id=e.plan_id AND x.session_key=e.session_key) GROUP BY e.state"
                ),
                {"p": plan_id},
            ).all()
            return {r[0]: r[1] for r in rows}

    def release_observation(
        self, expected_id: str, state: str, at: datetime, verification_digest: str | None = None
    ) -> None:
        token(expected_id)
        aware(at)
        if verification_digest is not None:
            sha(verification_digest)
        if state not in {
            "EXPECTED_RELEASE",
            "SUCCESSFUL_VERIFIED_RELEASE",
            "FAILED_RELEASE",
            "BLOCKED_RELEASE",
            "MISSED_RELEASE",
            "NO_RELEASE_EXPECTED",
        }:
            raise OrchestrationError("RELEASE_OBSERVATION_STATE")
        # Scheduler cannot self-certify financial release success.
        if state == "SUCCESSFUL_VERIFIED_RELEASE":
            raise OrchestrationError("PRODUCTION_PUBLICATION_DISABLED")
        identity = digest((expected_id, state, at, verification_digest))
        with self.transaction() as c:
            c.execute(
                text("INSERT OR IGNORE INTO release_observation VALUES (:i,:e,:s,:a,:v)"),
                {
                    "i": identity,
                    "e": expected_id,
                    "s": state,
                    "a": at.timestamp(),
                    "v": verification_digest,
                },
            )

    def counts(self) -> dict[str, int]:
        with self.engine.connect() as c:
            return {
                r[0]: r[1]
                for r in c.execute(text("SELECT state,count(*) FROM task GROUP BY state"))
            }

    def persist_metrics(self, values: dict[tuple[str, str], tuple[int, int]], at: datetime) -> str:
        from omegadata.orchestration.monitoring import OUTCOMES, STAGES

        aware(at)
        if len(values) > len(STAGES) * len(OUTCOMES):
            raise OrchestrationError("METRIC_LABEL_INVALID")
        for (stage, outcome), (count, elapsed) in values.items():
            if (
                stage not in STAGES
                or outcome not in OUTCOMES
                or type(count) is not int
                or type(elapsed) is not int
                or count < 0
                or elapsed < 0
            ):
                raise OrchestrationError("METRIC_LABEL_INVALID")
        body = canonical(
            sorted(
                (stage, outcome, count, elapsed)
                for (stage, outcome), (count, elapsed) in values.items()
            )
        )
        identity = digest((body, at))
        with self.transaction() as c:
            c.execute(
                text("INSERT OR IGNORE INTO metric_snapshot VALUES (:i,:b,:a)"),
                {"i": identity, "b": body, "a": at.timestamp()},
            )
        return identity
