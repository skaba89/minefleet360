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
- **Pas de classement** : aucun calculateur d'itinéraire fiable n'est branché, donc
  `recommend_from_pool` (classement par temps de trajet) n'est pas appelé. L'ordre rendu (identifiant
  d'affectation) ne porte aucune priorité, `rank` et `eta_seconds` valent `null`, et la réponse le dit.
- **Reste à faire** : brancher un calculateur d'itinéraire pour classer ; comparer à une stratégie de
  référence (ordre d'arrivée) — le service n'en calcule aucune, aucun gain n'est donc annoncé ;
  vérifier la capacité dès qu'une mission portera une charge prévue.
