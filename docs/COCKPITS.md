# Cockpits de direction par rôle (FINAL99 P9-23)

Écran `/cockpits` (tuile « Cockpits de direction » de l'accueil), route `GET /cockpits?cockpit=&site_id=&period_days=`.
Code : `backend/app/cockpits/` (catalogue dans `service.py`), `frontend/src/pages/CockpitsPage.tsx`. Tests :
`backend/tests/test_cockpits.py`, `frontend/src/pages/CockpitsPage.test.tsx`.

Un cockpit **ne calcule rien** : chaque carte appelle la route ou le service du module d'origine, avec la
permission de ce module et ses sites, puis lit un champ. Les définitions restent celles de
[INDICATORS.md](INDICATORS.md) ; les objectifs, ceux de [OBJECTIFS_SITES.md](OBJECTIFS_SITES.md).

## 1. Inventaire avant P9-23

| Écran existant | Rôles qui le voient | Ce qu'il donne | Trou constaté |
|---|---|---|---|
| Accueil : `FleetDashboard` + `PeriodIndicators` | tout lecteur du parc | parc instantané, OT/missions/incidents ouverts, fiabilité, rotation, carburant distribué, coût, qualité, objectifs | même écran pour tous les rôles ; ni revenus, ni marge, ni indicateurs HSE ; aucune source ni définition par tuile |
| Tour de contrôle (`/tour-de-controle`) | union des lecteurs de sources | signaux ouverts par module et par site | signaux, pas d'indicateurs de période |
| Objectifs par site (`/objectifs-sites`) | lecteurs de l'indicateur | cibles versionnées | écart affiché seulement sur l'accueil |
| Coût complet (`/couts`) | DIRECTION, OPS_MANAGER, WORKSHOP_CHIEF, FINANCE, AUDITOR | coût, revenus par contrat, marge par site, budget | pas de synthèse finance ; marge par contrat volontairement absente |
| Carburant (`/carburant`, P9-13) | lecteurs du stock | distribué, reçu, écarts, anomalies, alertes, analyses | pas de synthèse dans un tableau de bord |
| Fiabilité, Indicateurs dispatch, HSE, Qualité des données (P9-08) | lecteurs du module | détail par module | aucun regroupement par rôle |

## 2. Règles

- **Public** : un cockpit n'est proposé qu'aux comptes ayant l'un des rôles de son public (§3). Un autre
  cockpit demandé explicitement : 404, comme une ressource absente.
- **Cartes** : une carte n'est rendue que si le compte porte la permission de sa source (et, pour la
  productivité, celle des indicateurs dispatch) **sur le site choisi**, ou sur ses sites sans site choisi. Les
  cartes retirées sont seulement comptées (`hidden_cards`), sans valeur.
- **Site** : site d'une autre société, inconnu ou hors portée de la permission `supervision.cockpit.read` : 404.
  Sans site, chaque source applique la portée du compte, comme ses propres écrans.
