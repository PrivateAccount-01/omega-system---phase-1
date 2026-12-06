# Task ledger and idempotency

Definition/operation/attempt/transition/effect/checkpoint/alert/review/backfill/release-observation records are append-only, with SQLite triggers preventing updates/deletes. Mutable task rows are projections only. Immutable definitions and operation mapping reject conflicting repeats. A completed state requires durable effect and independent verification. Failed attempts survive retry. Ownership markers reject unrelated existing databases before any write; filesystem containment and single-link checks reject unsafe targets.

Evidence: [focused results](18_focused_test_results.json), [matrix](19_full_engineering_matrix.json), [source](source/), and [benchmark charter](../../../benchmarks/benchmark_charter.v1.md).
