# C1 release evidence — schema 0100 or later

Status: NOT_RUN. This is a gate, not a deployment report.

- Exact candidate SHA, CI run IDs, signed API/web digests.
- Isolated encrypted backup restore; record schema, RPO and RTO.
- Verify migrations 0098–0100, FORCE RLS, restricted application role and cross-site denial.
- Verify active and historical binding conflicts before granting writes.
- Verify measurement replay, event uniqueness and physical/simulated separation.
- Run the actual browser history test with an authorized simulated sensor and nonempty measurement history.
- Record hardware model, firmware, approved thresholds and field acceptance separately.
- Exercise rollback compatibility without downgrading the live database.
- No production promotion, no safety certification and no automatic immobilization.

Every item remains NOT_RUN until evidence for the exact candidate is attached.
