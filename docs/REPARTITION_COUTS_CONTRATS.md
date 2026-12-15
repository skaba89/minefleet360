# Répartition analytique des coûts et marge par contrat — méthodes comparées

Lot 11 (FINAL99 phase 7, flux E). Code : `backend/app/finance/allocation.py`. Tests :
`backend/tests/test_finance_allocation.py` (moteur pur) et `backend/tests/test_finance_allocation_db.py`
(PostgreSQL, RLS, isolation entre tenants).

> **Statut : moteur de calcul seulement. AUCUNE méthode n'est activée en production.** Aucune route, aucun écran,
> aucun paramètre de tenant ne l'expose. Avant toute activation, le **propriétaire du projet et le contrôle de
> gestion** doivent choisir et valider par écrit une méthode (inducteur, poids, absorption du temps hors
> mission, affectation directe), puis la consigner dans `docs/CONTROLE_GESTION.md`. Les montants de ce document
> et des tests sont **fictifs** : ils illustrent l'arithmétique et ne décrivent aucune performance réelle.

## 1. Ce que le schéma modélise réellement

### Revenus (lecture de `finance/revenue.py`, `finance/models.py`, `dispatch/models.py`)

| Source | Modélisée ? | Clé de rattachement réelle | Règle actuelle |
|---|---|---|---|
| Tarif à la tonne (`TONNE`) | oui | `weighing_ticket.mission_id` → `mission.contract_id` | tonnes nettes des pesées valides × tarif en vigueur à la date UTC de pesée |
| Forfait par mission (`MISSION`) | oui | `mission.contract_id` | forfait × missions terminées (événement `COMPLETED`), tarif à la date de fin |
| Heure moteur / km (`HOUR`, `KM`) | oui | `mission.contract_id`, `mission.vehicle_id` | relevé après la fin − relevé avant le départ (fenêtres de 2 h) ; sinon « insuffisant » |
| Pesées dégradées | oui | `weighing_ticket_decision` | comptées seulement si `APPROVED` ; en attente : exclues et signalées |
| Annulations / corrections de pesée | oui | `weighing_ticket_decision` `VOIDED`, `replaces_ticket_id` | ticket annulé exclu ; la correction est un nouveau ticket |
| Rotations livrées non pesées | oui | `rotation` sans ticket vivant | comptées et signalées sous un tarif à la tonne (revenu « partiel ») |
| Missions annulées | oui (implicite) | absence de `COMPLETED` | aucun forfait |
| Missions sans contrat | oui | `mission.contract_id IS NULL` | revenu inconnu, compté et signalé |
| Devises | oui | `contract_tariff.currency` | aucune conversion ; plusieurs devises ⇒ « insuffisant » |
| Périodes | oui | `contract_tariff.valid_from` (versions en ajout seul) | version la plus récente dont `valid_from` ≤ date du fait |
| Factures clients, avoirs, pénalités, minimum garanti, bonus | **non** | — | hors périmètre : le revenu est « tarif × quantité mesurée », pas « facturé » |

### Coûts (lecture de `costs/service.py`, `costs/budget.py`, `costs/models.py` et des modèles sources)

| Composante | Modélisée ? | Clé de rattachement réelle | Remarque |
|---|---|---|---|
| Carburant | oui (estimé) | `fuel_issue.vehicle_id`, `site_id` — **pas de mission** | litres approuvés × prix moyen pondéré des livraisons sur commande |
| Pièces | oui | `spare_part_movement.work_order_id` → `work_order.vehicle_id`, `site_id`, `mission_id` (facultatif) | sortie non valorisée ⇒ « partiel » |
| Main-d'œuvre | oui | `work_order_labour` → `work_order` (idem) | minutes × taux en vigueur (site, sinon société) |
| Pneumatiques | oui (estimé) | `tyre_event.vehicle_id` (km par montage) | coût au km du pneu × km sur l'engin |
| Maintenance (OT) | oui, via pièces et main-d'œuvre | `work_order.mission_id` facultatif | aucune autre dépense d'OT n'est valorisée |
| Sous-traitance (prix payé au prestataire) | **non** | — | `partners` ne porte ni facture ni montant (tranche 4 de `CONTROLE_GESTION.md`) |
| Immobilisations, amortissement, location, assurance | **non** | — | listés comme « autres coûts admissibles » non modélisés |
| Frais indirects / généraux | **non** | — | non saisis dans l'application |
| Budget | oui, prévisionnel | `cost_budget` site × mois × composante | ce n'est pas un coût réalisé : jamais réparti |

Conséquence : le coût complet (`vehicle_costs`) est **agrégé par engin et composante**, rattaché au site
**actuel** de l'engin. La clé `work_order.mission_id` existe en base mais n'est pas exposée par le coût complet ;
l'adaptateur `read_inputs` ne fait donc aucune affectation directe par mission aujourd'hui (le moteur sait la
faire si on lui fournit la mission).

## 2. Le moteur

