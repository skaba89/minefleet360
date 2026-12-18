"""Qualité des données industrielle (FINAL99 P9-08) : seuils par société, anomalies suivies, lignage.

- `data_quality_threshold` : paramètres des contrôles fixés par une société, en ajout seul. La valeur courante est
  la dernière ligne d'un couple (contrôle, paramètre) ; une valeur absente (NULL) rend la valeur de travail du code.
  Réglage de société : aucune colonne de site (la permission de réglage est de portée société).
- `data_quality_anomaly` : une anomalie ouverte à partir d'un contrôle, sur UN site, avec son lignage figé
  (contrôle, version de règle, tables lues, paramètres appliqués, période examinée, référence de la donnée).
  Immuable.
- `data_quality_anomaly_event` : cycle de vie en ajout seul (détection, affectation, prise en charge,
  résolution, mise à l'écart motivée). Chaque événement porte l'état qui en résulte ; `seq` est unique par
  anomalie, ce qui refuse deux transitions concurrentes depuis le même état.
- `data_quality_result.parameters` : paramètres appliqués par l'exécution (absent avant 0114 et pour un contrôle
  sans paramètre) ; domaine `FUEL` admis.

RLS forcée (`SELECT, INSERT` pour `mf_app`) et trigger d'ajout seul sur les trois tables, même contre le
propriétaire. Aucune donnée personnelle hors identifiants de comptes (auteur, responsable désigné).

Revision ID: 0114
Revises: 0113
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0114"
down_revision = "0113"
branch_labels = None
depends_on = None

UPGRADE = r"""
ALTER TABLE data_quality_result DROP CONSTRAINT ck_data_quality_result_domain;
ALTER TABLE data_quality_result ADD CONSTRAINT ck_data_quality_result_domain
  CHECK (domain IN ('FLEET', 'DISPATCH', 'GPS', 'IOT', 'FUEL'));
ALTER TABLE data_quality_result ADD COLUMN parameters jsonb;
ALTER TABLE data_quality_result ADD CONSTRAINT ck_data_quality_result_parameters
  CHECK (parameters IS NULL OR jsonb_typeof(parameters) = 'object');

CREATE TABLE data_quality_threshold (
  data_quality_threshold_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  seq bigint GENERATED ALWAYS AS IDENTITY,
  tenant_id uuid NOT NULL,
  check_code text NOT NULL,
  parameter_code text NOT NULL,
  value numeric(12, 3),
  reason text NOT NULL,
  set_by uuid NOT NULL,
  set_at timestamptz NOT NULL,
  CONSTRAINT fk_data_quality_threshold_tenant FOREIGN KEY (tenant_id) REFERENCES tenant (tenant_id) ON DELETE RESTRICT,
  CONSTRAINT fk_data_quality_threshold_set_by FOREIGN KEY (tenant_id, set_by)
    REFERENCES user_account (tenant_id, user_account_id) ON DELETE RESTRICT,
  CONSTRAINT ck_data_quality_threshold_check CHECK (check_code ~ '^[A-Z][A-Z0-9_]{2,62}$'),
  CONSTRAINT ck_data_quality_threshold_parameter CHECK (parameter_code ~ '^[a-z][a-z0-9_]{1,62}$'),
  CONSTRAINT ck_data_quality_threshold_value CHECK (value IS NULL OR value >= 0),
  CONSTRAINT ck_data_quality_threshold_reason CHECK (char_length(btrim(reason)) BETWEEN 10 AND 500),
  CONSTRAINT ck_data_quality_threshold_time CHECK (isfinite(set_at))
);
CREATE INDEX ix_data_quality_threshold_current
  ON data_quality_threshold (tenant_id, check_code, parameter_code, seq DESC);
SELECT app.apply_tenant_rls('data_quality_threshold', 'SELECT, INSERT');
CREATE TRIGGER tg_data_quality_threshold_append_only
  BEFORE UPDATE OR DELETE ON data_quality_threshold
  FOR EACH ROW EXECUTE FUNCTION app.tg_append_only();

