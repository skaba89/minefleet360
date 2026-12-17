# Dispatch : limites statistiques et règles de recommandation (lot 13)

Ce document décrit ce que calculent les temps de rotation par trajet et l'aide au choix d'un engin, et
surtout ce qu'ils ne disent pas. Les seuils cités sont des **valeurs de travail** à faire valider par
l'exploitation ; aucun n'est une norme approuvée.

## 1. Temps de rotation par trajet (`GET /dispatch-indicators/cycles`)

Code : `backend/app/dispatch/cycle_statistics.py`. Statistique descriptive, sans prédiction.

| Règle | Valeur actuelle | Effet |
|---|---|---|
| Durée d'une rotation | fin du déchargement − début du chargement, rotations `COMPLETED` dont le déchargement tombe dans la période | une rotation commencée avant la période compte si elle finit dedans |
| Trajet | même site, même lieu de départ, même lieu d'arrivée | deux trajets ne sont jamais mélangés |
| Rotations écartées | durée < `MF_ROTATION_MIN_CYCLE` (5 min par défaut), et **toujours** celles de durée nulle | annoncées dans `excluded_short`, jamais silencieuses |
| Échantillon minimal | 10 rotations retenues par trajet (`MINIMUM_ROTATIONS`) | en dessous : médiane, quartiles et nombre d'inhabituelles valent `null` (« Pas assez de rotations pour conclure ») |
| Durée habituelle | médiane, avec 1er et 3e quartiles | robuste à quelques valeurs extrêmes |
| Rotation inhabituelle | durée > Q3 + 1,5 × (Q3 − Q1) **et** > 1,5 × médiane | les deux conditions : un trajet très régulier ne signale pas quelques minutes de plus |
| Liste détaillée | les 20 plus éloignées de la médiane ; total complet dans `unusual_total` | |

### Ce qu'une rotation inhabituelle n'est pas

Une rotation inhabituelle est un **fait à examiner**, jamais une faute constatée : aucune cause n'est
avancée, aucun conducteur ni engin n'est renvoyé, rien n'est déclenché. Attente au chargement, panne,
détour, consigne de sécurité ou étape saisie en retard sont autant d'explications possibles.

### Limites connues

- **Saisies tardives** : les horodatages viennent des événements de mission. Un déchargement déclaré
  des heures plus tard allonge la rotation ; elle apparaît alors « inhabituelle » (ce qui est voulu :
  elle mérite un contrôle) sans fausser la médiane. Une saisie terrain différée (hors ligne) peut
  arriver après la consultation : les chiffres d'une période passée peuvent donc encore changer.
- **Trajet ≠ conditions identiques** : un même couple départ → arrivée peut mêler des catégories
  d'engins, des matériaux ou un tracé modifié pendant la période (jusqu'à 92 jours). Réduire la période
  ou filtrer par site limite ce mélange ; une séparation par catégorie d'engin est une évolution à arbitrer.
- **Petit nombre d'engins** : dix rotations d'un seul camion décrivent ce camion, pas le trajet.
- **Fuseaux** : tout est stocké et comparé en UTC ; les bornes de période doivent porter un fuseau
  (sinon 422) et l'écran affiche les dates au fuseau du site.
- **Isolation** : requête filtrée par tenant (en plus de la RLS) et par les sites de l'appelant ; un site
  hors portée donne un résultat vide.
- L'indicateur voisin « Temps de rotation » (`/dispatch-indicators`, `avg_cycle_seconds`) est une
  **moyenne** tous trajets confondus qui inclut les rotations trop courtes (comptées à part dans
  `short_cycles`) : il est plus sensible aux valeurs extrêmes que la médiane par trajet. Le changer est
  une décision du propriétaire (voir la PR du lot 13).

## 2. Aide au choix d'un engin (composition interne)

