# Rapports périodiques (FINAL99 P9-21)

Écran `/rapports` (lien « Rapports périodiques » de la page `/cockpits`), routes `GET /reports?report=&site_id=&period_days=`
et `GET /reports/export` (CSV, mêmes paramètres). Code : `backend/app/reports/` (catalogue dans `service.py`),
`frontend/src/pages/ReportsPage.tsx`. Tests : `backend/tests/test_reports.py`, `frontend/src/pages/ReportsPage.test.tsx`.

Partie **déterministe, sans IA** : aucun modèle de langage n'est appelé, aucun texte n'est généré.

## 1. Principes

- **Aucun recalcul.** Un chiffre de rapport est soit une carte des cockpits (P9-23, [COCKPITS.md](COCKPITS.md)),
  rendue par la même fonction (`app.cockpits.service._card`), soit un champ lu tel quel dans une route source
  (GPS). Un tableau recopie champ à champ les lignes de la route source. Les définitions restent celles de
  [INDICATORS.md](INDICATORS.md).
- **Droits.** `supervision.report.read` (lecture) et `supervision.report.export` (CSV, journalisé
  `report.export`) n'ouvrent aucune donnée : un rapport n'est proposé qu'aux rôles de son public (§3) ; un
  élément (chiffre ou tableau) n'est rendu que si le compte porte la permission de **sa source** sur le site
  choisi (ou sur ses sites sans site choisi). Les éléments retirés sont comptés (`hidden_items`) ; une section
  entièrement retirée n'est citée que par son titre (`hidden_sections`). Grants des deux permissions = union
  exacte des publics (test). Autre rapport demandé, site d'une autre société ou hors portée : 404.
  TENANT_ADMIN, HR, MECHANIC, STOREKEEPER, DRIVER : 403.
- **Contenu obligatoire de chaque rapport** : période (début, fin, durée), sites (site choisi, ou sites du
  périmètre de lecture), sources (route et permission, par section), définitions (par élément), limites (par
  tableau, par section et pour le rapport), date de génération, mention « Chiffres calculés par
  l'application ».
- **Période** : 7, 30 ou 90 jours arrêtés aux 5 minutes rondes, comme les cockpits. Nature affichée par
  élément : `PERIOD`, `ROLLING`, `INSTANT`, `NONE`, et `LAST_24H` (fenêtre fixe de la source GPS).
- **Valeurs** : `OK`, `PARTIAL` (minimum, « ≥ »), `NO_DATA` (tiret, jamais zéro), `METHOD_NOT_VALIDATED`
  (aucun chiffre).
- **Prévisions** : seule la prévision carburant P9-13 est reprise (tableau `FUEL_FORECAST`), avec son
  évaluation (historique, nombre d'essais, erreur relative mesurée, drapeau d'erreur élevée) et sa fourchette
  (consommation, stock projeté et autonomie bas / central / haut). Aucune autre prévision n'est créée.
- **Rentabilité** : coût complet, revenus et marge par site tels que les cockpits les donnent (marge par site :
  aucun chiffre si un site est incomplet) ; **marge par contrat : « méthode non validée »**, jamais de chiffre
  ([REPARTITION_COUTS_CONTRATS.md](REPARTITION_COUTS_CONTRATS.md)).

## 2. Formats

- **JSON** (`GET /reports`) pour l'écran.
- **CSV** (`GET /reports/export`) : UTF-8 avec BOM, séparateur « ; », formules neutralisées (mêmes règles que
  `data_quality/export.py`). Format long : lignes de métadonnées (période, sites, génération, mention, limites,
  sections non autorisées), puis une ligne par chiffre et une ligne par cellule de tableau (colonnes `Ligne` et
  `Colonne`). **Ni nom ni identifiant de personne, aucun identifiant technique** : sites par leur code, engins
  par leur numéro de parc, cuves par leur code (test : aucun UUID, aucun nom, aucune adresse électronique).
  L'export est journalisé (`report.export`, avec rapport, période et nombre de lignes).
- **PDF** : bouton « Imprimer / PDF » → impression du navigateur (« Enregistrer en PDF ») ; la barre d'outils et
  le menu sont masqués par la règle `@media print` existante.
- **XLSX / PDF serveur : non faits.** Aucune bibliothèque (openpyxl, XlsxWriter, WeasyPrint, ReportLab…) n'est
  dépendance du projet ; l'ajout est une **décision du propriétaire** (licence, taille de l'image, surface
  d'attaque, polices). Avec une bibliothèque, l'export réutiliserait `reports.export.rows()` sans autre calcul.

## 3. Matrice rapport × section × source × rôle

Publics proposés (**à valider par le propriétaire**), alignés sur ceux des cockpits. « Complet » : le rôle seul lit
tous les éléments de la section ; sinon les éléments ou la section sont masqués.

