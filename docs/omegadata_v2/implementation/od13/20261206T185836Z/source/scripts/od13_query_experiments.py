"""Arrow and canonical bounded scalar profiling; no authentic financial observations."""

import hashlib
import importlib.metadata
import json
import os
import resource
import sys
import time
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq


def run(config):
    from test_od10_canonical_storage import commit, database, query, record

    out = Path("/work/job")
    results = []
    canonical = []
    start = time.perf_counter()
    for size in (1000, 10000, 100000, 1000000):
        root = out / ("anonymous-" + str(size))
        root.mkdir()
        write_start = time.perf_counter()
        for partition in range(32):
            directory = root / ("partition=" + str(partition))
            directory.mkdir()
            indices = list(range(partition, size, 32))
            table = pa.table(
                {
                    "control_id": pa.array(indices, type=pa.int64()),
                    "control_value": pa.array(
                        [Decimal(i).scaleb(-4) for i in indices], type=pa.decimal128(20, 4)
                    ),
                }
            )
            pq.write_table(table, directory / "control.parquet", row_group_size=10000)
        write_seconds = time.perf_counter() - write_start
        dataset = ds.dataset(root, format="parquet", partitioning="hive")
        cutoff = max(0, size - 1000)
        predicate = (ds.field("partition") == 0) & (ds.field("control_id") >= cutoff)
        fragments = list(dataset.get_fragments(filter=predicate))
        total_fragments = len(list(dataset.get_fragments()))
        rowgroups = sum(pq.ParquetFile(p).metadata.num_row_groups for p in root.rglob("*.parquet"))
        selected_groups = sum(
            len(list(f.split_by_row_group(filter=ds.field("control_id") >= cutoff)))
            for f in fragments
        )
        for repetition in range(3):
            tick = time.perf_counter()
            count = 0
            total = Decimal(0)
            hasher = hashlib.sha256()
            for batch in dataset.scanner(
                columns=["control_id", "control_value"],
                filter=predicate,
                batch_size=1000,
                use_threads=False,
            ).to_batches():
                assert batch.num_rows <= 1000
                ids = batch.column(0).to_pylist()
                values = batch.column(1).to_pylist()
                assert all(type(v) is Decimal for v in values)
                count += len(ids)
                total += sum(values)
                for i, v in zip(ids, values, strict=True):
                    hasher.update((str(i) + ":" + str(v) + "\n").encode())
            elapsed = time.perf_counter() - tick
            expected = [i for i in range(cutoff, size) if i % 32 == 0]
            assert count == len(expected) and total == Decimal(sum(expected)).scaleb(-4)
            results.append(
                {
                    "dataset_records": size,
                    "repetition": repetition,
                    "query_shape": "partition=0 AND control_id>=size-1000; project control_id,control_value",
                    "cache_state": "OS_CACHE_UNCONTROLLED_FIRST_QUERY"
                    if repetition == 0
                    else "WARM_REPEAT",
                    "elapsed_seconds": elapsed,
                    "records_returned": count,
                    "physical_bytes": sum(p.stat().st_size for p in root.rglob("*.parquet")),
                    "partitions": 32,
                    "fragments_total": total_fragments,
                    "fragments_selected": len(fragments),
                    "row_groups_total": rowgroups,
                    "row_groups_selected": selected_groups,
                    "peak_memory_KiB": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                    "output_digest": hasher.hexdigest(),
                    "write_seconds": write_seconds,
                    "exact_decimal_sum": str(total),
                    "file_IO_bytes": "NOT_MEASURED: fragment/row-group selection is not physical device IO",
                }
            )
    for size in (1000, 10000):
        root = out / ("canonical-" + str(size))
        root.mkdir()
        store = database(root)
        # Existing exact canonical schema, immutable commit and all integrity checks.
        rows = tuple(
            replace(
                record(),
                observation_id="anonymous-" + str(i),
                observation_revision_id="revision-" + str(i),
                source_record_identity="control-" + str(i),
                source_row_ordinal=i + 1,
                value=Decimal(i).scaleb(-4),
            )
            for i in range(size)
        )
        tick = time.perf_counter()
        version = commit(store, rows=rows)
        write = time.perf_counter() - tick
        for repetition in range(3):
            tick = time.perf_counter()
            result = query(store, version, maximum_rows=size)
            elapsed = time.perf_counter() - tick
            assert len(result.rows) == size
            canonical.append(
                {
                    "records": size,
                    "repetition": repetition,
                    "query_shape": "full exact canonical audit snapshot, not equivalent to narrow Arrow projection",
                    "elapsed_seconds": elapsed,
                    "write_seconds": write,
                    "files_scanned": result.files_scanned,
                    "files_verified": result.files_verified,
                    "cache_state": "UNCONTROLLED_FIRST_QUERY" if repetition == 0 else "WARM_REPEAT",
                    "output_digest": hashlib.sha256(
                        str(tuple(r["value"] for r in result.rows)).encode()
                    ).hexdigest(),
                    "peak_memory_KiB": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                }
            )
        store.engine.dispose() if hasattr(store, "engine") else None
    value = {
        "job": "od13query",
        "exit_code": 0,
        "counts": {},
        "scope": "ANONYMOUS_NON_MARKET",
        "Arrow_dataset": results,
        "canonical_integrity_scan": canonical,
        "comparison_limitation": "Different query shapes reported explicitly; no cross-engine speedup or B14 acceptance claimed",
        "duckdb": "NOT_INSTALLED; no measurement claimed",
        "polars": "NOT_INSTALLED; no measurement claimed",
        "runtime": sys.version,
        "platform": os.uname(),
        "versions": {n: importlib.metadata.version(n) for n in ("pyarrow", "pandas", "SQLAlchemy")},
        "seconds": time.perf_counter() - start,
        "peak_memory_KiB": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "authentic_rows": 0,
        "action_count": 0,
        "worker_count": 1,
        "concurrency": 1,
        "physical_bytes": sum(p.stat().st_size for p in out.rglob("*") if p.is_file()),
    }
    assert value["physical_bytes"] < 512 * 1024**2 and value["peak_memory_KiB"] < 1024**2
    (out / "result.json").write_text(json.dumps(value, indent=2))
    return 0