- **Permission** `supervision.cockpit.read` : union exacte des publics (test). Elle n'ouvre aucune donnée.
  TENANT_ADMIN, HR, MECHANIC, STOREKEEPER, DRIVER : 403 (aucun cockpit ; l'accueil reste inchangé).
- **Période** : 7, 30 ou 90 jours, arrêtée aux 5 minutes rondes (comme l'accueil). Trois natures, affichées sur
  chaque carte : `PERIOD` (du début à la fin), `ROLLING` (N jours glissants jusqu'à la lecture : HSE, qualité),
  `INSTANT` (état présent : parc, OT, missions, alertes, dossiers ouverts).
- **Fiabilité de la valeur** : `OK` (exacte), `PARTIAL` (minimum ou non arrêtée : affichée « ≥ » ou sans
  chiffre, jamais comparée à un objectif), `NO_DATA` (tiret, jamais zéro), `METHOD_NOT_VALIDATED` (aucun
  chiffre).
- **Objectifs et écarts** : avec un site choisi et `site.objective.read`, la carte porte l'évaluation de la route
  des objectifs sur la même période ; l'écart est calculé à l'écran par la même fonction que l'accueil
  (`objectiveLine`), sur une valeur exacte seulement. Sans site : « choisissez un site ».

## 3. Matrice rôle × cockpit

Publics proposés (**à valider par le propriétaire**). AUDITOR voit tous les cockpits en lecture.

| Cockpit | Public | Cartes |
|---|---|---|
| Direction | DIRECTION, AUDITOR | FLEET_AVAILABLE_SHARE, TECHNICAL_AVAILABILITY, MEASURED_TONNAGE, PRODUCTIVITY, OPERATING_COST, REVENUE, SITE_MARGIN, CONTRACT_MARGIN, FUEL_DISTRIBUTED, HSE_LOST_TIME, HSE_OPEN_INCIDENTS, DATA_QUALITY_FINDINGS |
| Finance | FINANCE, DIRECTION, AUDITOR | REVENUE, OPERATING_COST, SITE_MARGIN, CONTRACT_MARGIN, MEASURED_TONNAGE, FUEL_DISTRIBUTED |
| Exploitation | OPS_MANAGER, DIRECTION, AUDITOR | FLEET_AVAILABLE_SHARE, FLEET_UNAVAILABLE, OPEN_MISSIONS, CYCLE_TIME, MEASURED_TONNAGE, PENDING_WEIGHINGS, UTILIZATION, PRODUCTIVITY, OPEN_WORK_ORDERS, DATA_QUALITY_FINDINGS |
| Maintenance | WORKSHOP_CHIEF, OPS_MANAGER, DIRECTION, AUDITOR | TECHNICAL_AVAILABILITY, MTBF, MTTR, UTILIZATION, OPEN_WORK_ORDERS, FLEET_IN_MAINTENANCE, FLEET_UNAVAILABLE, OPERATING_COST |
| Dispatching | DISPATCHER, OPS_MANAGER, AUDITOR | OPEN_MISSIONS, CYCLE_TIME, MEASURED_TONNAGE, PENDING_WEIGHINGS, FLEET_AVAILABLE_SHARE |
| HSE | HSE, OPS_MANAGER, DIRECTION, AUDITOR | HSE_INCIDENTS, HSE_LOST_TIME, HSE_OPEN_INCIDENTS, HSE_OVERDUE_ACTIONS, HSE_FAILED_INSPECTIONS |
| Carburant | FUEL_MANAGER, OPS_MANAGER, DIRECTION, AUDITOR | FUEL_DISTRIBUTED, FUEL_RECEIVED, FUEL_STOCKTAKE_VARIANCE, FUEL_OPEN_ANOMALIES, FUEL_STOCK_ALERTS |

Chaque rôle seul voit **toutes** les cartes de son propre cockpit (test). Un rôle qui voit le cockpit d'un autre
public sans en lire tous les modules perd les cartes concernées (ex. HSE n'a pas `maintenance.reliability.read`).

## 4. Matrice carte × source × définition

| Carte | Source (permission) | Champ | Période | Définition | Objectif |
|---|---|---|---|---|---|
| FLEET_AVAILABLE_SHARE | `GET /vehicles?status=` (`fleet.vehicle.read`) | AVAILABLE / total | INSTANT | véhicules disponibles / non réformés ; rien si la répartition est incohérente ou le parc vide | — |
| FLEET_IN_MAINTENANCE | idem | IN_MAINTENANCE | INSTANT | véhicules en maintenance | — |
| FLEET_UNAVAILABLE | idem | IMMOBILIZED + OUT_OF_SERVICE | INSTANT | immobilisés ou hors service | — |
| TECHNICAL_AVAILABILITY | `GET /maintenance/reliability` (`maintenance.reliability.read`) | totals.availability_percent | PERIOD | (service − immobilisation) / service | oui |
| MTBF | idem | totals.mtbf_hours | PERIOD | (service − immobilisation) / pannes | oui |
| MTTR | idem | totals.mttr_hours | PERIOD | moyenne clôture − signalement | oui |
| UTILIZATION | idem | totals.utilization_percent | PERIOD | heures moteur / temps disponible | oui |
| PRODUCTIVITY | idem (+ `dispatch.indicators.read`) | totals.tonnes_per_operating_hour | PERIOD | tonnage pesé / heures moteur | oui |
| OPEN_WORK_ORDERS | `GET /work-orders?open_only=true` (`maintenance.work_order.read`) | total | INSTANT | OT non terminés | — |
| OPEN_MISSIONS | `GET /missions?open_only=true` (`dispatch.mission.read`) | total | INSTANT | missions non terminées | — |
| CYCLE_TIME | `GET /dispatch-indicators` (`dispatch.indicators.read`) | rows[].avg_cycle_seconds | PERIOD | moyenne pondérée par rotations, en min (même calcul que l'accueil) | oui |
| MEASURED_TONNAGE | idem | Σ measured_net_kg / 1000 | PERIOD | pesées valides des rotations terminées ; jamais estimé | — |
| PENDING_WEIGHINGS | idem | Σ pending_rotations | PERIOD | pesées dégradées en attente d'approbation | — |
| FUEL_DISTRIBUTED | `GET /fuel/dashboard` (`fuel.stock.read`) | distributed_liters | PERIOD | sorties approuvées ; 0 = « aucune sortie » | oui |
| FUEL_RECEIVED | idem | received_liters | PERIOD | réceptions directes et sur commande | — |
| FUEL_STOCKTAKE_VARIANCE | idem | stocktake_variance_liters | PERIOD | somme signée des écarts d'inventaire | — |
| FUEL_OPEN_ANOMALIES | idem | open_anomaly_cases | INSTANT | dossiers d'écart pompe non clôturés | — |
| FUEL_STOCK_ALERTS | idem | active_stock_alerts | INSTANT | alertes de stock bas actives | — |
| OPERATING_COST | `GET /costs/vehicles` (`cost.vehicle.read`) | sites[].total | PERIOD | coût complet, une devise ; minimum si non valorisé | oui |
| REVENUE | `GET /finance/revenue` (`finance.revenue.read`) | contracts[].amount | PERIOD | tarif × quantité mesurée ; minimum si partiel | — |
| SITE_MARGIN | idem | sites[].margin | PERIOD | revenus − coût complet par site (contribution) ; **aucun chiffre** si un site a une marge partielle ou insuffisante | — |
| CONTRACT_MARGIN | aucune | — | NONE | **méthode non validée** ([REPARTITION_COUTS_CONTRATS.md](REPARTITION_COUTS_CONTRATS.md)) : jamais de chiffre | — |
| HSE_INCIDENTS | `GET /hse/summary?days=N` (`hse.incident.read`) | incidents | ROLLING | incidents survenus, hors annulés | — |
| HSE_LOST_TIME | idem | lost_time_incidents | ROLLING | incidents avec arrêt ; pas de taux (heures travaillées non saisies) | — |
| HSE_OPEN_INCIDENTS | idem | open_incidents | INSTANT | incidents non clôturés | — |
| HSE_OVERDUE_ACTIONS | idem | overdue_actions | INSTANT | actions correctives en retard | — |
| HSE_FAILED_INSPECTIONS | idem | failed_inspections | ROLLING | inspections non conformes (sur le nombre réalisé) | — |
| DATA_QUALITY_FINDINGS | `GET /data-quality/report` (`supervision.quality.read`) | checks[].status | ROLLING | contrôles exécutés ayant un constat (P9-08) | — |

## 5. Réconciliation

`test_every_card_reconciles_with_its_source` crée un jeu fictif (parc à états variés, OT ouvert, mission ouverte,
incident HSE, réception de carburant), lit tous les cockpits du compte DIRECTION, avec et sans site, puis relit
chaque route source avec la même période et le même site et vérifie que **chaque carte du catalogue** vaut le
chiffre de la source (oracle indépendant écrit dans le test). Les cartes de coût, revenu et marge sont
réconciliées sur ce jeu sans dépense ni tarif (valeur absente des deux côtés) : leurs calculs sont couverts par
les tests de leurs modules.

## 6. Limites et décisions à prendre

- **Publics des cockpits** (§3) : proposition de travail, à valider.
- **Marge par site partielle** : aucun chiffre plutôt qu'une borne agrégée ; l'écran Coût complet donne le détail.
- **Marge par contrat** : reste « méthode non validée » tant qu'aucune méthode n'est approuvée par écrit.
- **Budget** (`/costs/budget-variance`, mensuel) et **tour de contrôle** : non repris (périodes mensuelles ou
  signaux, pas d'indicateurs de 7/30/90 jours) ; liens existants conservés.
- **Analyses carburant P9-13** (prévision, réapprovisionnement) : non reprises, ce sont des valeurs de travail.
- **Entrée de menu** : le menu vit dans `Layout.tsx`, hors de ce lot ; accès par la tuile de l'accueil. Une ligne
  à ajouter dans `Layout.tsx` (`{ to: "/cockpits", text: "Cockpits", show: can(me.grants, "supervision.cockpit.read") }`).
- Les sources sont lues l'une après l'autre dans la même requête : le cockpit Direction cumule le coût de ses
  routes (fiabilité, coût complet, revenus, qualité). Aucune mesure de charge faite.
- Aucune valeur ni cible n'a été validée par un exploitant ; données de test fictives.
