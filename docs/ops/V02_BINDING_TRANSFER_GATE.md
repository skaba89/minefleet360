# V02 — Association et transfert intersite

Status: NOT_RUN. No write activation.

Migration 0099 references the current site of the vehicle, sensor and tyre.
Closing a binding does not remove these foreign keys. A later site transfer
can therefore be rejected even when the binding is historical.

Before granting INSERT or UPDATE, choose and qualify a durable site-history
model that preserves attribution at measurement time. Do not remove tenant
foreign keys or weaken RLS to allow transfers.

Acceptance:
- Mount only registered, authorized equipment on a consistent site.
- Reject overlapping sensor, wheel position and tyre intervals (0101).
- Close atomically; preserve closed rows and audit actor/reason.
- Reconcile tyre mounting and dismounting with the existing tyre workflow.
- Test transfer after closure, foreign sites, concurrent writes and rollback.
- Keep writes disabled until the transfer policy and database tests pass.

No production change or approval is implied.
