# Indicateurs industriels : définitions

Une définition par indicateur, la même dans tous les écrans. `backend/tests/test_indicator_consistency.py` vérifie
l'accord entre modules pour les heures, le tonnage et la productivité. Une donnée absente donne « inconnu », jamais zéro.

## Grandeurs mesurées

| Grandeur | Définition | Code |
|---|---|---|
| Km, heures moteur | progression entre relevés de la période ; une remise à zéro coupe le calcul, même vers une valeur supérieure ; rien hors des relevés | `fleet.contracts.metered_progress` |
| Tonnage mesuré | pesées valides (pont-bascule, ou saisie dégradée approuvée) des rotations **terminées**, à la date de déchargement | `dispatch.contracts.measured_loads` |
| Litres | sorties de carburant approuvées, à la date de demande | `costs.service`, `fuel.dashboard` |

## Indicateurs

| Indicateur | Calcul | Écran |
|---|---|---|
| Disponibilité technique | (durée de service − immobilisation atelier) / durée de service, sur une période | Fiabilité, Sous-traitants |
| Part du parc disponible | engins au statut « disponible » / parc, **à l'instant** | Tableau de bord |
| Immobilisation | union des arrêts d'atelier, sans double compte | Fiabilité |
| MTBF | (durée de service − immobilisation) / pannes ; variante en heures moteur | Fiabilité, Sous-traitants |
| MTTR | moyenne (clôture − signalement) des pannes clôturées dans la période | Fiabilité, Sous-traitants |
| Utilisation | heures moteur / temps disponible sur la plage des relevés | Fiabilité |
| Productivité | tonnage mesuré / heures moteur, engins ayant les deux | Fiabilité, Sous-traitants |
| Temps de rotation | moyenne (déchargement − début du chargement) des rotations terminées | Indicateurs dispatch |
| Durée habituelle d'un trajet | médiane des temps de rotation du même trajet (départ et arrivée), avec 1er et 3e quartiles ; rien sous 10 rotations ; rotations trop courtes (et toujours celles de durée nulle) écartées et annoncées ; voir [DISPATCH_STATISTIQUES_ET_RECOMMANDATIONS.md](DISPATCH_STATISTIQUES_ET_RECOMMANDATIONS.md) | Indicateurs dispatch |
| Rotation inhabituelle | durée supérieure au 3e quartile + 1,5 écart interquartile **et** à 1,5 fois la médiane du trajet ; fait à examiner, sans cause avancée ni conducteur nommé | Indicateurs dispatch |
| Consommation | litres entre deux pleins complets / progression du compteur (L/100 km ou L/h) | Carburant |
| Coût par km, heure, tonne, mission | coût complet de la période / grandeur mesurée ; absent sans dépense enregistrée | Coût complet |
| Coût d'un pneu par km, heure | (achat + réparations) / usage du pneu depuis sa pose | Pneus |

La disponibilité technique et la part du parc disponible répondent à deux questions différentes : elles peuvent
légitimement différer.

## Tableau de bord

L'accueil reprend ces indicateurs sur 7, 30 ou 90 jours (`frontend/src/components/PeriodIndicators.tsx`), en appelant
les mêmes routes que les écrans détaillés : les chiffres ne peuvent pas diverger pour une même période. Chaque tuile
exige la permission de son module ; un tiret et une raison remplacent toute donnée absente ou en échec. Les comptages
instantanés (parc, missions, incidents, capteurs) restent au-dessus et en dessous, inchangés.

**Comparaison** (case à cocher, décochée par défaut car elle double les calculs) : la période de même durée qui précède
immédiatement, sans trou ni chevauchement. Les pourcentages s'écartent en points, les autres grandeurs en valeur et en
pourcentage. Aucun écart n'est affiché si l'une des périodes manque de données, si un coût est un minimum ou si la
devise change ; une référence nulle ne donne pas de pourcentage. L'écran ne dit pas si une hausse est bonne ou mauvaise.
La qualité des données contrôle l'état présent : elle n'est pas comparée ici ; son historique a sa propre
comparaison ([DATA_QUALITY.md](DATA_QUALITY.md)). Les mois, trimestres et années civils, de
durées inégales, ne sont pas proposés. Les données sont arrêtées aux cinq dernières minutes rondes.

**Cockpits par rôle** (P9-23) : mêmes routes, regroupées par rôle, avec source et définition par carte
([COCKPITS.md](COCKPITS.md)).

**Rapports périodiques** (P9-21) : mêmes chiffres par rapport et par section, export CSV et impression
([REPORTS.md](REPORTS.md)).

**Objectifs par site** (lot 17) : saisis par un responsable, jamais proposés ; avec un site choisi, chaque tuile donne
la cible et l'écart, ou « Objectif non défini », sans jugement ([OBJECTIFS_SITES.md](OBJECTIFS_SITES.md)).

## Différences voulues

- **Revenus** : le tonnage facturable suit la date de **pesée**, celle du ticket. Il peut différer du tonnage produit
  sur une période courte.
- **Site** : le coût et la fiabilité suivent le site actuel de l'engin ; les indicateurs dispatch, celui de la mission.
- **Litres par site** : le tableau carburant suit le site de la sortie ; le coût complet, celui de l'engin.

## Limites connues

- La progression entre le dernier relevé d'une période et le premier de la suivante n'est comptée dans aucune des
  deux. Avec des relevés rares, les coûts par km et par heure sont surestimés, surtout dans l'historique mensuel.
- Un engin qui roule sans sortie de carburant saisie garde un coût de carburant nul : l'oubli n'est pas détecté.
- Un coût unitaire calculé sur un total « Partiel » est un minimum.
- La fiabilité écarte les heures moteur supérieures au temps écoulé ; le coût complet ne les écarte pas.
- Définitions contrôlées sur données fictives ; aucune validation par un exploitant.
