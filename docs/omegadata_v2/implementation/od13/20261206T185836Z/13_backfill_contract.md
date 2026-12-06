# Backfill accounting

Immutable bounded plan/session mappings account for every requested structural session. Append-only progress states distinguish planned, waiting, blocked, retry, failed and technically complete. Technical completion requires the task COMPLETED; missing files never imply an empty successful session. FINANCIALLY_ACCEPTED is refused in this phase. Restart and partial progress are tested. Corrections change semantic task identities and retain old immutable effects/versions. No authentic historical backfill was executed.

Evidence: [focused results](18_focused_test_results.json), [matrix](19_full_engineering_matrix.json), [source](source/), and [benchmark charter](../../../benchmarks/benchmark_charter.v1.md).
