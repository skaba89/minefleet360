# B44 — Machine authentication and ingestion acceptance

Status: proposed security contract; no credential provisioning or exposed ingestion endpoint.

- Authenticate each gateway individually using a revocable credential over TLS.
- Resolve tenant and gateway from the authenticated credential, never from request scope.
- Resolve the sensor using its external identifier within the authenticated gateway.
- Reject inactive gateways, sensors, sites, tenants and missing ingestion entitlement.
- Keep physical and simulated provenance server-owned and distinct.
- Store only credential verifiers; never log raw credentials or payload secrets.
- Support rotation, revocation, rate limits and auditable credential lifecycle.
- Establish transaction-local tenant context before accessing protected measurements.
- Enforce the migration 0095 unique event key; concurrent identical submissions must not create duplicates.
- Preserve the original measurement on conflicting replay; return a bounded error without leaking another tenant's data.
- Reject cross-gateway and cross-tenant sensor references.
- Test missing, invalid, expired and revoked credentials and concurrent replay against isolated PostgreSQL.

No production activation until these controls and physical hardware interoperability are verified.
