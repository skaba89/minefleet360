"""Profil technique minier : approbation à quatre yeux, échéance et justificatif.

La matrice de reprise (MINEFLEET360_PROGRESS.md §4) demande de rattacher
l'approbation à la version : APPROVED reste une validation documentaire datée
(deux approbateurs distincts, bornée par effective_until), jamais une
autorisation opérationnelle. Le lecteur préfère la version APPROVED en cours de
validité et retombe sur la DRAFT la plus récente à l'expiration.
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0093"
down_revision = "0092"
branch_labels = None
depends_on = None

UPGRADE = r"""
ALTER TABLE mining_vehicle_profile
  DROP CONSTRAINT mining_vehicle_profile_status_check,
  ADD CONSTRAINT mining_vehicle_profile_status_check
    CHECK (status IN ('DRAFT', 'APPROVED'));
ALTER TABLE mining_vehicle_profile
  ADD COLUMN approved_by uuid REFERENCES user_account (user_account_id) ON DELETE RESTRICT,
  ADD COLUMN approved_by_secondary uuid REFERENCES user_account (user_account_id) ON DELETE RESTRICT,
  ADD COLUMN approved_at timestamptz,
  ADD COLUMN effective_until timestamptz,
  ADD COLUMN justification text
    CHECK (justification IS NULL OR char_length(btrim(justification)) BETWEEN 1 AND 500);
-- L'approbation écrit sur la ligne ingérée : le GRANT s'étend à UPDATE
-- (l'ingestion reste SELECT/INSERT ; le trigger tg_forbid_tenant_change est
-- re-posé par la fonction, il ne se déclenche que si tenant_id change).
SELECT app.apply_tenant_rls('mining_vehicle_profile', 'SELECT, INSERT, UPDATE');
-- APPROVED exige deux approbateurs distincts, un horodatage, un justificatif
-- borné et une échéance postérieure à l'approbation ; DRAFT peut porter une
-- première signature en attente de contre-signature.
ALTER TABLE mining_vehicle_profile
  ADD CONSTRAINT mining_vehicle_profile_approval_complete
    CHECK (
      status <> 'APPROVED'
      OR (approved_by IS NOT NULL
          AND approved_by_secondary IS NOT NULL
          AND approved_by <> approved_by_secondary
          AND approved_at IS NOT NULL
          AND justification IS NOT NULL
          AND (effective_until IS NULL OR effective_until > approved_at))
    );
"""

DOWNGRADE = r"""
ALTER TABLE mining_vehicle_profile
  DROP CONSTRAINT mining_vehicle_profile_approval_complete;
-- Le FORCE RLS s'applique aussi au propriétaire : le relâcher le temps du
-- remappage des statuts, sinon l'UPDATE ne voit aucune ligne et le CHECK
-- strict final échoue sur les profils APPROVED survivants.
ALTER TABLE mining_vehicle_profile NO FORCE ROW LEVEL SECURITY;
UPDATE mining_vehicle_profile SET status = 'DRAFT';
ALTER TABLE mining_vehicle_profile FORCE ROW LEVEL SECURITY;
ALTER TABLE mining_vehicle_profile
  DROP COLUMN justification,
  DROP COLUMN effective_until,
  DROP COLUMN approved_at,
  DROP COLUMN approved_by_secondary,
  DROP COLUMN approved_by,
  DROP CONSTRAINT mining_vehicle_profile_status_check,
  ADD CONSTRAINT mining_vehicle_profile_status_check CHECK (status = 'DRAFT');
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
