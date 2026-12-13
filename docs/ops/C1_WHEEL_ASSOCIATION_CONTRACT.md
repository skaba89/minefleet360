# C1 — Wheel association and alert acceptance contract

Status: PROPOSED. The association part is implemented and tested in development only (P04-B, see V02_BINDING_TRANSFER_GATE.md). Everything else is NOT_RUN.

Associate a sensor with a vehicle wheel position and, where present, its mounted tyre using effective-dated records. Tenant and site must be resolved from authenticated records, never accepted as authority from client payload. Reject overlaps for a sensor and for a wheel position; close the preceding association atomically; preserve historical attribution when tyres move. Use composite foreign keys, RLS FORCE and restricted database role tests. Simulated sources must never be treated as physical safety evidence.

Alert rules require approved manufacturer limits per tyre/vehicle configuration, explicit units, hysteresis, stale/missing data treatment, deduplication, acknowledgement and audit. No universal thresholds or automatic immobilisation. Historical measurements are not a mechanical safety assessment.

Predictive maintenance remains research until representative labelled failures, time-separated evaluation, false alarm and missed failure rates, and human review are documented. Do not market a predictive model before qualification.

Acceptance: concurrent association attempts, cross-tenant/site denials, reassignment at time boundary, historical attribution, missing data, replay, revoked equipment, simulated provenance and browser workflow. Field acceptance: all NOT_RUN.
