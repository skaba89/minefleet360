# P12-16 — Carburant, dispatching et prédictif : inventaire et données prédictives disponibles

- **Date** : 19 décembre 2026. **Base** : `origin/main` `fcc13835`. **Branche** :
  `feature/final99-p12-16-carburant-dispatch`.
- **Périmètre** : inventaire du code existant (étape 1), puis développement du manque le plus utile et
  vérifiable (étape 2). Aucune migration, aucune route, aucune permission, aucun changement de contrat OpenAPI.
- **Statut prédictif** : **prédictif NON QUALIFIÉ — données représentatives absentes**. Aucun modèle n'est
  entraîné ni livré ; aucune règle statistique n'est présentée comme une IA prédictive.

## 1. Inventaire (existant / partiel / absent)

Légende : **Existant** = livré, testé, documenté ; **Partiel** = livré avec une limite connue ;
**Absent** = rien dans le code.

### 1.1 Carburant (`backend/app/fuel`, doc : `docs/FUEL_INVENTORY.md`)

| Capacité | État | Où | Remarque |
|---|---|---|---|
| Stock par cuve (journal en ajout seul, réservations, verrou) | Existant | `service.py`, `models.py` | solde dérivé, jamais modifiable |
| Seuil bas, alertes persistantes, inventaire physique | Existant | `service.py` | — |
| Achats fournisseurs, réceptions partielles | Existant | `service.py`, `router.py` | — |
| Consommation par **km** (L/100 km) et par **heure moteur** (L/h) entre deux pleins complets | Existant | `consumption.py` | unité selon le compteur saisi au ravitaillement ; sans plein complet avec compteur : aucune valeur, jamais estimée |
| Comparaison à l'historique **propre de l'engin** (même site, carburant, compteur ; 5 périodes, 3 minimum) | Existant | `consumption.py` | règle « 1,5 × médiane », valeur de travail |
| Score robuste par engin (12 périodes, 6 minimum), écart par site (12 semaines) | Existant | `analysis.py` (P9-13) | `INSUFFICIENT_DATA` sous l'effectif, seuils renvoyés dans `parameters` |
| Examen de la flotte, faits à vérifier, engins non évalués comptés | Existant | `consumption.py` (`/fuel/consumption-review`) | — |
| Suite donnée à un écart (classement en ajout seul), demande à l'atelier | Existant | `consumption_followup.py`, `consumption_workshop.py` | aucun classement « fraude » |
| Dossiers d'anomalie de pompe (affectation, événements) | Existant | `anomalies.py` | — |
| Prévision par cuve évaluée (test temporel), fourchette, couverture | Existant | `analysis.py` | précision mesurée sur données fictives : NON QUALIFIÉE |
| Suggestion de réapprovisionnement (jamais une commande) | Existant | `analysis.py` | délai fournisseur 3 jours par défaut : valeur de travail |
| L/h pour un engin ravitaillé au **compteur kilométrique** mais doté d'un horamètre | Absent (volontaire) | — | exigerait d'interpoler l'horamètre aux instants des pleins : estimation interdite |
| Normalisation par l'activité (tonnage, heures) de l'écart site | Absent | — | documenté comme limite P9-13 |
| Intégration des pompes (relevés automatiques) | Absent | — | matériel et fournisseur à choisir |

### 1.2 Dispatching (`backend/app/dispatch`, doc : `docs/DISPATCH_STATISTIQUES_ET_RECOMMANDATIONS.md`)

