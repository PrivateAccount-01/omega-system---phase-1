"""Bounded anonymous scalar performance and externally interrupted worker controls."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import resource
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from sqlalchemy import text

from omegadata.orchestration.contracts import digest
from omegadata.orchestration.monitoring import quantile
from omegadata.orchestration.repository import Ledger


def crash_worker(config):
    from test_od13_orchestration import Clock, K, control_calendar, effect, job

    from omegadata.orchestration.executor import Runner, StageExecutor
    from omegadata.orchestration.planning import Planner
    from omegadata.track_a.source_rights import load_policy_register

    shared = Path("/work/shared")
    assert (shared / "OWNER.json").read_text() == '{"class":"OD13_NON_MARKET_SHARED/v1"}'
    role = config["od13_role"]
    clock = Clock(K + timedelta(seconds=61) if role["mode"] == "recover" else K)

    def hook(point):
        if point == role.get("point"):
            (shared / "reached.json").write_text(
                json.dumps({"point": point, "worker_pid": os.getpid()})
            )
            # Only the trusted host supervisor can interrupt this isolated process.
            while True:
                time.sleep(0.1)

    ledger = Ledger(shared / "ledger.sqlite", disposable_root=shared, hook=hook)
    planner = Planner(control_calendar(), load_policy_register(), control_calendar=True)
    calls = []

    def execute(j, lease):
        calls.append(j.task_id)
        return effect()

    runner = Runner(
        ledger, planner, {"control": StageExecutor("control", "executor/v1", execute)}, clock
    )
    count = 32 if role["mode"] in {"seed-race", "race"} else 1
    tasks = [
        runner.schedule(job(job_definition_id="race-" + str(i)))
        if count > 1
        else runner.schedule(job())
        for i in range(count)
    ]
    before = ledger.output(tasks[0])
    tick = time.perf_counter()
    if role["mode"] not in {"seed", "seed-race"}:
        if role["mode"] == "race":
            for _ in range(64):
                if runner.run_one(role["worker"]) is None:
                    break
        else:
            runner.run_one(role["worker"], task_id=tasks[0])
    after = ledger.output(tasks[0])
    with ledger.engine.connect() as c:
        attempts = c.execute(text("SELECT count(*) FROM attempt")).scalar_one()
        outputs = c.execute(text("SELECT count(*) FROM effect")).scalar_one()
    result = {
        "job": "od13crash",
        "exit_code": 0,
        "counts": {},
        "role": role,
        "states": ledger.counts(),
        "attempts": attempts,
        "accepted_outputs": outputs,
        "output_before": before["output_id"] if before else None,
        "output_after": after["output_id"] if after else None,
        "executor_calls": len(calls),
        "seconds": time.perf_counter() - tick,
        "runtime": sys.version,
        "scope": "ANONYMOUS_NON_MARKET",
        "hardware_power_loss_tested": False,
    }
    Path("/work/job/result.json").write_text(json.dumps(result, indent=2))
    return 0


def performance(config):
    from test_od13_orchestration import job, setup

    out = Path("/work/job")
    # Per-process virtual-address budget; this worker uses no financial/native dataframe data.
    resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
    process_start = time.perf_counter()
    records = []
    scheduler = []
    for size in (1000, 10000, 100000, 1000000):
        for repetition in range(3):
            tick = time.perf_counter()
            hasher = hashlib.sha256()
            total = 0
            physical = 0
            for start in range(0, size, 1000):
                values = range(start, min(size, start + 1000))
                # Anonymous integers, no market fields, symbols, dates or synthetic prices.
                batch = b"".join((str(i) + ":ANONYMOUS_SCALAR\n").encode() for i in values)
                hasher.update(batch)
                physical += len(batch)
                total += sum(values)
            elapsed = time.perf_counter() - tick
            assert total == size * (size - 1) // 2
            records.append(
                {
                    "records": size,
                    "repetition": repetition,
                    "elapsed_seconds": elapsed,
                    "processing_records_per_second": size / elapsed,
                    "physical_bytes": physical,
                    "batch_size": 1000,
                    "partitions": 1,
                    "action_count": 0,
                    "workers": 1,
                    "query_shape": "STREAMED_INTEGER_CONTROL",
                    "cache_state": "GENERATED_STREAM_NO_STORED_INPUT",
                    "output_digest": hasher.hexdigest(),
                    "exact_control_sum": total,
                    "peak_rss_KiB": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                }
            )
    for size in (100, 1000, 10000):
        for repetition in range(3):
            root = out / f"scheduler-{size}-{repetition}"
            root.mkdir()
            ledger, clock, runner = setup(root)
            tick = time.perf_counter()
            tasks = []
            for offset in range(0, size, 1000):
                tasks.extend(
                    runner.schedule_batch(
                        replace(
                            job(),
                            job_definition_id="task-" + str(i),
                            instrument_partition="partition-" + str(i % 32),
                        )
                        for i in range(offset, min(size, offset + 1000))
                    )
                )
            planning = time.perf_counter() - tick
            sample = min(size, 100)
            claims = []
            completions = []
            for task in tasks[:sample]:
                tick = time.perf_counter()
                lease = ledger.claim("latency-worker", clock(), task_id=task)
                claims.append(time.perf_counter() - tick)
                from test_od13_orchestration import effect

                from omegadata.orchestration.executor import structural_verifier

                tick = time.perf_counter()
                ledger.commit_effect(lease, effect(), clock())
                ledger.complete(lease, clock(), structural_verifier)
                completions.append(time.perf_counter() - tick)
            # For size=100 all tasks already complete; measure retry on an isolated second ledger.
            retry_root = root / "retry"
            retry_root.mkdir()
            retry_db, retry_clock, retry_runner = setup(retry_root)
            retry_id = retry_runner.schedule(job())
            lease = retry_db.claim("retry-worker", retry_clock(), task_id=retry_id)
            tick = time.perf_counter()
            retry_db.fail(lease, "TRANSIENT_WORKER_FAILURE", retry_clock())
            retry_seconds = time.perf_counter() - tick
            tick = time.perf_counter()
            reopened = Ledger(root / "ledger.sqlite", disposable_root=root)
            counts = reopened.counts()
            restart = time.perf_counter() - tick
            ledger.backfill(
                "performance-plan",
                tuple(("session-" + str(i), t) for i, t in enumerate(tasks)),
                clock(),
            )
            tick = time.perf_counter()
            progress = ledger.backfill_progress("performance-plan")
            progress_latency = time.perf_counter() - tick
            assert sum(progress.values()) == size
            tick = time.perf_counter()
            with ThreadPoolExecutor(max_workers=2) as pool:
                accepted = list(
                    pool.map(
                        lambda i, current_runner=runner, current_tasks=tasks: (
                            current_runner.run_one("thread-" + str(i % 2), task_id=current_tasks[i])
                        ),
                        range(sample, min(size, sample + 100)),
                    )
                )
            concurrency_seconds = time.perf_counter() - tick
            db_bytes = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
            scheduler.append(
                {
                    "tasks_planned": size,
                    "repetition": repetition,
                    "planning_seconds": planning,
                    "planning_tasks_per_second": size / planning,
                    "claim_latency_p95_seconds": quantile(claims, 0.95),
                    "completion_latency_p95_seconds": quantile(completions, 0.95),
                    "latency_sample_tasks": sample,
                    "retry_scheduling_latency_seconds": retry_seconds,
                    "restart_recovery_duration_seconds": restart,
                    "backfill_progress_query_latency_seconds": progress_latency,
                    "concurrent_worker_count": 2,
                    "concurrent_completed_tasks": sum(v is not None for v in accepted),
                    "concurrent_worker_throughput": len(accepted) / concurrency_seconds
                    if accepted
                    else 0,
                    "database_bytes": db_bytes,
                    "peak_memory_KiB": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                    "output_digest": digest(sorted(ledger.counts().items())),
                    "state_counts_before_concurrent_sample": counts,
                    "action_count": 0,
                    "partitions": 32,
                    "cache_state": "NEW_DISPOSABLE_DATABASE_EACH_REPETITION",
                    "full_processing_of_all_planned_tasks_claimed": False,
                }
            )
            ledger.engine.dispose()
            reopened.engine.dispose()
            retry_db.engine.dispose()
    result = {
        "job": "od13perf",
        "exit_code": 0,
        "counts": {},
        "scope": "ANONYMOUS_NON_MARKET_ONLY",
        "authentic_B13_or_B14_acceptance": False,
        "records": records,
        "scheduler": scheduler,
        "total_seconds": time.perf_counter() - process_start,
        "runtime": sys.version,
        "OS": os.uname(),
        "cpu_core_count": os.cpu_count(),
        "dependencies": {
            n: importlib.metadata.version(n) for n in ("SQLAlchemy", "pytest", "pyarrow", "pandas")
        },
        "worker_limit": 2,
        "RAM_budget_bytes": 1024**3,
        "disk_budget_bytes": 512 * 1024**2,
        "peak_memory_KiB": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "stdout_stderr": "Structural processing and task planning measured separately",
    }
    total_bytes = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    assert total_bytes < 512 * 1024**2
    result["total_physical_bytes"] = total_bytes
    (out / "result.json").write_text(json.dumps(result, indent=2))
    return 0
