# Exact dependency graph

References pin upstream task, output, manifest, schema, cutoff and acceptance class. The bounded iterative graph validator rejects cycles/missing nodes. Runner rechecks actual durable output, exact schema/digest, parent cutoff and current rights before downstream work; SUCCESS text alone is insufficient. Future-requested knowledge blocks scheduling. OD10 acknowledgements additionally check verified actual known_from values and full validity window; out-of-scope/future data refuses. No cached authorization or artifact integrity inheritance exists.

Evidence: [focused results](18_focused_test_results.json), [matrix](19_full_engineering_matrix.json), [source](source/), and [benchmark charter](../../../benchmarks/benchmark_charter.v1.md).
