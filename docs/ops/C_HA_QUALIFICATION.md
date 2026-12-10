# High availability qualification

Status: NOT_RUN. No infrastructure change authorized.

C01: inventory PostgreSQL primary, replica, WAL retention, replication lag and fencing.
C02: qualify two application replicas behind a health-aware proxy; verify session and job semantics.
C03: rehearse controlled loss of primary and application node on isolated infrastructure.
C04: record last durable transaction, recovery time, data loss, restore and rollback evidence.
Stop if split brain, stale writes or tenant isolation failures occur.
Approve RPO/RTO with the customer before declaring PASS. Do not fail over production.
