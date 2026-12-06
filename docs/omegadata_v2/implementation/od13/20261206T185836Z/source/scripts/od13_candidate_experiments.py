"""Opt-in comparison tools only; not imported by production or normal regression jobs."""

import hashlib
import inspect
import json
import os
import resource
import sys
import textwrap
import time
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path


def run(config):
    os.environ["POLARS_MAX_THREADS"] = "2"
    os.environ["HYPOTHESIS_STORAGE_DIRECTORY"] = "/work/job/hypothesis"
    import duckdb
    import pandas as pd
    import polars as pl
    import pyarrow as pa
    import pyarrow.compute as pc
    from hypothesis import given, settings
    from hypothesis import strategies as st
    from test_od13_orchestration import D, K, control_calendar, job, setup

    from omegadata.adjustments.contracts import Policy, Reference, Rights
    from omegadata.adjustments.factors import factor
    from omegadata.orchestration.contracts import OrchestrationError
    from omegadata.orchestration.repository import Ledger
    from omegadata.session_calendar import VerifiedCalendar

    pa.set_cpu_count(2)
    pa.set_io_thread_count(2)
    examples = {"exact_rights": 0, "knowledge_time": 0}

    @settings(max_examples=100, derandomize=True, database=None, deadline=None)
    @given(st.integers(1, 1000), st.integers(1, 1000), st.integers(0, 1000))
    def exact_rights(old, new, subscription):
        p = Rights(
            Decimal(old),
            Decimal(new),
            Decimal(subscription),
            Reference(Decimal(100), D, K, "ANONYMOUS_MATH", "CONTROL"),
            "CONTROL",
            True,
        )
        answer = factor("RIGHTS", p, Policy("PRICE_RETURN"))
        expected = Fraction(old * 100 + new * subscription, (old + new) * 100)
        assert answer.status == "CALCULATED"
        assert Fraction(answer.numerator) / Fraction(answer.denominator) == expected
        examples["exact_rights"] += 1

    @settings(max_examples=100, derandomize=True, database=None, deadline=None)
    @given(st.integers(-10000, 10000))
    def knowledge_time(offset):
        cal = control_calendar()
        claim = replace(cal.claims[0], known_from=K + timedelta(seconds=offset))
        status = replace(cal, claims=(claim,)).query("CONTROL-X", D, K, "CANARY_ONLY").status
        assert (status == "AUTHORITATIVE_SESSION") == (offset <= 0)
        examples["knowledge_time"] += 1

    exact_rights()
    knowledge_time()
    # Pure anonymous mathematical probe of the retained legacy helper. No DB,
    # operational orchestrator, source file or authentic observation is constructed.
    from types import SimpleNamespace

    from omegadata.domain import CorporateActionType
    from omegadata.track_b.adjustment_engine import PriceAdjustmentEngine

    action = SimpleNamespace(
        action_type=CorporateActionType.RIGHTS,
        parameters={
            "rights_ratio_denominator": "4",
            "rights_ratio_numerator": "1",
            "issue_price": "50",
        },
        ex_date=D,
        confidence=SimpleNamespace(value="UNVERIFIED"),
        source_preference=SimpleNamespace(value="ANONYMOUS_CONTROL"),
    )
    legacy = PriceAdjustmentEngine()
    missing_previous = legacy._compute_factor(
        action, {D - timedelta(days=3): SimpleNamespace(close_price=Decimal(100))}
    )
    assert missing_previous is None
    action.ex_date = D + timedelta(days=1)
    action.parameters["issue_price"] = None
    fallback = legacy._compute_factor(action, {D: SimpleNamespace(close_price=Decimal(100))})
    assert (
        fallback.price_factor == Decimal(".8")
        and fallback.metadata["subscription_price_fallback_zero"] is True
    )
    legacy_defects = {
        "scope": "ANONYMOUS_MATH_NOT_MARKET_HISTORY",
        "Monday_prior_verified_session_not_found": True,
        "missing_issue_price_zero_fallback": True,
        "legacy_route_permitted_by_OD13": False,
        "legacy_source_modified": False,
        "production_integration": "BLOCKED_LEGACY_RETIREMENT_OR_SEPARATE_REMEDIATION_REQUIRED",
    }
    mutants = []

    def mutant(function, old, new):
        source = textwrap.dedent(inspect.getsource(function))
        assert old in source
        namespace = dict(function.__globals__)
        exec(compile(source.replace(old, new), "<CONTROL_MUTANT>", "exec"), namespace)
        return namespace[function.__name__]

    p = Rights(
        Decimal(4),
        Decimal(1),
        Decimal(50),
        Reference(Decimal(100), D, K, "ANONYMOUS_MATH", "CONTROL"),
        "CONTROL",
        True,
    )
    bad = mutant(factor, "old * prior + new * issue", "old * prior - new * issue")
    mutants.append(
        {
            "mutation": "rights numerator sign",
            "killed": bad("RIGHTS", p, Policy("PRICE_RETURN")).price_factor != Decimal(".9"),
        }
    )
    bad = mutant(VerifiedCalendar.query, "c.known_from <= known_at", "True")
    cal = control_calendar()
    cal = replace(cal, claims=(replace(cal.claims[0], known_from=K + timedelta(days=1)),))
    mutants.append(
        {
            "mutation": "future calendar claim filter removed",
            "killed": bad(cal, "CONTROL-X", D, K, "CANARY_ONLY").status != "COVERAGE_UNKNOWN",
        }
    )
    root = Path("/work/job/fence-control")
    root.mkdir()
    ledger, clock, runner = setup(root)
    task = runner.schedule(job())
    lease = ledger.claim("worker", clock(), task_id=task)
    clock.advance(61)
    try:
        with ledger.transaction() as c:
            ledger._fence(c, lease, clock())
        raise AssertionError("Original fence did not reject")
    except OrchestrationError:
        pass
    bad = mutant(Ledger._fence, 'row["expires"] <= at.timestamp()', "False")
    with ledger.transaction() as c:
        accepted = bad(ledger, c, lease, clock())
    mutants.append({"mutation": "expired lease condition removed", "killed": accepted is not None})
    assert all(m["killed"] for m in mutants)
    timings = []
    connection = duckdb.connect(
        ":memory:",
        config={
            "threads": "2",
            "memory_limit": "256MB",
            "autoload_known_extensions": "false",
            "autoinstall_known_extensions": "false",
        },
    )
    for size in (1000, 10000, 100000, 1000000):
        indices = list(range(size))
        table = pa.table(
            {
                "control_id": pa.array(indices, pa.int64()),
                "control_value": pa.array(
                    [Decimal(i).scaleb(-4) for i in indices], pa.decimal128(20, 4)
                ),
            }
        )
        connection.register("anonymous_control", table)
        frame = pl.from_arrow(table)
        pandas_frame = table.to_pandas()
        cutoff = max(0, size - 1000)
        expected = Decimal(sum(range(cutoff, size))).scaleb(-4)
        answers = []
        for repetition in range(3):
            for engine in ("arrow", "duckdb", "polars", "pandas_decimal"):
                tick = time.perf_counter()
                if engine == "arrow":
                    result = table.filter(pc.greater_equal(table["control_id"], cutoff))[
                        "control_value"
                    ].to_pylist()
                    value = sum(result, Decimal(0))
                elif engine == "duckdb":
                    value = connection.execute(
                        "SELECT sum(control_value) FROM anonymous_control WHERE control_id>=?",
                        [cutoff],
                    ).fetchall()[0][0]
                elif engine == "polars":
                    value = (
                        frame.filter(pl.col("control_id") >= cutoff)
                        .select(pl.col("control_value").sum())
                        .item()
                    )
                else:
                    value = pandas_frame.loc[
                        pandas_frame["control_id"] >= cutoff, "control_value"
                    ].sum()
                elapsed = time.perf_counter() - tick
                assert type(value) is Decimal and value == expected, (
                    engine,
                    str(value),
                    str(expected),
                )
                answers.append(str(value))
                timings.append(
                    {
                        "engine": engine,
                        "records": size,
                        "repetition": repetition,
                        "query_shape": "sum exact Decimal control_value where control_id>=size-1000",
                        "elapsed_seconds": elapsed,
                        "workers": 2 if engine in {"arrow", "duckdb", "polars"} else 1,
                        "cache_state": "IN_MEMORY_REGISTERED_TABLE",
                        "output_digest": hashlib.sha256(str(value).encode()).hexdigest(),
                        "peak_memory_KiB": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                        "action_count": 0,
                        "partitions": 1,
                        "physical_input_bytes": table.nbytes,
                    }
                )
        assert len(set(answers)) == 1
        connection.unregister("anonymous_control")
    connection.close()
    value = {
        "job": "od13candidate",
        "exit_code": 0,
        "counts": {},
        "scope": "ANONYMOUS_NON_MARKET_NUMERICAL_CONTROLS",
        "hypothesis_examples": examples,
        "mutation_testing": mutants,
        "legacy_rights_defects_reproduced": legacy_defects,
        "mutmut": "NOT_INSTALLED; three explicit source mutants actually executed instead",
        "timings": timings,
        "versions": {
            "duckdb": duckdb.__version__,
            "polars": pl.__version__,
            "pandas": pd.__version__,
            "pyarrow": pa.__version__,
        },
        "runtime": sys.version,
        "OS": os.uname(),
        "peak_memory_KiB": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "production_adoption": False,
        "authentic_cases": 0,
        "financial_oracle_validated": False,
    }
    assert value["peak_memory_KiB"] < 1024**2
    Path("/work/job/result.json").write_text(json.dumps(value, indent=2))
    return 0
