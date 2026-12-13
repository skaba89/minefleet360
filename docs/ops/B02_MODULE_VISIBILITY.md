# B02 — Visibilité des modules

Baseline : 9c6fb1ac87be2b8d1a527ebdd894b799a28c9ce3.

Sources : frontend/src/App.tsx, frontend/src/components/Layout.tsx, frontend/src/lib/permissions.ts.
Présence d'une route ne signifie pas qualification fonctionnelle.

| Module | Route | Permission de navigation |
|---|---|---|
| Flotte | /vehicules | fleet.vehicle.read |
| GPS | /flotte-gps | fleet.vehicle.read |
| Zones GPS | /flotte-gps/zones | fleet.geofence.read |
| Alertes GPS | /flotte-gps/alertes | fleet.gps_alert.read |
| Tour de contrôle | /tour-de-controle | supervision.signal.read |
| Conducteurs | /conducteurs | workforce.driver.read |
| Affectations | /affectations | assignment.vehicle_assignment.read |
| Missions | /missions | dispatch.mission.read |
| Atelier | /atelier | maintenance.work_order.read |
| Maintenance | /maintenance | maintenance.preventive.read |
| Pneus | /pneus | maintenance.tyre.read |
| Pièces | /pieces | maintenance.parts.read (site) |
| Coûts | /couts | cost.vehicle.read |
| Pesées | /pesees | dispatch.weighing.read |
| Revue minière | /mine | dispatch.readiness.read |
| Indicateurs | /indicateurs | dispatch.indicators.read |
| Qualité des données | /qualite-donnees | supervision.quality.read |

Carburant, HSE, juridique et administration utilisent des conditions composites dans Layout.
L'enrôlement MFA obligatoire masque toute la navigation au profit de SecurityPage.
La navigation n'est pas une barrière d'autorisation : le serveur reste seul juge.

Recette à exécuter sur base fictive dédiée : TENANT_ADMIN, OPS_MANAGER, DIRECTION,
DISPATCHER, WORKSHOP_CHIEF, FINANCE, HR, HSE, AUDITOR. Pour chaque rôle, relever
les grants réels, le site, les menus, les réponses API autorisées et refusées,
et les options commerciales actives. Vérifier également l'isolation inter-tenant.
Ne pas ajouter de permissions pour rendre une route visible.

Statut : inventaire statique partiel ; tests réels, entitlements et captures à compléter.
