"""Quarantaine de l'horodatage GPS futur : parking tracé hors rétention.

Écart du document de continuité (§4, matrice de reprise) : « GPS — gestion
des événements tardifs et futurs — tester les événements futurs hors
rétention brute ». Le contrat refuse déjà un point de plus de deux minutes
dans le futur ; le refus devient traçé : la position refusée est copiée ici
(PENDING) sans jamais entrer dans la rétention des positions, les alertes ni
les métriques. L'exploitation rejette motivé (DISCARDED). Les deux
horodatages restent stockés tels quels, jamais corrigés. La purge suivra la
décision de rétention du ledger brut (§1.5, avis juriste requis).
"""

from alembic import op  # noqa: F401 — cohérence des migrations du référentiel
from app.core.migration_tools import guard_destructive, run_sql

revision = "0094"
down_revision = "0093"
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE TABLE fleet_gps_quarantined_position (
  gps_quarantine_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  -- Pas de FK vehicle : la trace s'écrit pendant l'ingestion, qui tient le
  -- verrou FOR UPDATE du véhicule ; une FK créerait un verrou FOR KEY SHARE
  -- concurrent (LockNotAvailable). C'est une trace de diagnostic : le
  -- véhicule et le site y sont copiés, l'intégrité est celle de la source.
  vehicle_id uuid NOT NULL,
  site_id uuid NOT NULL,
  device_id text NOT NULL CHECK (char_length(btrim(device_id)) BETWEEN 1 AND 100),
  latitude double precision NOT NULL CHECK (latitude BETWEEN -90 AND 90),
  longitude double precision NOT NULL CHECK (longitude BETWEEN -180 AND 180),
  speed_kmh double precision
    CHECK (speed_kmh IS NULL OR (speed_kmh >= 0 AND speed_kmh < 'Infinity'::double precision)),
  heading_deg double precision
    CHECK (heading_deg IS NULL OR (heading_deg >= 0 AND heading_deg < 360)),
  accuracy_m double precision
    CHECK (accuracy_m IS NULL OR (accuracy_m >= 0 AND accuracy_m < 'Infinity'::double precision)),
  recorded_at timestamptz NOT NULL,
  received_at timestamptz NOT NULL,
  reason text NOT NULL DEFAULT 'FUTURE_TIMESTAMP' CHECK (reason = 'FUTURE_TIMESTAMP'),
  status text NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'DISCARDED')),
  discarded_by uuid REFERENCES user_account (user_account_id) ON DELETE RESTRICT,
  discarded_at timestamptz,
  discard_reason text
    CHECK (discard_reason IS NULL OR char_length(btrim(discard_reason)) BETWEEN 1 AND 500),
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_fgpq_device_time UNIQUE (tenant_id, device_id, recorded_at),
  CONSTRAINT fleet_gps_quarantined_discard_complete
    CHECK (status <> 'DISCARDED'
           OR (discarded_by IS NOT NULL AND discarded_at IS NOT NULL
               AND discard_reason IS NOT NULL))
);
SELECT app.apply_tenant_rls('fleet_gps_quarantined_position', 'SELECT, INSERT, UPDATE');
CREATE INDEX idx_fgpq_vehicle_status
  ON fleet_gps_quarantined_position (tenant_id, vehicle_id, status, received_at DESC);
"""

DOWNGRADE = r"""
DROP TABLE fleet_gps_quarantined_position;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