Code : `smart_pool.py` (vivier), `smart_eta.py` (preuve d'itinéraire), `smart_ranking.py` (classement),
`smart_recommendations.py` (composition).

### Qui peut être suggéré

Seule une affectation qui passe **toutes** ces règles, au moment du calcul :

- l'appelant a `dispatch.mission.create` **et** `assignment.vehicle_assignment.read` sur le site ;
  le site est actif et dans sa portée ;
- affectation `ACTIVE`, commencée, non terminée, du site demandé ;
- aucune mission non terminée (planifiée, affectée, en cours, suspendue) n'occupe l'engin ou le conducteur ;
- conformité à l'instant : engin `AVAILABLE` (donc ni en maintenance, ni immobilisé, ni hors service),
  conducteur `ACTIVE` (donc ni suspendu, ni indisponible), permis, habilitation et documents valides ;
- engin et conducteur sont sur le site de l'affectation : la base refuse tout changement de site tant
  qu'une affectation est ouverte (déclencheur `tg_site_change_guard`) ;
- une estimation de trajet unique, du même tenant, site, engin et destination, récente (≤ 2 min),
  horodatée avec fuseau et cohérente. Pas d'estimation fiable : pas de suggestion.

### Classement et explication

Temps de trajet vérifié le plus court, puis identifiant stable. Le temps d'inactivité n'est **pas
mesuré** : il ne départage personne, et la suggestion le dit. Chaque suggestion porte des raisons
lisibles (`reasons`) : vivier vérifié, temps de trajet arrondi à la minute supérieure, âge de la
position, limite sur l'inactivité, rappel de validation humaine.

### Validation humaine

`requires_human_validation` vaut toujours vrai. Ces fonctions ne créent ni affectation, ni mission,
ni réservation, et n'écrivent rien en base ; les gardes de création de mission restent seules juges.

## 3. Route de suggestions (`GET /sites/{site_id}/dispatch/suggestions`, P8-13)

Code : `backend/app/dispatch/suggestions.py`. Lecture seule, permission `dispatch.mission.create`
(OPS_MANAGER tenant ou site, DISPATCHER site) ; le vivier exige en plus
`assignment.vehicle_assignment.read` sur le site.

- **Cloisonnement** : site d'un autre tenant, inexistant ou hors portée → 404 indiscernable ; rôle sans
  la permission → 403.
- **Contenu** : les affectations du vivier (§ 2), chacune avec ses raisons lisibles, les contraintes
  vérifiées (`constraints_met`), celles que le calcul ne vérifie pas (`constraints_not_evaluated` :
  capacité de charge, restrictions de piste, temps de trajet, inactivité) et
  `requires_human_validation: true`. Les affectations en cours du site non retenues sont listées dans
  `excluded` avec leurs motifs (mission en cours, engin indisponible ou immobilisé, conducteur
  suspendu, permis, habilitation, documents).
- **Aucune écriture** : ni affectation, ni mission, ni journal d'audit. Dans l'écran « Missions de
  transport », le bouton « Reprendre dans le formulaire » ne fait que pré-remplir l'affectation du
  formulaire « Nouvelle mission » ; la création reste un clic explicite.
- **Classement** : depuis P9-14, la route classe ses suggestions (§ 4). `eta_seconds` reste `null`
  (raison dans `eta_unavailable_reason`) : aucun calculateur d'itinéraire fiable n'est branché, donc
  `recommend_from_pool` (classement par temps de trajet, § 2) n'est toujours pas appelé.

## 4. Classement des suggestions (P9-14)

Code : `backend/app/dispatch/suggestion_ranking.py` (règle pure, testée sans base) et
`backend/app/dispatch/suggestions.py` (chargement des faits). Toujours en lecture seule : la route
n'affecte rien, ne crée ni mission ni réservation, n'écrit aucun journal ; l'écran affiche le rang, le
rang de référence, les raisons et « Validation humaine requise ».

### Filtres (inchangés, pas des critères de tri)

Disponibilité de l'engin et du conducteur, permis, habilitations, restrictions HSE (immobilisation,
suspension), documents réglementaires, absence de mission non terminée : règles du vivier (§ 2, § 3).
Un candidat qui ne les respecte pas n'est jamais classé ; il figure dans `excluded` avec ses motifs.

### Clé de tri (ordre lexicographique, premier critère discriminant gagnant)

