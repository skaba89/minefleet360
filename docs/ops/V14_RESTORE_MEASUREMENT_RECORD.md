# V14 — Isolated restore measurement record

Status: NOT_RUN. Do not execute against production.

Record the exact candidate revision and signed image digests, backup identifier and creation timestamp, restore target isolation, start and completion times in UTC, measured backup age and recovery duration, schema before/after, row and integrity checks, tenant isolation, authenticated business smoke with MFA, rollback compatibility and operator approval.

A failed check blocks promotion. Never include credentials or backup encryption keys. Follow B40_CURRENT_RELEASE_GATES.md and use an isolated database and storage target. The measured duration is not a contractual RTO until approved.
