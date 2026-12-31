"""D4-B (décisions du 31-12-2026) : événement de mission `REOPENED`.

Le régulateur peut rouvrir une mission terminée, motif obligatoire, jusqu'à 72 h après sa dernière fin (F3,
réglage `mission_reopen_window`), pour faire ressaisir une étape refusée par le serveur. Seule la contrainte
des types d'événement (`ck_me_type`, 0012) change : aucune table, aucune donnée modifiée ; le journal
`mission_event` reste en ajout seul.

Retour : la liste de 0012 est remise en `NOT VALID` : les événements `REOPENED` déjà écrits restent (le journal
est en ajout seul, on ne l'efface pas pour revenir en arrière), mais le code d'avant ne peut plus en écrire.

Revision ID: 0124
Revises: 0123
"""

from app.core.migration_tools import run_sql

revision = "0124"
down_revision = "0123"
branch_labels = None
depends_on = None

UPGRADE = r"""
ALTER TABLE mission_event DROP CONSTRAINT ck_me_type;
ALTER TABLE mission_event ADD CONSTRAINT ck_me_type CHECK (event_type IN (
  'CREATED','DEPARTED','ARRIVED_LOADING','LOADED','ARRIVED_UNLOADING','UNLOADED','COMPLETED','SUSPENDED',
  'RESUMED','REASSIGNED','CANCELLED','REOPENED'));
"""

DOWNGRADE = r"""
ALTER TABLE mission_event DROP CONSTRAINT ck_me_type;
ALTER TABLE mission_event ADD CONSTRAINT ck_me_type CHECK (event_type IN (
  'CREATED','DEPARTED','ARRIVED_LOADING','LOADED','ARRIVED_UNLOADING','UNLOADED','COMPLETED','SUSPENDED',
  'RESUMED','REASSIGNED','CANCELLED')) NOT VALID;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    run_sql(DOWNGRADE)
