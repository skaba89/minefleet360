# B44 — Qualification de la persistance Smart Wheel Safety

Status: acceptance criteria, not implementation or deployment evidence.

## Database acceptance

- Inspect the actual Alembic head and existing registry constraints before adding a revision.
- Preserve a single migration head and existing upgrade paths.
- Bind every event to server-resolved tenant, site and sensor identities using composite foreign keys.
- Enforce uniqueness of tenant, sensor and external event ID in PostgreSQL.
- Retain the canonical digest and validated values, with UTC timestamps.
- Enforce RLS and FORCE RLS; deny access without tenant context.
- Verify that application roles cannot bypass the policies.

## Transactional acceptance

- Concurrent identical events produce exactly one stored row.
- A divergent digest for the same identity returns a conflict without overwriting the first event.
- A different tenant cannot read, modify or replay another tenant's events.
- Disabled sensors and gateways cannot ingest measurements.
- Authentication and entitlement checks precede writes.
- A failed transaction leaves no partial event or alert.

## Release gate

Require isolated PostgreSQL integration tests, migration and restoration evidence, and a signed candidate image before staging approval. Simulated events must remain distinguishable from physical measurements. Do not claim physical integration without hardware evidence.