| Rapport (public) | Section | Éléments | Source (permission) | Complet pour | Masqué pour |
|---|---|---|---|---|---|
| Direction (DIRECTION, AUDITOR) | Parc et maintenance | FLEET_AVAILABLE_SHARE, TECHNICAL_AVAILABILITY, OPEN_WORK_ORDERS | `GET /vehicles?status=…` (`fleet.vehicle.read`), `GET /maintenance/reliability` (`maintenance.reliability.read`), `GET /work-orders?open_only=true` (`maintenance.work_order.read`) | DIRECTION, AUDITOR | — |
| Direction | Production | MEASURED_TONNAGE, PRODUCTIVITY, CYCLE_TIME | `GET /dispatch-indicators` (`dispatch.indicators.read`), `GET /maintenance/reliability` | DIRECTION, AUDITOR | — |
| Direction | Carburant | FUEL_DISTRIBUTED, FUEL_OPEN_ANOMALIES | `GET /fuel/dashboard` (`fuel.stock.read`) | DIRECTION, AUDITOR | — |
| Direction | HSE | HSE_LOST_TIME, HSE_OPEN_INCIDENTS | `GET /hse/summary?days=N` (`hse.incident.read`) | DIRECTION, AUDITOR | — |
| Direction | Qualité des données | DATA_QUALITY_FINDINGS | `GET /data-quality/report` (`supervision.quality.read`) | DIRECTION, AUDITOR | — |
| Direction | Rentabilité | OPERATING_COST, REVENUE, SITE_MARGIN, CONTRACT_MARGIN (méthode non validée) | `GET /costs/vehicles` (`cost.vehicle.read`), `GET /finance/revenue` (`finance.revenue.read`) | DIRECTION, AUDITOR | — |
| Production (OPS_MANAGER, DISPATCHER, DIRECTION, AUDITOR) | Rotations et tonnage | OPEN_MISSIONS, CYCLE_TIME, MEASURED_TONNAGE, PENDING_WEIGHINGS ; tableau PRODUCTION_BY_MATERIAL | `GET /missions?open_only=true` (`dispatch.mission.read`), `GET /dispatch-indicators` | tous | — |
| Production | Engins | FLEET_AVAILABLE_SHARE, UTILIZATION, PRODUCTIVITY | `GET /vehicles`, `GET /maintenance/reliability` | OPS_MANAGER, DIRECTION, AUDITOR | DISPATCHER : UTILIZATION, PRODUCTIVITY |
| Maintenance (WORKSHOP_CHIEF, OPS_MANAGER, DIRECTION, AUDITOR) | Fiabilité | TECHNICAL_AVAILABILITY, MTBF, MTTR, UTILIZATION ; tableau RELIABILITY_BY_VEHICLE | `GET /maintenance/reliability` | tous | — |
| Maintenance | Atelier et état du parc | OPEN_WORK_ORDERS, FLEET_IN_MAINTENANCE, FLEET_UNAVAILABLE | `GET /work-orders`, `GET /vehicles` | tous | — |
| Maintenance | Coût | OPERATING_COST | `GET /costs/vehicles` | tous | — |
| Carburant (FUEL_MANAGER, OPS_MANAGER, DIRECTION, AUDITOR) | Mouvements de stock | FUEL_DISTRIBUTED, FUEL_RECEIVED, FUEL_STOCKTAKE_VARIANCE | `GET /fuel/dashboard` | tous | — |
| Carburant | Anomalies et écarts | FUEL_OPEN_ANOMALIES, FUEL_STOCK_ALERTS ; tableau FUEL_SITE_DEVIATIONS | `GET /fuel/dashboard`, `GET /fuel/dashboard?analysis=true` (`fuel.stock.read`) | tous | — |
| Carburant | Prévision évaluée | tableau FUEL_FORECAST | `GET /fuel/dashboard?analysis=true` | tous | — |
| HSE (HSE, OPS_MANAGER, DIRECTION, AUDITOR) | Incidents, actions et inspections | HSE_INCIDENTS, HSE_LOST_TIME, HSE_OPEN_INCIDENTS, HSE_OVERDUE_ACTIONS, HSE_FAILED_INSPECTIONS | `GET /hse/summary?days=N` | tous | — |
| GPS (OPS_MANAGER, DISPATCHER, HSE, DIRECTION, AUDITOR) | Suivi des positions | GPS_POSITIONS_24H, GPS_LATENCY_P95, GPS_VEHICLES_REPORTING, GPS_STALE_VEHICLES | `GET /gps/metrics?minutes=1440` (`fleet.gps.history`) | OPS_MANAGER, HSE, AUDITOR | DIRECTION, DISPATCHER (section) |
| GPS | Alertes | GPS_OPEN_ALERTS ; tableau GPS_ALERTS_BY_KIND | `GET /gps/alerts?unacknowledged=true` (`fleet.gps_alert.read`) | tous | — |
| GPS | Qualité des données GPS | tableau GPS_QUALITY_CHECKS | `GET /data-quality/report` | OPS_MANAGER, DIRECTION, AUDITOR | DISPATCHER, HSE (section) |
| Qualité des données (OPS_MANAGER, DIRECTION, AUDITOR) | Contrôles | DATA_QUALITY_FINDINGS ; tableau QUALITY_CHECKS | `GET /data-quality/report` | tous | — |
| Rentabilité (FINANCE, DIRECTION, AUDITOR) | Rentabilité | OPERATING_COST, REVENUE, SITE_MARGIN, CONTRACT_MARGIN (méthode non validée) | `GET /costs/vehicles`, `GET /finance/revenue` | tous | — |

