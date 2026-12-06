# V14 / V15 — Pilot acceptance evidence

All entries start NOT_RUN. This document does not authorize deployment or assert a successful test.

| Gate | Required evidence | Status |
|---|---|---|
| Candidate | Exact main SHA, signed API/web digests, green post-merge workflows | NOT_RUN |
| Restore | Encrypted offsite backup ID, age, isolated restore duration, schema, RLS/FORCE checks | NOT_RUN |
| MFA | Authorized demo login and business smoke, without exposing credentials | NOT_RUN |
| GPS | Consent, physical device, position accuracy, loss of network and stopped sharing | NOT_RUN |
| IoT | Manufacturer and firmware, physical measurements, replay and revocation tests | NOT_RUN |
| Load | Representative workload, p95/p99, error rate and resource consumption | NOT_RUN |
| Commercial | Approved offer, quotas, support terms, pilot scope and acceptance signature | NOT_RUN |

Use the existing B40 release gates and Enterprise commercial acceptance checklist as authoritative criteria. No production changes, no automatic promotion. Record evidence identifiers and explicit approval before a pilot.