CREATE TABLE data_quality_anomaly (
  data_quality_anomaly_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  site_id uuid NOT NULL,
  check_code text NOT NULL,
  check_version integer NOT NULL,
  domain text NOT NULL,
  data_source text NOT NULL,
  entity_id uuid NOT NULL,
  reference text NOT NULL,
  parameters jsonb NOT NULL,
  period_start timestamptz NOT NULL,
  period_end timestamptz NOT NULL,
  detected_at timestamptz NOT NULL,
  detected_by uuid NOT NULL,
  CONSTRAINT uq_data_quality_anomaly_tenant UNIQUE (tenant_id, data_quality_anomaly_id),
  CONSTRAINT fk_data_quality_anomaly_tenant FOREIGN KEY (tenant_id) REFERENCES tenant (tenant_id) ON DELETE RESTRICT,
  CONSTRAINT fk_data_quality_anomaly_site FOREIGN KEY (tenant_id, site_id)
    REFERENCES site (tenant_id, site_id) ON DELETE RESTRICT,
  CONSTRAINT fk_data_quality_anomaly_detected_by FOREIGN KEY (tenant_id, detected_by)
    REFERENCES user_account (tenant_id, user_account_id) ON DELETE RESTRICT,
  CONSTRAINT ck_data_quality_anomaly_check CHECK (check_code ~ '^[A-Z][A-Z0-9_]{2,62}$' AND check_version >= 1),
  CONSTRAINT ck_data_quality_anomaly_domain CHECK (domain IN ('FLEET', 'DISPATCH', 'GPS', 'IOT', 'FUEL')),
  CONSTRAINT ck_data_quality_anomaly_source CHECK (char_length(data_source) BETWEEN 1 AND 300),
  CONSTRAINT ck_data_quality_anomaly_reference CHECK (char_length(reference) BETWEEN 1 AND 200),
  CONSTRAINT ck_data_quality_anomaly_parameters CHECK (jsonb_typeof(parameters) = 'object'),
  CONSTRAINT ck_data_quality_anomaly_period CHECK (
    period_start < period_end AND period_end <= detected_at AND isfinite(detected_at))
);
CREATE INDEX ix_data_quality_anomaly_entity
  ON data_quality_anomaly (tenant_id, site_id, check_code, entity_id);
CREATE INDEX ix_data_quality_anomaly_detected ON data_quality_anomaly (tenant_id, detected_at DESC);
SELECT app.apply_tenant_rls('data_quality_anomaly', 'SELECT, INSERT');
CREATE TRIGGER tg_data_quality_anomaly_append_only
  BEFORE UPDATE OR DELETE ON data_quality_anomaly
  FOR EACH ROW EXECUTE FUNCTION app.tg_append_only();