| # | Critère | Source | Si la donnée manque |
|---|---|---|---|
| 1 | Capacité de charge | `vehicle.rated_payload_kg` comparée au paramètre facultatif `payload_kg` (charge prévue saisie par le régulateur) | Sans `payload_kg` : ne départage pas, « non vérifiée (aucune charge prévue saisie) ». Capacité de l'engin non renseignée : « non vérifiée », classée après les capacités suffisantes. Capacité insuffisante : écartée (`excluded`, motif chiffré) |
| 2 | Distance à vol d'oiseau | dernière position GPS de l'engin (`fleet_gps_position`) relevée au plus tard maintenant, et point de référence du site (`site.location`) ; formule de haversine (`gps_history.haversine_m`) | Distance inconnue, classée **après** toute distance connue, jamais estimée. Motif exposé (`distance_unavailable_reason`) : pas de point de référence, aucune position, position de plus de 2 min (seuil existant `gps_history.FRESH`), position relevée sur un autre site, horloge de l'équipement suspecte (`clock_skew_suspect`), lecture GPS non autorisée (`fleet.vehicle.read` absent sur le site) |
| 3 | Charge de travail récente | missions non annulées de l'engin **ou** du conducteur dont le début prévu tombe dans les 12 dernières heures (valeur de travail, `RECENT_WINDOW`) ; aucune n'est en cours (filtre) | — (toujours calculable) |
| 4 | Numéro de parc normalisé, puis identifiant d'affectation | `vehicle.fleet_number_norm` | — (départage stable) |

Chaque suggestion expose `rank`, `baseline_rank`, `distance_m`, `gps_age_seconds`,
`rated_payload_kg`, `capacity`, `recent_missions` et `criteria` : pour chaque critère, sa valeur, s'il
est vérifié (`verified`) et s'il sert au rang (`used_for_ranking`). Les critères non vérifiés (capacité,
distance, temps de trajet, inactivité, restrictions de piste) sont aussi listés dans
`constraints_not_evaluated`.

### Ce que le classement ne fait pas

- **Pas de temps de trajet** : `eta_seconds` vaut toujours `null`. Une distance à vol d'oiseau ou une
  vitesse GPS instantanée ne donnent pas un temps de trajet fiable (règle de `smart_eta`), et aucun
  itinéraire routier n'est calculé. Les segments du graphe de pistes minières restent des brouillons.
- **Distance au point de référence du site, pas au point de chargement** : les lieux du site
  (`site_location`) n'ont pas de coordonnées. La distance est un indicateur grossier de proximité, pas
  une distance de trajet.
- **Pas de position inventée** : une position ancienne, d'un autre site ou d'horloge suspecte n'est
  jamais utilisée ni extrapolée.
- **Vivier borné** : 100 affectations au plus (par identifiant) avant classement.

### Stratégie de référence

« Premier engin disponible par numéro de parc » : ordre lexical du numéro de parc normalisé, puis
identifiant d'affectation (« CAM-2 » vient après « CAM-10 »). Chaque suggestion porte son rang dans cette
référence (`baseline_rank`) ; `baseline_comparison` indique combien de suggestions changent de rang.
Le test `backend/tests_unit/test_dispatch_suggestion_ranking.py` compare les deux ordres sur un jeu
fictif construit dans le test. **Aucun gain opérationnel n'est mesuré ni annoncé** : un écart de rang
n'est pas un gain ; le mesurer demanderait des données d'exploitation réelles (temps d'attente, temps à
vide) et une expérimentation que ce lot ne fait pas.

### Tests

- `backend/tests_unit/test_dispatch_suggestion_ranking.py` : règle pure, comparaison à la référence,
  déterminisme, capacité.
- `backend/tests/test_dispatch_suggestions_ranking.py` : classement par la route, fraîcheur GPS
  (ancienne, autre site, horloge suspecte, absente, sans point de référence), capacité, charge récente,
  cloisonnement tenant, aucune écriture.
- `backend/tests/test_dispatch_suggestions_route.py` : contraintes, exclusions, 404/403 (P8-13).
- `frontend/src/pages/DispatchSuggestions.test.tsx` : rang, référence, raisons, validation humaine,
  charge prévue transmise sans soumettre la mission.

### Reste à faire

Brancher un calculateur d'itinéraire fiable pour estimer un temps de trajet ; donner des coordonnées
aux lieux du site pour mesurer la distance au point de chargement ; faire valider la fenêtre de 12 h et
l'ordre des critères par l'exploitation ; mesurer un éventuel gain sur données réelles.
