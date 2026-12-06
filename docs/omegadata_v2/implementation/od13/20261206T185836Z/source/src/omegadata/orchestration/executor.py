"""Injected, bounded structural executors only; no downloads or service factories."""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from itertools import islice
from time import perf_counter_ns

from sqlalchemy.exc import NoResultFound

from omegadata.orchestration.contracts import Effect, JobDefinition, Lease, OrchestrationError
from omegadata.orchestration.monitoring import Metrics
from omegadata.orchestration.planning import Planner
from omegadata.orchestration.repository import Ledger


def validate_graph(graph: Mapping[str, tuple[str, ...]]) -> None:
    if len(graph) > 10000 or any(len(v) > 64 for v in graph.values()):
        raise OrchestrationError("DEPENDENCY_RESOURCE_LIMIT")
    indegree = {k: len(set(v)) for k, v in graph.items()}
    reverse: dict[str, list[str]] = {k: [] for k in graph}
    for k, parents in graph.items():
        for parent in set(parents):
            if parent not in graph:
                raise OrchestrationError("DEPENDENCY_MISSING")
            reverse[parent].append(k)
    queue = deque(k for k, n in indegree.items() if n == 0)
    visited = 0
    while queue:
        node = queue.popleft()
        visited += 1
        for child in reverse[node]:
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)
    if visited != len(graph):
        raise OrchestrationError("DEPENDENCY_CYCLE")


def structural_verifier(effect: Effect) -> bool:
    # JSON content has already been reparsed from the durable ledger, not executor status.
    value = json.loads(effect.payload_json)
    return bool(
        effect.domain == "NON_MARKET_CONTROL"
        and effect.schema_version == "control/v1"
        and isinstance(value, dict)
        and set(value) == {"count", "kind"}
        and value["kind"] == "ANONYMOUS_SCALAR"
        and type(value["count"]) is int
        and 0 <= value["count"] <= 1000000
    )


@dataclass(frozen=True)
class StageExecutor:
    identity: str
    version: str
    execute: Callable[[JobDefinition, Lease], Effect]
    idempotent_fenced_effects: bool = True
    structural_only: bool = True


