# Objectifs par site (FINAL99 P7, lot 17)

Un objectif est une valeur cible **saisie** par un responsable autorisé, pour un site et un indicateur du tableau de
bord ([INDICATORS.md](INDICATORS.md)). L'application n'en propose aucun : sans saisie, l'écran affiche « Objectif non
défini ». Aucune valeur n'est approuvée par l'application ; les cibles relèvent de l'exploitant.

## Indicateurs et unités

| Code | Indicateur | Unité imposée | Durée de référence |
|---|---|---|---|
| `TECHNICAL_AVAILABILITY` | Disponibilité technique | % (0 à 100) | — |
| `MTBF` | Temps moyen entre pannes | h | — |
| `MTTR` | Délai de remise en service | h | — |
| `UTILIZATION` | Utilisation des engins | % (0 à 100) | — |
| `PRODUCTIVITY` | Productivité | t/h | — |
| `CYCLE_TIME` | Temps de rotation | min | — |
| `FUEL_DISTRIBUTED` | Carburant distribué | L | 7, 30 ou 90 jours |
| `OPERATING_COST` | Coût d'exploitation | devise ISO saisie | 7, 30 ou 90 jours |

Un total (litres, coût) dépend de la durée de la période : son objectif porte une durée de référence et n'est comparé
qu'à une période de même durée. La qualité des données n'a pas d'objectif : elle contrôle l'état présent. L'unité est
contrôlée par l'API et par une contrainte de la base (`ck_site_objective_unit`).

## Versions

- Chaque saisie crée une **version** (ajout seul, trigger `append_only`) : définition (valeur, unité, sens souhaité
  « hausse » ou « baisse », durée de référence, fin facultative) ou retrait. Motif obligatoire ; auteur et date
  enregistrés ; événement d'audit `site.objective.create`.
- La version la plus récente dont la date d'effet est atteinte fait foi, jusqu'à sa fin éventuelle.
- La date d'effet n'est **jamais passée** (`OBJECTIVE_RETROACTIVE`) : l'objectif en vigueur à un instant passé ne
  change plus. Vide, elle vaut l'instant de la saisie.
- Concurrence : la saisie porte `expected_version` (dernière version lue). Deux saisies simultanées : l'unicité
  `(société, site, indicateur, version)` en garde une, l'autre reçoit 409 `VERSION_CONFLICT`.

## Droits

| Permission | Rôles | Règle supplémentaire |
|---|---|---|
| `site.objective.read` | TENANT_ADMIN, DIRECTION, OPS_MANAGER, DISPATCHER, WORKSHOP_CHIEF, FUEL_MANAGER, HSE, FINANCE, AUDITOR | chaque objectif n'est rendu que si le compte lit **son** indicateur sur le site |
| `site.objective.manage` | TENANT_ADMIN (société), OPS_MANAGER (société ou site) | idem : on ne fixe pas la cible d'un indicateur que l'on ne lit pas |

Lecture de l'indicateur : fiabilité `maintenance.reliability.read`, rotation `dispatch.indicators.read`, carburant
`fuel.stock.read`, coût `cost.vehicle.read`. La productivité exige les deux premières, comme son tonnage. En
conséquence, TENANT_ADMIN ne fixe aujourd'hui que le carburant distribué. Site d'une autre société, hors portée ou
inconnu : 404 identiques. Isolation par RLS (`site_objective`, SELECT et INSERT seulement).

## Tableau de bord

Avec un site choisi, chaque tuile concernée ajoute une ligne factuelle : « Objectif : 90 % (hausse souhaitée) ;
écart : +5 point(s) ». Pas de couleur ni de verdict. Aucun écart si :

- aucun objectif sur toute la période : « Objectif non défini » ;
- l'objectif est défini, modifié, retiré ou expiré **pendant** la période (`CHANGED_DURING_PERIOD`) ; l'objectif en
  vigueur à la fin de la période est alors cité pour information (`in_force_at_end`), sans écart ;
- la donnée manque ou est incomplète (coût minimum) ;
- les unités ou devises diffèrent (aucune conversion) ;
- la durée de référence d'un total diffère de la période affichée.

Tous sites confondus, aucun objectif n'est affiché : un objectif vaut pour un site.

Conséquence voulue : un objectif saisi aujourd'hui n'apparaît comme « en vigueur sur la période » qu'une fois la
période affichée entièrement postérieure à sa date d'effet (7, 30 ou 90 jours). Avant, la tuile dit « Objectif non
défini » (période achevée avant la saisie) ou « Objectif modifié pendant la période ». Comparer toute la période à une
cible qui n'en couvrait qu'une partie tromperait ; le propriétaire peut choisir l'autre règle (cible en vigueur à la
fin de la période).

## API

- `GET /sites/{site_id}/objectives` : objectif en vigueur et historique, par indicateur lisible.
- `POST /sites/{site_id}/objectives` : nouvelle version.
- `GET /sites/{site_id}/objectives/evaluation?from=&to=` : par indicateur, `NOT_DEFINED`, `DEFINED` (avec l'objectif)
  ou `CHANGED_DURING_PERIOD`, et l'objectif en vigueur à la fin ; aucun écart calculé côté serveur.

Écran : `/objectifs-sites` (lien depuis le tableau de bord ; pas encore d'entrée de menu).

## Limites

- Pas d'objectif « tous sites » ni par engin ; pas de mois civil.
- Le retour arrière de la migration 0112 détruit l'historique des objectifs (refusé hors local, test et CI).
- Cibles fictives dans les tests ; aucune validation par un exploitant.
