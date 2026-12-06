# Immutable job contract

JobDefinition includes every requested definition, source, calendar, validity, knowledge, upstream, executor, retry/resource version and namespace field plus instrument partition. Canonical sorted JSON normalizes aware timestamps to UTC, prohibits binary float inputs, preserves Decimal strings and sorts unique upstream references. SHA256 defines semantic task identity; restarts preserve it. Epoch/attempt identities are separate. Changed input/calendar/source/cutoff yields new task, not overwritten history. Policy version reuse with different bodies refuses.

Evidence: [focused results](18_focused_test_results.json), [matrix](19_full_engineering_matrix.json), [source](source/), and [benchmark charter](../../../benchmarks/benchmark_charter.v1.md).
