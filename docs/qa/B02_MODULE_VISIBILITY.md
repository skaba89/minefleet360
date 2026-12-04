# B02 — Audit initial de visibilité des modules

Référence : `9c6fb1ac87be2b8d1a527ebdd894b799a28c9ce3`. Analyse statique, sans connexion ni modification des permissions.

## Constats

- `frontend/src/App.tsx` contient les routes véhicules, GPS, zones, alertes, conducteurs, affectations, missions, atelier, maintenance, carburant, pièces, pneus, HSE, pesées, coûts, indicateurs, administration et facturation SaaS.
- `frontend/src/components/Layout.tsx` filtre la navigation avec `can(me.grants, ...)` ; pièces, contrats et assurances dépendent aussi du site sélectionné. Les menus carburant et HSE combinent plusieurs permissions.
- Lorsque `me.mfa_enrollment_required` est vrai, seul `SecurityPage` est rendu : absence de menu normale, ne pas contourner.
- Le mode offline de `App.tsx` rend `OfflineFieldPage`, pas tous les modules.
- Aucun lien IoT autonome dans cette navigation : vérifier les pages, API et entitlements avant de conclure à une fonctionnalité manquante.

## Extrait de la matrice canonique

Les scopes sont ceux du YAML backend, pas une preuve d'accès effectif. Les affectations et dates de validité restent à vérifier.

| Permission | Déclaration source |
|---|---|
| `fleet.vehicle.read` | routes: / grants: &vehicle_readers |
| `fleet.document.read` | routes: / grants: *vehicle_readers |
| `fleet.geofence.read` | routes: [{ method: GET, path: /geofences, shape: collection, success: 200 }] / grants: |
| `fleet.gps_alert.read` | routes: / grants: |
| `fleet.gps.share` | routes: / grants: { TENANT_ADMIN: [TENANT], OPS_MANAGER: [TENANT, SITE], DISPATCHER: [SITE], DRIVER: [SITE] } |
| `workforce.driver.read` | routes: / grants: |
| `assignment.vehicle_assignment.read` | routes: / grants: |
| `dispatch.mission.read` | routes: / grants: |
| `maintenance.work_order.read` | routes: / grants: |
| `maintenance.preventive.read` | routes: / grants: |
| `maintenance.tyre.read` | routes: / grants: |
| `maintenance.parts.read` | routes: / grants: |
| `cost.vehicle.read` | routes: / grants: |
| `dispatch.weighing.read` | routes: / grants: &weighing_readers |
| `dispatch.indicators.read` | routes: [{ method: GET, path: /dispatch-indicators, shape: collection, success: 200 }] / grants: *weighing_readers |
| `identity.user.reset_mfa` | routes: [{ method: POST, path: "/users/{user_id}/reset-mfa", shape: item, success: 200 }] / grants: { TENANT_ADMIN: [TENANT] } |
| `billing.subscription.read` | routes: [{ method: GET, path: /tenant/subscription, shape: singleton, success: 200 }] / grants: |
| `hse.incident.read` | routes: / grants: |
| `hse.inspection.read` | routes: / grants: |

## Recette à exécuter

Pour TENANT_ADMIN, OPS_MANAGER, DIRECTION, DISPATCHER, FINANCE, HR, HSE, AUDITOR et WORKSHOP_CHIEF : vérifier les grants de `/me`, l'état MFA, la sélection de site, les liens visibles, l'accès direct aux routes et le refus serveur des accès interdits. Vérifier les entitlements séparément. Ne pas élargir les grants pour afficher un menu. Conserver uniquement des captures expurgées et ne jamais archiver de jetons.

Statut : inventaire initial statique, recette des neuf comptes non exécutée.