CREATE TABLE data_quality_anomaly_event (
  data_quality_anomaly_event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  data_quality_anomaly_id uuid NOT NULL,
  seq integer NOT NULL,
  event_type text NOT NULL,
  status text NOT NULL,
  assignee_user_id uuid,
  comment text,
  actor_user_id uuid NOT NULL,
  occurred_at timestamptz NOT NULL,
  CONSTRAINT uq_data_quality_anomaly_event_seq UNIQUE (tenant_id, data_quality_anomaly_id, seq),
  CONSTRAINT fk_data_quality_anomaly_event_anomaly FOREIGN KEY (tenant_id, data_quality_anomaly_id)
    REFERENCES data_quality_anomaly (tenant_id, data_quality_anomaly_id) ON DELETE RESTRICT,
  CONSTRAINT fk_data_quality_anomaly_event_assignee FOREIGN KEY (tenant_id, assignee_user_id)
    REFERENCES user_account (tenant_id, user_account_id) ON DELETE RESTRICT,
  CONSTRAINT fk_data_quality_anomaly_event_actor FOREIGN KEY (tenant_id, actor_user_id)
    REFERENCES user_account (tenant_id, user_account_id) ON DELETE RESTRICT,
  CONSTRAINT ck_data_quality_anomaly_event_type CHECK (
    event_type IN ('DETECTED', 'ASSIGNED', 'STARTED', 'RESOLVED', 'IGNORED')),
  CONSTRAINT ck_data_quality_anomaly_event_status CHECK (
    status IN ('OPEN', 'IN_PROGRESS', 'RESOLVED', 'IGNORED')),
  CONSTRAINT ck_data_quality_anomaly_event_seq CHECK (seq >= 1 AND (seq = 1) = (event_type = 'DETECTED')),
  -- Chaque événement porte l'état qui en résulte ; une mise à l'écart est toujours motivée.
  CONSTRAINT ck_data_quality_anomaly_event_transition CHECK (
    (event_type = 'DETECTED' AND status = 'OPEN' AND assignee_user_id IS NULL)
    OR (event_type = 'ASSIGNED' AND status IN ('OPEN', 'IN_PROGRESS') AND assignee_user_id IS NOT NULL)
    OR (event_type = 'STARTED' AND status = 'IN_PROGRESS' AND assignee_user_id IS NOT NULL)
    OR (event_type = 'RESOLVED' AND status = 'RESOLVED')
    OR (event_type = 'IGNORED' AND status = 'IGNORED' AND char_length(btrim(comment)) >= 10)),
  CONSTRAINT ck_data_quality_anomaly_event_comment CHECK (comment IS NULL OR char_length(comment) <= 2000),
  CONSTRAINT ck_data_quality_anomaly_event_time CHECK (isfinite(occurred_at))
);
CREATE INDEX ix_data_quality_anomaly_event_latest
  ON data_quality_anomaly_event (tenant_id, data_quality_anomaly_id, seq DESC);
CREATE INDEX ix_data_quality_anomaly_event_assignee
  ON data_quality_anomaly_event (tenant_id, assignee_user_id) WHERE assignee_user_id IS NOT NULL;
SELECT app.apply_tenant_rls('data_quality_anomaly_event', 'SELECT, INSERT');
CREATE TRIGGER tg_data_quality_anomaly_event_append_only
  BEFORE UPDATE OR DELETE ON data_quality_anomaly_event
  FOR EACH ROW EXECUTE FUNCTION app.tg_append_only();
"""

# Détruit seuils, anomalies et leur historique, et les résultats des contrôles ajoutés par 0114 (leur domaine ou
# leurs paramètres n'existent pas avant) : refusé hors local/test/ci par guard_destructive.
DOWNGRADE = r"""
DROP TABLE data_quality_anomaly_event;
DROP TABLE data_quality_anomaly;
DROP TABLE data_quality_threshold;
-- RLS forcée : sans retrait temporaire, le propriétaire ne verrait (et ne supprimerait) aucune ligne.
ALTER TABLE data_quality_result NO FORCE ROW LEVEL SECURITY;
ALTER TABLE data_quality_result DISABLE TRIGGER tg_data_quality_result_append_only;
DELETE FROM data_quality_result WHERE check_code IN (
  'ROTATION_COMPLETED_WITHOUT_WEIGHING', 'MISSION_COMPLETED_WITHOUT_ROTATION',
  'FUEL_ISSUED_TO_OUT_OF_SERVICE_VEHICLE', 'GPS_WITHOUT_ASSIGNMENT', 'GPS_TRACKER_REJECTIONS');
ALTER TABLE data_quality_result ENABLE TRIGGER tg_data_quality_result_append_only;
ALTER TABLE data_quality_result FORCE ROW LEVEL SECURITY;
ALTER TABLE data_quality_result DROP CONSTRAINT ck_data_quality_result_parameters;
ALTER TABLE data_quality_result DROP COLUMN parameters;
ALTER TABLE data_quality_result DROP CONSTRAINT ck_data_quality_result_domain;
ALTER TABLE data_quality_result ADD CONSTRAINT ck_data_quality_result_domain
  CHECK (domain IN ('FLEET', 'DISPATCH', 'GPS', 'IOT'));
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
