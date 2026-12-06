# Bounded retries

Explicit transient worker/lock/temporary-dependency failures retry under max attempts, deterministic capped exponential delay, total deadline and attempt timeout. Jitter policy NONE is versioned. Rights/authority/calendar/integrity/financial/publication failures never become transient retries. Injected clocks keep unit tests sleep-free. Budgets persist across restart. A bounded acknowledgement-only recovery allowance preserves committed output and then waits for review instead of rerunning arbitrary side effects.

Evidence: [focused results](18_focused_test_results.json), [matrix](19_full_engineering_matrix.json), [source](source/), and [benchmark charter](../../../benchmarks/benchmark_charter.v1.md).
