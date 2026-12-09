# B40 — Qualification du prochain candidat de recette

This is a release checklist, not evidence that the deployment has happened.

- Freeze a green main commit and generate signed API and web images for that exact revision.
- Verify signatures, provenance, immutable digests and the candidate Alembic head.
- Record the actual running image revisions, database volume, schema and runtime mounts.
- Verify a fresh encrypted offsite backup and restore it in isolation.
- Rehearse the full upgrade to the exact candidate Alembic head (at least 0102 for this baseline) and verify tenant isolation.
- Verify the credential revocation ledger, restricted-role grants and authentication rejection on the restored isolated database.
- Confirm the running application rollback versions remain compatible with the upgraded schema; record their exact digests.
- Block apply if the baseline authenticated MFA business smoke fails. Resolve enrollment through authorized account recovery; never disable MFA.
- Exercise the business smoke using the protected staging credentials file, including MFA.
- Verify application rollback compatibility on the upgraded schema; do not downgrade a live database.
- Use the official staging release plan before explicit apply approval.
- Capture the real login UI, check authorized module navigation and verify health/ready.
- Keep production deployment separate from staging qualification.

Never print credentials or TOTP seeds. No automatic production promotion.

## Evidence required

Record the candidate commit, release workflow ID, both signed digests, backup identifier and age, isolated restore duration, schema before/after, RLS/FORCE checks, smoke result and rollback rehearsal. Mark missing evidence NOT_RUN, never PASS. The 0094 rehearsal does not qualify 0102 or later. Verify append-only review ledger privileges and RLS on the exact restored candidate.