### Étapes, pour chaque ligne de coût

1. **Affectation directe** (si la méthode l'autorise) : contrat porté par la ligne, sinon contrat de la mission
   portée par la ligne ; mission sans contrat ⇒ cible `SANS_CONTRAT`.
2. **Répartition au prorata** de l'activité des missions de l'engin (à défaut, du site) selon un inducteur
   (heures, km, tonnes, rotations) ou une combinaison pondérée : part d'une cible =
   Σ (poids × activité de la cible / dénominateur) / Σ poids.
3. **Non affecté**, avec un motif : `NO_KEY` (aucune clé), `UNKNOWN_MISSION`, `NO_ACTIVITY` (engin ou site sans
   mission dans la période), `ZERO_BASE` (inducteur nul partout), `INCOMPLETE_BASE` (inducteur inconnu pour au
   moins une mission, ou total d'engin inconnu), `INCONSISTENT_BASE` (activité des missions supérieure à
   l'activité mesurée de l'engin), `IDLE` (activité hors mission, méthode sans absorption).

Une ligne **sans montant** (statut « insuffisant ») n'entre dans aucun total ; elle est listée (`unvalued`) avec
les cibles qui l'auraient reçue, et le coût de ces cibles devient un **minimum**. Une ligne « partielle » fait de
même pour ses cibles.

### Arithmétique et arrondi

- Chaque ligne source est arrondie au centime **demi-pair** (`ROUND_HALF_EVEN`, comme les montants existants) :
  0,125 → 0,12 ; 0,135 → 0,14. Le total source est la somme de ces montants arrondis.
- Les parts sont des **fractions exactes** (`fractions.Fraction`), sans perte de précision.
- Chaque cible reçoit la partie entière de sa part en centimes ; les centimes restants vont un par un aux **plus
  forts restes** (méthode de Hamilton), à égalité à la **plus petite clé** de cible. Exemple : 100,00 en trois
  tiers ⇒ 33,34 / 33,33 / 33,33.
- Garantie vérifiée à chaque appel : **affecté + non affecté = total source, au centime, par devise**. Une
  violation lève une erreur, jamais un écart silencieux. Le résultat ne dépend pas de l'ordre des entrées.
- Un avoir (montant négatif) se répartit avec son signe.

### Devises

Aucune conversion. Les totaux sont tenus par devise. Un contrat qui reçoit des coûts en deux devises, ou dont le
revenu et le coût sont dans des devises différentes, a une marge « données insuffisantes ».

### Statuts de la marge par contrat

| Statut | Condition | Valeurs |
|---|---|---|
| `COMPLETE` | revenu complet, coûts affectés complets | marge exacte |
| `ESTIMATED` | idem, avec au moins un coût estimé (carburant, pneus) | marge exacte sur coûts estimés |
| `PROVISIONAL` | revenu partiel (minimum) et/ou coût incomplet (minimum), au moins une borne calculable | `margin_min` = revenu − coût si le coût est complet ; `margin_max` = revenu maximum − coût si le revenu maximum est connu |
| `INSUFFICIENT` | revenu indisponible, devises différentes ou multiples, missions sans contrat, ou aucune borne calculable | aucune valeur de marge |

Le revenu maximum n'est connu que s'il est fourni (`RevenueFact.upper`) : aujourd'hui `contract_revenues` ne le
calcule pas, car aucune règle n'autorise à borner un tonnage non pesé (la capacité nominale n'est pas une borne :
les surcharges existent). C'est cohérent avec `margin_reliability` (`AT_LEAST`, `AT_MOST`, `UNKNOWN`).

### Traçabilité

Chaque ligne affectée porte l'identifiant de la ligne source, la composante, la règle (`DIRECT_CONTRACT`,
`DIRECT_MISSION`, `PRORATA_VEHICLE`, `PRORATA_SITE`), les missions qui la justifient et, pour un prorata, la
quantité de la cible et le dénominateur pour chaque inducteur. Chaque marge liste ses lignes de coût et ses
sources de revenu. L'adaptateur nomme les lignes `cout-engin/<engin>/<composante>`.

## 3. Comparaison des méthodes

Exemple **fictif** commun (tiré des tests) : 1 000,00 GNF de carburant sur l'engin V1 ; mission M1 (contrat C1) :
6 h, 10 t, 3 rotations ; mission M2 (C2) : 2 h, 30 t, 1 rotation ; V1 a tourné 10 h sur la période.

| Méthode | C1 | C2 | Non affecté |
|---|---|---|---|
| Heures, avec absorption | 750,00 | 250,00 | 0 |
| Heures, sans absorption du temps hors mission | 600,00 | 200,00 | 200,00 (`IDLE`) |
| Tonnes | 250,00 | 750,00 | 0 |
| Rotations | 750,00 | 250,00 | 0 |
| Heures et tonnes, poids égaux | 500,00 | 500,00 | 0 |

Le même coût donne des marges par contrat très différentes selon la méthode : c'est un **choix de gestion**, pas
un fait mesuré.