| Capacité | État | Où | Remarque |
|---|---|---|---|
| Suggestions en lecture seule, `requires_human_validation: true`, aucune écriture | Existant | `suggestions.py` | rien n'est appliqué automatiquement |
| Raisons listées, contraintes vérifiées / non vérifiées, exclusions motivées | Existant | `suggestions.py` | — |
| Disponibilité engin et conducteur, permis, habilitations, HSE, documents | Existant (filtres) | `smart_pool.py`, `suggestions.py` | — |
| Capacité de charge (`rated_payload_kg` vs charge prévue saisie) | Existant | `suggestion_ranking.py` | capacité inconnue : « non vérifiée », jamais supposée |
| Proximité (distance à vol d'oiseau, GPS frais ≤ 2 min) | Partiel | `suggestion_ranking.py` | distance au point de référence du site, pas au point de chargement (lieux sans coordonnées) |
| Charge récente (missions sur 12 h) | Existant | `suggestion_ranking.py` | fenêtre de 12 h : valeur de travail |
| Stratégie de référence et comparaison des rangs | Existant | `suggestion_ranking.py` | aucun gain annoncé |
| Statistiques de rotation par trajet (médiane, dispersion, inhabituelles) | Existant | `cycle_statistics.py` (P06-A) | 10 rotations minimum |
| Temps de trajet (ETA), itinéraire routier | Absent | `smart_eta.py` (garde seulement) | aucun calculateur d'itinéraire fiable ; segments miniers en brouillon |
| Classement par temps de trajet (`recommend_from_pool`) | Partiel (non branché) | `smart_recommendations.py` | attend un ETA validé |
| Coût de rotation | Absent | — | méthode de coûts non approuvée (P12-13) |

### 1.3 Maintenance préventive et prédictive

| Capacité | État | Où | Remarque |
|---|---|---|---|
| Échéances préventives par calendrier et compteur, plans, approbations | Existant | `maintenance/preventive*.py`, `docs/PREVENTIVE_DUES.md` | règles explicites |
| Fiabilité (MTBF, MTTR, disponibilité, heures moteur, t/h mesurées) | Existant | `maintenance/reliability.py` | aucune extrapolation |
| Garde de qualité des observations physiques Smart Wheel | Existant | `iot/predictive_quality.py`, `predictive_read.py`, `predictive_summary.py` | aucune inférence ; matériel non qualifié |
| Critères de sortie prédictifs (document) | Existant | `docs/ops/C1_PREDICTIVE_DATA_READINESS.md` | tous `NOT_RUN` |
| **Mesure chiffrée des données disponibles** (historique, étiquettes, séparation temporelle, horamètre) | **Absent → livré par P12-16** | `maintenance/predictive_readiness.py` | voir § 2 |
| Modèle prédictif entraîné, validation, suivi de dérive, versionnement | Absent | — | **ne pas développer** sans données représentatives |

## 2. Développement retenu : mesure des données disponibles pour le prédictif

### 2.1 Pourquoi ce manque

Carburant et dispatching couvrent déjà ce que la mission cite en exemple (consommation par km et par heure
moteur, unités explicites, données manquantes signalées, comparaison à l'historique propre de l'engin,
suggestions expliquées, validation humaine). Le seul domaine **absent** est le prédictif, et la première
étape honnête n'est pas un modèle mais la **mesure** de ce que les données permettent. Jusqu'ici, le blocage
« labels absents » était affirmé sans chiffre.

### 2.2 Ce qui est livré

`backend/app/maintenance/predictive_readiness.py` (`method_version` = `predictive-readiness-v1`) :

- `assess(facts, params)` : règle **pure et déterministe** (testée sans base) ;
- `readiness_facts(auth, site_id)` : lecture sous RLS, limitée aux sites de `maintenance.reliability.read`
  (même portée que la fiabilité) ; site hors portée, inconnu ou d'une autre société → 404 ; un `Authorized`
  porteur d'une autre permission est refusé (403) ;
- `predictive_readiness(auth, site_id, params)` : composition des deux.

**Aucune route** : l'exposer demande une route `GET` et une entrée dans `authz_matrix.yaml`, fichiers
réservés au coordinateur. Contrat OpenAPI inchangé (le module n'est importé par aucun routeur).

### 2.3 Définitions

| Notion | Définition |
|---|---|
| Cutoff | maintenant (horloge de la requête) ; aucune donnée postérieure n'est lue |
| Panne signalée | OT `CORRECTIVE` signalé avant le cutoff, hors `REJECTED` / `CANCELLED` |
| Panne étiquetée | panne signalée, `CLOSED` avant le cutoff, diagnostic non vide. Étiquette = **code symptôme déclaré** au signalement, pas un mode de défaillance confirmé (diagnostic en texte libre, non codifié) |
| Historique | de la première panne ou du premier relevé d'horamètre de la portée jusqu'au cutoff, en jours |
| Suivi horamètre régulier | ≥ 2 relevés `HOUR_METER` et écart médian entre relevés consécutifs ≤ 7 jours ; engins réformés exclus du dénominateur |
| Séparation temporelle | coupure à 70 % de l'historique ; pannes étiquetées avant = entraînement, à partir de = validation |
| Provenance | aucune marque ne distingue données réelles et fictives sur les OT et relevés → critère jamais rempli |

### 2.4 Critères et seuils (tous **valeur de travail NON QUALIFIÉE**)

| Code | Mesure | Seuil de travail | Donnée manquante |
|---|---|---|---|
| `HISTORY_DEPTH` | jours d'historique | ≥ 365 (un cycle annuel, saison des pluies) | aucune panne ni relevé : `missing_data` |
| `LABELS_PER_SYMPTOM` | pannes étiquetées du symptôme le mieux renseigné | ≥ 30 | aucune panne : `missing_data` |
| `VEHICLES_WITH_LABELS` | engins distincts avec ≥ 1 étiquette | ≥ 10 (tenir des engins à l'écart en validation) | — |
| `TEMPORAL_SPLIT` | étiquettes dans la partie la moins fournie | ≥ 10 de chaque côté | historique vide : `missing_data` |
| `METER_REGULARITY` | part des engins actifs suivis régulièrement | ≥ 0,8 | aucun engin actif : valeur `null`, jamais 0 % |
| `PROVENANCE` | données réelles distinguables des fictives | oui | toujours non rempli aujourd'hui |

Statut : `PREDICTIVE_NOT_QUALIFIED_DATA_ABSENT` (« prédictif NON QUALIFIÉ — données représentatives
absentes ») si un critère n'est pas rempli ; sinon `PREDICTIVE_NOT_QUALIFIED_NO_MODEL` (« aucun modèle
entraîné ni validé »). `model_available` vaut toujours `false`. Il n'existe **aucun statut « qualifié »**.

Conditions préalables hors données, toutes renvoyées `ABSENT` : jeu de données versionné, étiquettes
approuvées par l'atelier, protocole entraînement / validation (temporel, engins et sites tenus à l'écart),
métriques acceptées (précision, rappel, délai d'anticipation, fausses alertes par heure-engin), comparaison
à une référence sans apprentissage, registre de modèles versionnés, suivi de dérive, recette terrain.

### 2.5 Disponibilité réelle des données : ce que l'on sait

- **Non mesurée sur données réelles** : ce lot ne touche à aucune instance (recette, démo, production).
  Le service est prêt à mesurer ; l'exécution sur la recette demande une décision du propriétaire et une
  exposition (route ou commande d'exploitation) sérialisée par le coordinateur.
- **Certitudes structurelles** (indépendantes du volume) : l'étiquette disponible est un symptôme déclaré
  parmi 12 codes, pas un mode de défaillance ni un composant ; la cause n'est pas codifiée ; aucune marque de
  provenance réel / fictif ; aucune donnée capteur physique qualifiée (Smart Wheel non qualifié). Ces trois
  points suffisent à garder le statut **NON QUALIFIÉ** quel que soit le volume.

## 3. Tests

| Fichier | Couvre |
|---|---|
| `backend/tests_unit/test_predictive_readiness_rules.py` (12 tests) | portée vide, tous critères remplis mais statut toujours non qualifié, provenance bloquante, seuils exposés comme valeurs de travail, définition de l'étiquette, données postérieures au cutoff ignorées, borne de 365 jours, séparation temporelle (la coupure appartient à la validation), écart médian et engins réformés, déterminisme et indépendance à l'ordre, entrées invalides |
| `backend/tests/test_predictive_readiness.py` (6 tests, PostgreSQL) | comptes exacts (annulé, préventif, non diagnostiqué, en cours, futur exclus), portée site (S2 invisible pour un chef d'atelier de S1), filtre de site, IDOR (site hors portée, site inconnu, site d'une autre société → 404), aucune fuite inter-sociétés, rôles sans permission, `Authorized` d'une autre permission refusé |

## 4. Décisions à prendre par le propriétaire

1. Exposer la mesure (route `GET /maintenance/predictive-readiness` avec `maintenance.reliability.read`, ou
   commande d'exploitation) et l'exécuter sur la recette pour obtenir des chiffres réels.
2. Valider ou remplacer chaque seuil de travail (§ 2.4) avec l'atelier et un statisticien.
3. Codifier le mode de défaillance et le composant à la clôture des OT (migration, hors de ce lot) pour
   disposer d'étiquettes approuvables.
4. Ajouter une marque de provenance (réel / fictif) aux données d'exploitation, ou séparer strictement les
   bases, avant tout jeu d'entraînement.
5. Dispatching : choisir un calculateur d'itinéraire et donner des coordonnées aux lieux de chargement avant
   tout ETA ; valider la fenêtre de 12 h. Carburant : valider les seuils P06-C / P9-13 et le délai fournisseur.


## 5. P13-08a — précision des seuils (version v2)

La méthode `predictive-readiness-v2` conserve les seuils de travail et les unités de v1,
mais les décisions utilisent la durée réelle, la médiane des intervalles en microsecondes
(y compris une demi-microseconde) et le ratio exact des engins actifs. L'arrondi à deux
décimales pour les jours et à trois décimales pour la part reste une présentation, jamais
une décision. Une valeur affichée égale au seuil peut donc légitimement être accompagnée
de `met: false` : le motif indique que le seuil est évalué avant arrondi.

Exemples de frontières : 365 jours moins 1 seconde, médiane de 7 jours plus 0,5 µs,
et 399 engins réguliers sur 499 (arrondi à 0,800 mais part réelle inférieure à 0,8).
Les bornes exactes demeurent inclusives. Trois tests de régression sont ajoutés
à `backend/tests_unit/test_predictive_readiness_rules.py`.

Cette correction ne crée aucune route, migration ou permission et ne change ni les règles
de portée RLS ni les données. Le prédictif reste **NON QUALIFIÉ**, sans modèle entraîné.
La qualification des seuils, l'exposition du service et les données représentatives
restent à valider séparément.
