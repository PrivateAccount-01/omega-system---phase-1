# Lease and fencing

Transactional claims cap active workers, increment fencing epoch and record worker/lease/attempt/acquisition/expiry. Heartbeat evidence cannot extend past the attempt timeout. Both effect commit and completion acknowledgement check current ownership/epoch/expiry inside a transaction. Expired workers are recoverable; stale completion refuses even when bytes match. Externally unfenceable side effects are outside the allowed executor contract; no operational stage is auto-constructed from a graph label.

Evidence: [focused results](18_focused_test_results.json), [matrix](19_full_engineering_matrix.json), [source](source/), and [benchmark charter](../../../benchmarks/benchmark_charter.v1.md).
