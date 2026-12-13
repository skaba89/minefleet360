"""Réaffectation tracée et justification structurée de clôture (P01-B).

Modèle retenu, toujours append-only (aucune ligne existante n'est réécrite) :
- nouvelle action `REASSIGNED`, répétable : chaque ligne désigne par `assignment_decision_id`
  l'affectation qu'elle remplace (ASSIGNED ou REASSIGNED précédente) ;
- `ACKNOWLEDGED` désigne l'affectation prise en compte : une prise en compte par affectation ;
- l'index unique (tenant, assignment_decision_id, action) impose une chaîne linéaire : une
  affectation n'est remplacée et prise en compte qu'une seule fois, même en cas de course ;
- `RESOLVED` porte un `resolution_code` d'une liste fermée.

Contraintes ajoutées NOT VALID puis validées, sauf `ck_iot_review_decision_resolution_required`,
volontairement laissée NOT VALID : elle s'applique à toute nouvelle clôture, mais une clôture
antérieure à 0106 (sans code) reste conservée telle quelle plutôt que réécrite.

L'unicité (tenant, mesure, anomalie, action) de 0104 est remplacée par des index uniques partiels
créés AVANT la suppression de l'ancienne contrainte : QUALIFIED, ASSIGNED et RESOLVED restent
uniques par anomalie à tout instant.

Downgrade : refusé hors local/test/ci dès qu'une réaffectation, une prise en compte liée ou un code
de clôture existe (ce serait détruire des décisions métier). En local/test/ci, ces lignes sont purgées.

Revision ID: 0106
Revises: 0105
"""

from sqlalchemy import text

from alembic import op
from app.core.config import get_settings
from app.core.migration_tools import run_sql

revision = "0106"
down_revision = "0105"
branch_labels = None
depends_on = None

RESOLUTION_CODES = (
    "PRESSURE_CORRECTED",
    "TYRE_REPLACED",
    "WHEEL_RETIGHTENED",
    "SENSOR_FAULT_CONFIRMED",
    "FALSE_ALARM_VERIFIED",
    "REFERRED_TO_MAINTENANCE",
)
_CODES_SQL = ", ".join(f"'{code}'" for code in RESOLUTION_CODES)

UPGRADE = rf"""
ALTER TABLE iot_wheel_review_decision
  ADD COLUMN assignment_decision_id uuid,
  ADD COLUMN resolution_code text;
ALTER TABLE iot_wheel_review_decision
  ADD CONSTRAINT uq_iot_review_decision_event_decision
    UNIQUE (tenant_id, measurement_id, review_code, decision_id);
ALTER TABLE iot_wheel_review_decision
  ADD CONSTRAINT ck_iot_review_decision_action_0106 CHECK (
    action IN ('QUALIFIED', 'ASSIGNED', 'REASSIGNED', 'ACKNOWLEDGED', 'RESOLVED')
  ) NOT VALID,
  ADD CONSTRAINT ck_iot_review_decision_assignee_0106 CHECK (
    (action IN ('ASSIGNED', 'REASSIGNED')) = (assignee_user_id IS NOT NULL)
  ) NOT VALID,
  ADD CONSTRAINT ck_iot_review_decision_assignment CHECK (
    CASE action
      WHEN 'REASSIGNED' THEN assignment_decision_id IS NOT NULL AND assignment_decision_id <> decision_id
      WHEN 'ACKNOWLEDGED' THEN assignment_decision_id IS DISTINCT FROM decision_id
      ELSE assignment_decision_id IS NULL
    END
  ) NOT VALID,
  ADD CONSTRAINT ck_iot_review_decision_resolution_code CHECK (
    resolution_code IS NULL OR (action = 'RESOLVED' AND resolution_code IN ({_CODES_SQL}))
  ) NOT VALID,
  ADD CONSTRAINT ck_iot_review_decision_resolution_required CHECK (
    action <> 'RESOLVED' OR resolution_code IS NOT NULL
  ) NOT VALID,
  ADD CONSTRAINT fk_iot_review_decision__assignment
    FOREIGN KEY (tenant_id, measurement_id, review_code, assignment_decision_id)
    REFERENCES iot_wheel_review_decision (tenant_id, measurement_id, review_code, decision_id)
    ON DELETE RESTRICT NOT VALID;
ALTER TABLE iot_wheel_review_decision VALIDATE CONSTRAINT ck_iot_review_decision_action_0106;
ALTER TABLE iot_wheel_review_decision VALIDATE CONSTRAINT ck_iot_review_decision_assignee_0106;
ALTER TABLE iot_wheel_review_decision VALIDATE CONSTRAINT ck_iot_review_decision_assignment;
ALTER TABLE iot_wheel_review_decision VALIDATE CONSTRAINT ck_iot_review_decision_resolution_code;
ALTER TABLE iot_wheel_review_decision VALIDATE CONSTRAINT fk_iot_review_decision__assignment;
ALTER TABLE iot_wheel_review_decision
  DROP CONSTRAINT iot_wheel_review_decision_action_check,
  DROP CONSTRAINT ck_iot_review_decision_assignee;
ALTER TABLE iot_wheel_review_decision
  RENAME CONSTRAINT ck_iot_review_decision_action_0106 TO ck_iot_review_decision_action;
ALTER TABLE iot_wheel_review_decision
  RENAME CONSTRAINT ck_iot_review_decision_assignee_0106 TO ck_iot_review_decision_assignee;
CREATE UNIQUE INDEX uq_iot_review_decision_single_action
  ON iot_wheel_review_decision (tenant_id, measurement_id, review_code, action)
  WHERE action IN ('QUALIFIED', 'ASSIGNED', 'RESOLVED');
CREATE UNIQUE INDEX uq_iot_review_decision_legacy_ack
  ON iot_wheel_review_decision (tenant_id, measurement_id, review_code)
  WHERE action = 'ACKNOWLEDGED' AND assignment_decision_id IS NULL;
CREATE UNIQUE INDEX uq_iot_review_decision_assignment_step
  ON iot_wheel_review_decision (tenant_id, assignment_decision_id, action)
  WHERE assignment_decision_id IS NOT NULL;
ALTER TABLE iot_wheel_review_decision DROP CONSTRAINT uq_iot_review_decision_action;
"""

