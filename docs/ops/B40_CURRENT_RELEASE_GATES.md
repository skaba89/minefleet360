# B40 — Qualification du prochain candidat de recette

This is a release checklist, not evidence that the deployment has happened.

- Freeze a green main commit and generate signed API and web images for that exact revision.
- Verify signatures, provenance, immutable digests and the candidate Alembic head.
- Record the actual running image revisions, database volume, schema and runtime mounts.
- Verify a fresh encrypted offsite backup and restore it in isolation.
- Rehearse the full upgrade through migration 0095 and verify tenant isolation.
- Exercise the business smoke using the protected staging credentials file, including MFA.
- Verify application rollback compatibility on the upgraded schema; do not downgrade a live database.
- Use the official staging release plan before explicit apply approval.
- Capture the real login UI, check authorized module navigation and verify health/ready.
- Keep production deployment separate from staging qualification.

Never print credentials or TOTP seeds. No automatic production promotion.