| Méthode | Avantages | Limites | Impacts |
|---|---|---|---|
| Affectation directe seule | aucune convention ; trace parfaite | très peu de coûts portent un contrat ou une mission (OT seulement, facultatif) : l'essentiel reste non affecté | marges flatteuses si on oublie le non affecté |
| Heures moteur | reflète l'usure et la consommation liées au temps de marche | exige deux relevés autour de chaque mission (fenêtre de 2 h) ; un seul manque bloque tout l'engin (`INCOMPLETE_BASE`) ; engins sans horamètre | pénalise les contrats à longues attentes |
| Kilomètres | adapté aux pistes longues, aux pneus | mêmes exigences de relevés ; engins sans odomètre | pénalise les contrats à longue distance |
| Tonnes mesurées | alignée sur le revenu à la tonne ; donnée de pont-bascule | une rotation non pesée rend la base inconnue ; ignore la distance et le temps ; pesées en attente exclues | favorise les contrats à faibles tonnages par trajet |
| Rotations | donnée toujours disponible dès la rotation terminée | ignore la charge, la distance, la durée | simple, mais grossière |
| Combinaison pondérée | équilibre temps, distance et charge | poids arbitraires à justifier ; cumule les exigences de données de chaque inducteur | à documenter et figer avant usage |
| Sans absorption du hors-mission (heures, km) | rend visible le coût de l'attente et de l'atelier | demande l'activité totale de l'engin ; base incohérente si les fenêtres de mission débordent la période | marges contrats plus élevées, non affecté plus élevé |
| Répartition de site (frais sans engin) | permet de traiter des frais de site futurs | aucun frais de site n'est saisi aujourd'hui | — |

## 4. Données et limites connues

- **Période** : le revenu à la tonne est daté à la pesée, le forfait et les heures/km à la fin de mission ;
  l'activité de l'adaptateur est celle des missions **terminées** dans la période (rotations et tonnes de ces
  missions) ; le coût complet suit ses propres dates (sortie de carburant, sortie de pièce, saisie de
  main-d'œuvre, km de pneu). Une mission à cheval sur deux périodes n'est donc pas découpée.
- **Site** : le coût d'un engin est rattaché à son site actuel ; un transfert en cours de période n'est pas suivi.
- **Performance** : la mesure des heures et km par mission coûte quelques requêtes par mission ; l'adaptateur ne
  les lit que si la méthode les utilise. À mesurer avant toute exposition sur une longue période.
- Sous-traitance, amortissements et frais généraux ne sont pas modélisés : la marge calculée est une
  **contribution** sur coûts d'exploitation directs, jamais une marge opérationnelle.

## 5. Défaut corrigé en chemin

`contract_revenues` facturait **deux fois** une mission dont la pesée relevait d'un tarif à la tonne et la fin d'un
forfait (avenant entre les deux), et **ne facturait rien, statut « complet », sans motif** dans le sens inverse.
Reproduit sur `cedd11c` (34 t × 25 000 + 500 000 = 1 350 000 GNF, « complet »), corrigé : la mission n'est pas
valorisée et le motif « mode de tarification changé entre la pesée et la fin de mission » est affiché. Aucun mode
n'est choisi à la place du contrat (décision métier à prendre si le cas se présente).

## 6. Proposition d'exposition (non réalisée : fichiers transversaux tenus par un autre flux)

- Route : `GET /finance/contract-margins?site_id&from&to` (permission existante `finance.revenue.read` :
  DIRECTION, FINANCE, AUDITOR ; 366 jours au plus). La méthode n'est **pas** un paramètre libre : elle est lue
  dans une configuration de tenant validée (`finance_allocation_method`, nulle par défaut) ; tant qu'elle est
  nulle, la route répond `409 ALLOCATION_METHOD_NOT_APPROVED`. Option de simulation `method=` réservée à FINANCE
  et DIRECTION, réponse marquée `simulation: true`.
- Réponse : par devise, total source, affecté, non affecté ; lignes non affectées avec motif ; par contrat (et
  `SANS_CONTRAT`), revenu, coût, statut, marge ou bornes, motifs, sources.
- Fichiers à modifier par le flux qui les tient : `finance/router.py` (route), `core/errors.py` (code d'erreur),
  `authz/authz_matrix.yaml` (si permission dédiée), migration pour la configuration validée et son audit,
  `frontend/src/api/schema.d.ts`, `permissions.generated.ts`, `docs/qa/ROLE_PAGE_ACTION_MATRIX.md`.
- Écran : section « Marge par contrat » de la page Coût complet, à côté de « Revenus et marges » : bandeau
  « méthode non validée / simulation » tant que la configuration est nulle ; tableau des contrats avec statut
  coloré seulement si le signe de la marge est certain ; lignes « Sans contrat » et « Non affecté » toujours
  visibles ; détail ligne à ligne (source, règle, missions, quantités) ; export CSV.