# Lignes que l'ancien schéma ne sait pas représenter : décisions métier propres à 0106.
NEW_MODEL_ROWS = r"""
SELECT count(*) FROM iot_wheel_review_decision
WHERE action = 'REASSIGNED' OR assignment_decision_id IS NOT NULL OR resolution_code IS NOT NULL
"""

# Uniquement en local/test/ci : le trigger append-only est suspendu le temps de la purge.
# Le relâchement de FORCE RLS est répété ici pour que le script reste correct isolément
# (garde-fou tests/test_migration_rls_dml.py).
PURGE = r"""
ALTER TABLE iot_wheel_review_decision NO FORCE ROW LEVEL SECURITY;
ALTER TABLE iot_wheel_review_decision DROP CONSTRAINT fk_iot_review_decision__assignment;
ALTER TABLE iot_wheel_review_decision DISABLE TRIGGER tg_iot_review_decision_immutable;
DELETE FROM iot_wheel_review_decision d
WHERE d.action = 'REASSIGNED'
   OR (d.action = 'ACKNOWLEDGED' AND d.assignment_decision_id IS NOT NULL AND EXISTS (
     SELECT 1 FROM iot_wheel_review_decision a
     WHERE a.decision_id = d.assignment_decision_id AND a.action = 'REASSIGNED'));
ALTER TABLE iot_wheel_review_decision ENABLE TRIGGER tg_iot_review_decision_immutable;
"""

DOWNGRADE = r"""
ALTER TABLE iot_wheel_review_decision
  ADD CONSTRAINT uq_iot_review_decision_action UNIQUE (tenant_id, measurement_id, review_code, action);
DROP INDEX uq_iot_review_decision_assignment_step;
DROP INDEX uq_iot_review_decision_legacy_ack;
DROP INDEX uq_iot_review_decision_single_action;
ALTER TABLE iot_wheel_review_decision
  ADD CONSTRAINT iot_wheel_review_decision_action_check CHECK (
    action IN ('QUALIFIED', 'ASSIGNED', 'ACKNOWLEDGED', 'RESOLVED')
  ),
  ADD CONSTRAINT ck_iot_review_decision_assignee_0105 CHECK (
    (action = 'ASSIGNED' AND assignee_user_id IS NOT NULL)
    OR (action <> 'ASSIGNED' AND assignee_user_id IS NULL)
  );
ALTER TABLE iot_wheel_review_decision
  DROP CONSTRAINT IF EXISTS fk_iot_review_decision__assignment,
  DROP CONSTRAINT ck_iot_review_decision_resolution_required,
  DROP CONSTRAINT ck_iot_review_decision_resolution_code,
  DROP CONSTRAINT ck_iot_review_decision_assignment,
  DROP CONSTRAINT ck_iot_review_decision_assignee,
  DROP CONSTRAINT ck_iot_review_decision_action,
  DROP CONSTRAINT uq_iot_review_decision_event_decision;
ALTER TABLE iot_wheel_review_decision
  RENAME CONSTRAINT ck_iot_review_decision_assignee_0105 TO ck_iot_review_decision_assignee;
ALTER TABLE iot_wheel_review_decision
  DROP COLUMN resolution_code,
  DROP COLUMN assignment_decision_id;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    # FORCE RLS s'applique au propriétaire : sans ce relâchement, le comptage ne verrait aucune ligne.
    run_sql("ALTER TABLE iot_wheel_review_decision NO FORCE ROW LEVEL SECURITY;")
    blocking = int(op.get_bind().execute(text(NEW_MODEL_ROWS)).scalar_one())
    if blocking:
        if not get_settings().destructive_migrations_allowed:
            raise RuntimeError(
                f"downgrade 0106 refusé : {blocking} décision(s) de réaffectation, de prise en compte liée "
                "ou de clôture justifiée seraient détruites"
            )
        run_sql(PURGE)
    run_sql(DOWNGRADE)
    run_sql("ALTER TABLE iot_wheel_review_decision FORCE ROW LEVEL SECURITY;")