class Runner:
    def __init__(
        self,
        ledger: Ledger,
        planner: Planner,
        executors: Mapping[str, StageExecutor],
        clock: Callable[[], datetime],
        *,
        verifier: Callable[[Effect], bool] = structural_verifier,
        resource_admission: Callable[[], bool] | None = None,
    ):
        if any(
            not e.structural_only or not e.idempotent_fenced_effects or k != e.identity
            for k, e in executors.items()
        ):
            raise OrchestrationError("UNFENCED_EXECUTOR_REFUSED")
        self.ledger, self.planner, self.executors, self.clock, self.verifier = (
            ledger,
            planner,
            dict(executors),
            clock,
            verifier,
        )
        self.metrics = Metrics()
        self.resource_admission = resource_admission

    def verified(self, effect: Effect, job: JobDefinition) -> bool:
        if effect.domain == "OD10_AUDIT":
            verifier = getattr(self.verifier, "verify_for_job", None)
            return bool(callable(verifier) and verifier(effect, job))
        return bool(self.verifier(effect))

    def dependencies(self, job: JobDefinition, at: datetime) -> bool:
        for ref in job.upstream_output_references:
            try:
                parent = self.ledger.task(ref.upstream_task_identity)
                definition = JobDefinition.from_json(parent["body"])
                output = self.ledger.output(ref.upstream_task_identity)
                if (
                    parent["state"] != "COMPLETED"
                    or output is None
                    or output["output_id"] != ref.upstream_output_identity
                    or output["manifest_digest"] != ref.upstream_manifest_digest
                    or definition.knowledge_cutoff != ref.upstream_knowledge_cutoff
                    or not self.planner.source_allowed(definition, at)
                ):
                    return False
                effect = Effect(**json.loads(output["body"]))
                if effect.schema_version != ref.upstream_schema_version or not self.verified(
                    effect, definition
                ):
                    return False
            except (ValueError, KeyError, NoResultFound):
                return False
        return True

    def schedule(self, job: JobDefinition, operation_id: str | None = None) -> str:
        tick = perf_counter_ns()
        at = self.clock()
        state = self.planner.plan(job, at).state
        if state == "ELIGIBLE" and not self.dependencies(job, at):
            state = "BLOCKED_DEPENDENCY"
        result = self.ledger.schedule(job, state, at, operation_id=operation_id)
        self.metrics.observe(
            "PLAN", "SUCCESS" if state == "ELIGIBLE" else "BLOCKED", perf_counter_ns() - tick
        )
        return result

    def schedule_batch(self, jobs: Iterable[JobDefinition]) -> tuple[str, ...]:
        # Bounded partial scheduling; returned identities make every accepted item explicit.
        batch = tuple(islice(jobs, self.ledger.resources.maximum_batch + 1))
        if len(batch) > self.ledger.resources.maximum_batch:
            raise OrchestrationError("BATCH_RESOURCE_LIMIT")
        return tuple(self.schedule(job) for job in batch)

    def refresh(self, task_id: str) -> None:
        job = JobDefinition.from_json(self.ledger.task(task_id)["body"])
        state = self.planner.plan(job, self.clock()).state
        if state == "ELIGIBLE" and not self.dependencies(job, self.clock()):
            state = "BLOCKED_DEPENDENCY"
        self.ledger.refresh(task_id, state, self.clock())

    def run_one(self, worker: str, *, task_id: str | None = None) -> str | None:
        if self.resource_admission is not None and not self.resource_admission():
            self.metrics.observe("CLAIM", "BLOCKED", 0)
            return None
        self.ledger.checkpoint("before_task_claim")
        tick = perf_counter_ns()
        lease = self.ledger.claim(worker, self.clock(), task_id=task_id)
        self.metrics.observe("CLAIM", "SUCCESS" if lease else "BLOCKED", perf_counter_ns() - tick)
        if lease is None:
            return None
        self.ledger.checkpoint("after_task_claim")
        job = JobDefinition.from_json(self.ledger.task(lease.task_id)["body"])
        try:
            plan = self.planner.plan(job, self.clock())
            if not plan.execution_allowed:
                raise OrchestrationError(
                    "SOURCE_RIGHTS_DENIED"
                    if plan.state == "BLOCKED_SOURCE_RIGHTS"
                    else "CALENDAR_COVERAGE_UNKNOWN"
                )
            if not self.dependencies(job, self.clock()):
                raise OrchestrationError("INVALID_MANIFEST")
            self.ledger.running(lease, self.clock())
            prior = self.ledger.output(lease.task_id)
            if prior is None:
                executor = self.executors.get(job.executor_identity)
                if executor is None or executor.version != job.executor_version:
                    raise OrchestrationError("INVALID_MANIFEST")
                self.ledger.checkpoint("during_execution")
                tick = perf_counter_ns()
                effect = executor.execute(job, lease)
                self.metrics.observe("EXECUTE", "SUCCESS", perf_counter_ns() - tick)
                if type(effect) is not Effect or not self.verified(effect, job):
                    raise OrchestrationError("INVALID_MANIFEST")
                self.ledger.checkpoint("before_output_commit")
                if not self.planner.source_allowed(job, self.clock()):
                    raise OrchestrationError("SOURCE_RIGHTS_DENIED")
                tick = perf_counter_ns()
                self.ledger.commit_effect(lease, effect, self.clock())
                self.metrics.observe("COMMIT", "SUCCESS", perf_counter_ns() - tick)
                self.ledger.checkpoint("after_output_commit_before_ack")
            if not self.planner.source_allowed(job, self.clock()) or not self.dependencies(
                job, self.clock()
            ):
                raise OrchestrationError("SOURCE_RIGHTS_DENIED")
            tick = perf_counter_ns()
            identity = self.ledger.complete(
                lease, self.clock(), lambda effect: self.verified(effect, job)
            )
            self.metrics.observe("VERIFY", "SUCCESS", perf_counter_ns() - tick)
            self.ledger.checkpoint("after_completion_before_ack")
            return identity
        except OrchestrationError as error:
            if str(error) == "STALE_LEASE":
                raise
            return self.ledger.fail(lease, str(error), self.clock())
        except Exception:
            # Arbitrary executor exception text is never persisted or emitted.
            return self.ledger.fail(lease, "EXECUTOR_FAILURE", self.clock())