Définition, champ et période de chaque carte : [COCKPITS.md §4](COCKPITS.md). Éléments propres aux rapports :

| Élément | Source → champ | Période | Définition |
|---|---|---|---|
| GPS_POSITIONS_24H | `/gps/metrics` → positions_count | LAST_24H | positions reçues sur 24 h (date de réception) |
| GPS_LATENCY_P95 | `/gps/metrics` → ingestion_latency.p95_s | LAST_24H | 95e centile de réception − horodatage ; tiret sans position |
| GPS_VEHICLES_REPORTING | `/gps/metrics` → freshness.vehicles_reporting | INSTANT | engins ayant au moins une position |
| GPS_STALE_VEHICLES | `/gps/metrics` → freshness.stale_count | INSTANT | dernière position de plus de 30 min |
| GPS_OPEN_ALERTS / GPS_ALERTS_BY_KIND | `/gps/alerts?unacknowledged=true` → total (par `kind`) | INSTANT | alertes sans prise en compte |
| PRODUCTION_BY_MATERIAL | `/dispatch-indicators` → rows[] | PERIOD | par site et matière : mesuré, en attente, sans pesée séparés ; aucune estimation additionnée |
| RELIABILITY_BY_VEHICLE | `/maintenance/reliability` → vehicles[] | PERIOD | disponibilité, pannes, immobilisation, MTTR, MTBF, utilisation par engin |
| FUEL_SITE_DEVIATIONS | `/fuel/dashboard?analysis=true` → analysis.sites[] | PERIOD | 7 derniers jours comparés aux semaines précédentes (médiane, MAD), effectif minimal |
| FUEL_FORECAST | `/fuel/dashboard?analysis=true` → analysis.tanks[] | INSTANT | prévision évaluée P9-13 et fourchette ([FUEL_INVENTORY.md](FUEL_INVENTORY.md)) |
| QUALITY_CHECKS / GPS_QUALITY_CHECKS | `/data-quality/report` → checks[] | ROLLING | contrôles exécutés, totaux seulement, sans exemple ([DATA_QUALITY.md](DATA_QUALITY.md)) |

`/gps/metrics` n'a pas de paramètre de site : sur un site choisi, le rapport l'appelle avec la portée du compte
réduite à ce site (même fonction, même calcul).

## 4. Réconciliation et tests

`test_every_item_reconciles_with_its_source_and_the_cockpit` (avec et sans site) lit tous les rapports d'un
compte AUDITOR sur un jeu fictif (parc, OT, mission, incident HSE, réception de carburant, positions GPS semées)
et vérifie que : chaque chiffre issu d'une carte vaut la carte du cockpit (même arrêté) **et** le chiffre de la
route source (oracle indépendant de `test_cockpits.py`) ; chaque chiffre GPS vaut `/gps/metrics` et `/gps/alerts`
(sur un site : relus par un compte limité à ce site) ; chaque tableau recopie sa route source ; tous les chiffres
et tableaux du catalogue ont été vérifiés. Autres tests : publics et éléments par rôle, 404 hors portée ou autre
société, 403 sans public, élément retiré sur un site non couvert, CSV sans personne ni identifiant et journalisé.

## 5. Limites et décisions à prendre

- **Publics des rapports** (§3) : proposition de travail, à valider (ex. TENANT_ADMIN n'a aucun rapport, comme
  pour les cockpits).
- **Format XLSX / PDF serveur** : décision de dépendance (§2).
- **Périodicité** : 7, 30 ou 90 jours glissants arrêtés à la lecture ; ni mois civil, ni envoi programmé par
  e-mail (non demandé, aucune file de travaux ajoutée).
- **GPS** : fenêtre fixe de 24 h (limite de la source) ; aucune position ni trajet dans les rapports.
- **Objectifs de site** non repris (voir les cockpits).
- **Réapprovisionnement carburant** non repris : il dépend du délai saisi à l'écran Carburant.
- **Tableaux** limités à 500 lignes (`truncated`) ; au-delà, écran d'origine.
- Les sources sont lues l'une après l'autre dans la même requête ; aucune mesure de charge faite. Le rapport
  Carburant calcule l'analyse P9-13 (plus coûteuse) en plus du tableau de bord.
- **Entrée de menu** : `Layout.tsx` hors de ce lot ; accès par le lien de `/cockpits`.
- Aucune valeur ni cible validée par un exploitant ; données de test fictives.
