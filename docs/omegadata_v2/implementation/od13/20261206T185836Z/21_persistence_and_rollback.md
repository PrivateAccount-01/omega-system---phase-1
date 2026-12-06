# Persistence and rollback

Only fresh owned disposable ledgers are created. WAL+synchronous FULL and transactional projections preserve tested process-crash outcomes; this is not hardware power-loss certification. Rollback of the delivered opt-in package means retaining the exact approved before-state and not selecting its executor registry. No original DB/config/data migration took place. Exact patch replay and all unchanged upstream hashes are verified in support/patch-replay.json. Preserve incident state; no credential deletion/history rewrite or original integration is part of rollback.

Evidence: [focused results](18_focused_test_results.json), [matrix](19_full_engineering_matrix.json), [source](source/), and [benchmark charter](../../../benchmarks/benchmark_charter.v1.md).
