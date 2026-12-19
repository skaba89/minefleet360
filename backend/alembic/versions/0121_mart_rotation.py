"""Data mart : fait des rotations (FINAL99 P12-12), une vue sous la RLS de l'appelant, aucune table.

`mart_rotation` : UNE LIGNE PAR ROTATION TERMINÉE (grain transactionnel, clé `(tenant_id, rotation_id)`).

Pourquoi ce grain plutôt que jour × site × trajet × engin : la référence (`dispatch.cycle_statistics`, route
`/dispatch-indicators/cycles`) calcule médiane, quartiles et rotations inhabituelles par trajet sur une
période ; ces statistiques ne sont PAS additives (la médiane de deux jours n'est pas la moyenne des médianes).
Seul le grain de la rotation permet de les retrouver exactement, et tout agrégat (jour, trajet, engin) s'en
déduit par simple somme, sans risque de double comptage (une ligne = une rotation).

Règles reprises telles quelles de `dispatch.cycle_statistics` et `dispatch.weighing.indicators` (aucune
seconde définition) :
- rotations `status = 'COMPLETED'` seulement (les rotations abandonnées n'ont pas de déchargement) ;
- site = site **de la mission**, trajet = (origine, destination) **de la mission**, matière de la mission,
  engin de la rotation ; aucune personne (ni conducteur ni répartiteur) ;
- jour = jour **local** du déchargement (`unloaded_at`), fuseau du site sinon de la société (`mart_dim_site`,
  comme les faits de 0116) ;
- `cycle_seconds` = déchargement − début du chargement, en secondes EXACTES (numeric, sans arrondi) ;
- étapes : chargement (`loaded_at − loading_started_at`), trajet en charge (`unloading_started_at −
  loaded_at`), vidage (`unloaded_at − unloading_started_at`), comme `cycle_statistics` ; pour une rotation
  terminée, les quatre bornes sont garanties par la base (`ck_rotation_order`, `ck_rotation_completed`) :
  aucune durée n'est donc absente, et aucune n'est remplacée par zéro.

Le seuil des cycles trop courts (`rotation_min_cycle`) est un réglage applicatif : la vue ne le connaît pas
et n'écarte rien ; l'API l'indique dans sa réponse (`short_cycle_threshold_seconds`).

Sécurité identique aux vues de 0116 : `security_invoker = true`, filtre `tenant_id = app.current_tenant_id()`
(aucune ligne sans contexte société), `mf_app` en SELECT seulement, rien pour PUBLIC. Aucune matérialisation.

DÉVELOPPEMENT : `down_revision = "0119"` en attendant la fusion de P12-11 (0120) ; à rebrancher sur "0120"
avant fusion (une seule tête Alembic).

Revision ID: 0121
Revises: 0119
"""

from app.core.migration_tools import run_sql

revision = "0121"
down_revision = "0119"
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE VIEW mart_rotation WITH (security_invoker = true) AS
SELECT r.tenant_id, r.rotation_id, r.mission_id, r.sequence, m.site_id,
       (r.unloaded_at AT TIME ZONE ds.timezone)::date AS day,
       r.unloaded_at,
       m.origin_location_id, m.destination_location_id, m.material_id, r.vehicle_id,
       extract(epoch FROM r.unloaded_at - r.loading_started_at) AS cycle_seconds,
       extract(epoch FROM r.loaded_at - r.loading_started_at) AS loading_seconds,
       extract(epoch FROM r.unloading_started_at - r.loaded_at) AS haul_seconds,
       extract(epoch FROM r.unloaded_at - r.unloading_started_at) AS unloading_seconds,
       'mart-rotation-1'::text AS rule_version
FROM rotation r
JOIN mission m ON m.tenant_id = r.tenant_id AND m.mission_id = r.mission_id
JOIN mart_dim_site ds ON ds.tenant_id = m.tenant_id AND ds.site_id = m.site_id
WHERE r.tenant_id = app.current_tenant_id() AND r.status = 'COMPLETED';

REVOKE ALL ON mart_rotation FROM PUBLIC;
GRANT SELECT ON mart_rotation TO mf_app;
"""

# Aucune donnée : une vue recalculable (pas de garde destructive).
DOWNGRADE = r"""
DROP VIEW mart_rotation;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    run_sql(DOWNGRADE)
