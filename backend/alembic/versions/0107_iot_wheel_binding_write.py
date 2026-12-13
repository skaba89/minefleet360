"""Écriture des associations capteur-roue, avec un historique qui survit aux transferts (P04-B).

Modèle retenu (docs/ops/V02_BINDING_TRANSFER_GATE.md) :
- `site_id` est le site au moment du montage et ne change jamais ;
- la règle « capteur, engin et pneu du même site » ne vaut que pour une association ouverte : elle porte
  sur `open_site_id`, colonne générée, vide après clôture. Un transfert de site est donc refusé tant que
  l'association est ouverte, et possible ensuite sans réécrire le passé ;
- les clés étrangères par tenant (0098) et les exclusions de chevauchement (0101) sont inchangées ;
- l'application insère seulement des associations ouvertes (droit INSERT par colonne, sans `valid_to`) ;
- une ligne ne change qu'une fois, à sa clôture : trigger et droit UPDATE limité aux colonnes de clôture.
  Le nom `…_transition` est la convention par laquelle `staging-reset` reconnaît une protection.

Une association close avant 0107 n'a ni motif ni auteur : `ck_iot_binding_closure` reste NOT VALID plutôt
que d'inventer une valeur.

Downgrade : refusé s'il perdrait un auteur ou un motif hors local/test/ci (guard_destructive), et par
PostgreSQL si une association close désigne un équipement transféré depuis.

Revision ID: 0107
Revises: 0106
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0107"
down_revision = "0106"
branch_labels = None
depends_on = None

UPGRADE = r"""
ALTER TABLE iot_wheel_binding
  ADD COLUMN open_site_id uuid GENERATED ALWAYS AS (CASE WHEN valid_to IS NULL THEN site_id END) STORED,
  ADD COLUMN created_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN created_by uuid,
  ADD COLUMN closed_at timestamptz,
  ADD COLUMN closed_by uuid,
  ADD COLUMN close_reason text;
ALTER TABLE iot_wheel_binding
  ADD CONSTRAINT fk_iot_binding_open_sensor_site FOREIGN KEY (tenant_id, sensor_id, open_site_id)
    REFERENCES iot_sensor (tenant_id, sensor_id, site_id) ON DELETE RESTRICT,
  ADD CONSTRAINT fk_iot_binding_open_vehicle_site FOREIGN KEY (tenant_id, vehicle_id, open_site_id)
    REFERENCES vehicle (tenant_id, vehicle_id, site_id) ON DELETE RESTRICT,
  ADD CONSTRAINT fk_iot_binding_open_tyre_site FOREIGN KEY (tenant_id, tyre_id, open_site_id)
    REFERENCES tyre (tenant_id, tyre_id, site_id) ON DELETE RESTRICT,
  ADD CONSTRAINT fk_iot_binding_created_by FOREIGN KEY (tenant_id, created_by)
    REFERENCES user_account (tenant_id, user_account_id) ON DELETE RESTRICT,
  ADD CONSTRAINT fk_iot_binding_closed_by FOREIGN KEY (tenant_id, closed_by)
    REFERENCES user_account (tenant_id, user_account_id) ON DELETE RESTRICT,
  ADD CONSTRAINT ck_iot_binding_close_reason CHECK (close_reason IN (
    'SENSOR_REMOVED', 'SENSOR_FAILED', 'VEHICLE_OUT_OF_SERVICE', 'ENTRY_ERROR', 'OTHER',
    'REPLACED', 'TYRE_DISMOUNTED')),
  ADD CONSTRAINT ck_iot_binding_closure CHECK (
    (valid_to IS NULL) = (close_reason IS NULL) AND (valid_to IS NULL) = (closed_at IS NULL)
    AND (valid_to IS NULL) = (closed_by IS NULL)) NOT VALID;
ALTER TABLE iot_wheel_binding
  DROP CONSTRAINT fk_iot_binding_sensor_site,
  DROP CONSTRAINT fk_iot_binding_vehicle_site,
  DROP CONSTRAINT fk_iot_binding_tyre_site;
CREATE INDEX ix_iot_binding_vehicle_time ON iot_wheel_binding (tenant_id, vehicle_id, valid_from);

CREATE FUNCTION app.tg_iot_binding_transition() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'iot_wheel_binding rows are never deleted' USING ERRCODE = 'MF001';
  END IF;
  IF OLD.valid_to IS NOT NULL OR NEW.valid_to IS NULL
     OR (NEW.binding_id, NEW.tenant_id, NEW.site_id, NEW.sensor_id, NEW.vehicle_id, NEW.position_code,
         NEW.valid_from, NEW.created_at)
        IS DISTINCT FROM
        (OLD.binding_id, OLD.tenant_id, OLD.site_id, OLD.sensor_id, OLD.vehicle_id, OLD.position_code,
         OLD.valid_from, OLD.created_at)
     OR NEW.tyre_id IS DISTINCT FROM OLD.tyre_id OR NEW.created_by IS DISTINCT FROM OLD.created_by THEN
    RAISE EXCEPTION 'iot_wheel_binding only changes once, when it is closed' USING ERRCODE = 'MF001';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER tg_iot_binding_transition BEFORE UPDATE OR DELETE ON iot_wheel_binding
  FOR EACH ROW EXECUTE FUNCTION app.tg_iot_binding_transition();

GRANT INSERT (tenant_id, site_id, sensor_id, vehicle_id, tyre_id, position_code, valid_from, created_by)
  ON iot_wheel_binding TO mf_app;
GRANT UPDATE (valid_to, closed_at, closed_by, close_reason) ON iot_wheel_binding TO mf_app;
"""

DOWNGRADE = r"""
REVOKE INSERT (tenant_id, site_id, sensor_id, vehicle_id, tyre_id, position_code, valid_from, created_by)
  ON iot_wheel_binding FROM mf_app;
REVOKE UPDATE (valid_to, closed_at, closed_by, close_reason) ON iot_wheel_binding FROM mf_app;
DROP TRIGGER tg_iot_binding_transition ON iot_wheel_binding;
DROP FUNCTION app.tg_iot_binding_transition();
DROP INDEX ix_iot_binding_vehicle_time;
ALTER TABLE iot_wheel_binding
  ADD CONSTRAINT fk_iot_binding_sensor_site FOREIGN KEY (tenant_id, sensor_id, site_id)
    REFERENCES iot_sensor (tenant_id, sensor_id, site_id) ON DELETE RESTRICT,
  ADD CONSTRAINT fk_iot_binding_vehicle_site FOREIGN KEY (tenant_id, vehicle_id, site_id)
    REFERENCES vehicle (tenant_id, vehicle_id, site_id) ON DELETE RESTRICT,
  ADD CONSTRAINT fk_iot_binding_tyre_site FOREIGN KEY (tenant_id, tyre_id, site_id)
    REFERENCES tyre (tenant_id, tyre_id, site_id) ON DELETE RESTRICT,
  DROP CONSTRAINT ck_iot_binding_closure,
  DROP CONSTRAINT ck_iot_binding_close_reason,
  DROP CONSTRAINT fk_iot_binding_closed_by,
  DROP CONSTRAINT fk_iot_binding_created_by,
  DROP CONSTRAINT fk_iot_binding_open_tyre_site,
  DROP CONSTRAINT fk_iot_binding_open_vehicle_site,
  DROP CONSTRAINT fk_iot_binding_open_sensor_site,
  DROP COLUMN close_reason,
  DROP COLUMN closed_by,
  DROP COLUMN closed_at,
  DROP COLUMN created_by,
  DROP COLUMN created_at,
  DROP COLUMN open_site_id;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
