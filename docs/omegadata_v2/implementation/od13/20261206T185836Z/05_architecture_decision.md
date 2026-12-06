# Local-first architecture

Use existing Python/SQLAlchemy and disposable SQLite WAL, BEGIN IMMEDIATE claims, immutable records and bounded indexed queues. No Kafka, Redis, Airflow, Celery, ClickHouse or production DB is constructed. Measured 100/1000/10000 queues support this local engineering scope; anonymous scalar throughput is not pipeline capacity. Revisit distributed execution only after an authorized measured bottleneck. No additional production dependency adopted. Comparison-only wheel overlay leaves accepted runtime unchanged.

Evidence: [focused results](18_focused_test_results.json), [matrix](19_full_engineering_matrix.json), [source](source/), and [benchmark charter](../../../benchmarks/benchmark_charter.v1.md).
