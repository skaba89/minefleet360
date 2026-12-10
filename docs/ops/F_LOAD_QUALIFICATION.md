# Performance acceptance

Status: NOT_RUN.

Use isolated candidate infrastructure, synthetic tenants and an immutable workload revision.
F01: measure baseline and concurrent read/write workloads, including GPS, IoT and business APIs.
F02: capture EXPLAIN (ANALYZE, BUFFERS) for slow read queries on representative data.
F03: verify bounded connection pools, rate limits, retries, duplicate writes and tenant isolation.
F04: collect p50/p95/p99 latency, throughput, error rate, CPU, memory, I/O and database locks.
Agree workload and thresholds before execution; report failures and actual measurements.
Never execute load testing against production without explicit authorization.
