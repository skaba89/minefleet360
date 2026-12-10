# Isolated HA execution gate

Status: NOT_RUN. No production changes.

Provision separate primary and standby volumes, unique credentials and restricted replication networking. Verify streaming replication and replay lag with a synthetic transaction. Fence the original primary before promotion. Verify read/write recovery and tenant isolation. Exercise application replica readiness and session continuity behind a private proxy. Record candidate digests, actual RPO/RTO, rollback and measured failures. Do not claim HA until both database and application failure scenarios pass.
