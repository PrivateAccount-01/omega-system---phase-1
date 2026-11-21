"""Anonymous OD12 structural workloads, not market histories or financial validation."""

from __future__ import annotations

import importlib
import json
import resource
import sys
import time
from decimal import Decimal
from pathlib import Path
from typing import Any


def run(config: dict[str, Any]) -> int:
    import od05x_isolated_runner as boundary

    proof = boundary.assert_boundary()
    tests = importlib.import_module("test_od12_consumer")
    out = Path("/work/job")
    out.mkdir(exist_ok=True)
    measurements = []
    for size in (10, 100, 1000):
        root = Path("/work/consumer-perf-" + str(size))
        root.mkdir()
        rows = tuple(
            tests.record(
                observation_id="bookkeeping-" + str(i),
                observation_revision_id="revision-" + str(i).zfill(4),
                source_record_identity="row-" + str(i),
                security_id="anonymous-security-" + str(i).zfill(4),
                listing_id=str(i).zfill(5),
                value=Decimal(i),
            )
            for i in range(size)
        )
        started = time.perf_counter()
        e = tests.build(root, rows)
        setup = time.perf_counter() - started
        io = {"calls": 0, "bytes": 0}
        original = e.readonly._read

        def counted(
            name: str, limit: int = 256000000, original: Any = original, io: dict[str, int] = io
        ) -> bytes:
            raw = original(name, limit)
            if not isinstance(raw, bytes):
                raise TypeError("EXPECTED_CAPTURED_BYTES")
            io["calls"] += 1
            io["bytes"] += len(raw)
            return raw

        e.readonly._read = counted

        def measured(operation: Any, io: dict[str, int] = io) -> tuple[Any, dict[str, Any]]:
            before = dict(io)
            tick = time.perf_counter()
            result = operation()
            elapsed = time.perf_counter() - tick
            return result, {
                "seconds": elapsed,
                "captured_store_read_calls": io["calls"] - before["calls"],
                "captured_store_bytes": io["bytes"] - before["bytes"],
            }

        release, resolve = measured(
            lambda e=e: e.client.get(
                "/v1/control/releases/" + e.release, params=e.access, headers=e.headers
            )
        )
        assert release.status_code == 200
        verification, verify = measured(lambda e=e: e.readonly.verify(e.version))
        assert verification["rows"] == size
        single, one = measured(lambda e=e: tests.get(e, {**e.query, "listing_ids": ["00000"]}))
        assert (
            single.status_code == 200
            and len(single.json()["records"]) == 1
            and single.json()["records"][0]["value"]["decimal"] == "0"
        )
        page, multi = measured(lambda e=e: tests.get(e, {**e.query, "page_size": 10}))
        assert page.status_code == 200
        data = page.json()
        assert [r["listing_id"] for r in data["records"]] == [
            str(i).zfill(5) for i in range(10)
        ] and not data["financial_eligible"]
        cursor = data["pagination"]["next_cursor"]
        pagination = None
        if cursor:
            second, pagination = measured(
                lambda e=e, cursor=cursor: tests.get(
                    e, {**e.query, "page_size": 10, "cursor": cursor}
                )
            )
            assert (
                second.status_code == 200 and second.json()["records"][0]["listing_id"] == "00010"
            )
        provenance, prov = measured(lambda e=e: tests.get(e, suffix="provenance"))
        assert provenance.status_code == 200
        tick = time.perf_counter()
        serialized = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
        serialization = time.perf_counter() - tick
        exported, export = measured(
            lambda e=e: tests.get(e, {**e.query, "format": "ARROW"}, "export")
        )
        assert exported.status_code == 200
        repeated, repeat = measured(lambda e=e: tests.get(e))
        assert (
            repeated.status_code == 200
            and repeated.json()["records"] == tests.get(e).json()["records"]
        )
        measurements.append(
            {
                "anonymous_records": size,
                "setup_seconds": setup,
                "release_resolution": resolve,
                "manifest_verification": verify,
                "single_record": one,
                "first_page": multi,
                "next_page": pagination,
                "provenance": prov,
                "serialization_seconds": serialization,
                "serialized_page_bytes": len(serialized),
                "Arrow_export": export,
                "export_bytes": len(exported.content),
                "repeat_request": repeat,
                "page_size": 10,
                "returned_rows": len(data["records"]),
                "total_eligible_rows": data["pagination"]["total_eligible_records"],
                "files_verified": data["provenance_summary"]["files_verified"],
                "files_scanned": data["provenance_summary"]["files_scanned"],
                "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            }
        )
        (out / ("openapi-" + str(size) + ".json")).write_text(
            json.dumps(e.app.openapi(), sort_keys=True)
        )
        e.client.close()
        e.releases.close()
        e.readonly.close()
        e.pub.close()
        e.store.close()
    # A real pinned OD08 structural membership snapshot, independently replayed.
    u = importlib.import_module("test_od08_universe")
    ident = importlib.import_module("test_od06_contracts")
    _, x, member, coverage, policy, calc = u.setup_case()
    root = Path("/work/universe-perf")
    root.mkdir()
    e = tests.build(
        root,
        (
            tests.record(
                trade_date=ident.D,
                session_date=ident.D,
                economic_valid_from=ident.D,
                known_from=ident.K,
                security_id="security-a",
                listing_id="listing-a",
            ),
        ),
        (x, policy),
    )
    snapshot = calc(x, ident.D, ident.K, policy, x.source_snapshot_id)
    query = {
        **e.query,
        "decision_known_at": ident.K.isoformat(),
        "universe_id": snapshot.universe_id,
        "universe_snapshot_id": snapshot.universe_snapshot_id,
        "membership_policy_version": snapshot.policy_version,
        "membership_knowledge_cutoff": ident.K.isoformat(),
        "identity_granularity": "SECURITY",
    }
    tick = time.perf_counter()
    answer = tests.get(e, query)
    universe_seconds = time.perf_counter() - tick
    assert answer.status_code == 200 and answer.json()["records"][0]["security_id"] == "security-a"
    result = {
        "job": "consumerperf",
        "exit_code": 0,
        "counts": {},
        "python": sys.version,
        "measurements": measurements,
        "universe_filter": {
            "members": 1,
            "seconds": universe_seconds,
            "snapshot": snapshot.universe_snapshot_id,
        },
        "boundary": proof,
        "authentic_financial_rows_verified": 0,
        "read_measurement_scope": "CanonicalStore descriptor reads; excludes SQLite/catalog/publication-manifest IO",
        "limits": {"maximum_rows": 100000, "maximum_files": 64},
        "limitations": [
            "Anonymous bookkeeping only; no exchange-scale throughput claim",
            "Full integrity verification retained for every request; no persistent authorization cache",
            "PIT keyset page response is deterministic; bounded dataset scope may be decoded again per page",
            "No network listener or production capability",
        ],
    }
    (out / "result.json").write_text(json.dumps(result, indent=2))
    return 0
