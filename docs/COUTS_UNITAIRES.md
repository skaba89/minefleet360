# Coûts unitaires par engin — règles de calcul

Lot 12 (FINAL99 phase 7). Complète `docs/LIVRAISON_COUT_COMPLET.md` (méthodes du coût complet) et
`docs/INDICATORS.md` (définitions communes). Code : `backend/app/costs/service.py` ; tests :
`backend/tests/test_unit_costs.py`, `backend/tests/test_costs.py`.

## Formule

Coût par km, par heure moteur, par tonne, par mission = **coût complet de l'engin sur la période / grandeur
mesurée sur la même période**, arrondi au centime (`Decimal`, jamais de flottant), dans la devise unique du total.

| Grandeur | Mesure |
|---|---|
| km | progression de l'odomètre entre relevés de la période, coupée à chaque remise à zéro ; une baisse n'est jamais comptée |
| heures | même règle sur l'horamètre |
| tonnes | pesées valides (pont-bascule, ou saisie dégradée approuvée) des rotations terminées déchargées dans la période |
| missions | missions dont l'événement « terminée » tombe dans la période |

Période : `[début, fin)` en instants UTC. Dépenses horodatées (sorties de carburant, de pièces, relevés, pesées) :
rattachées par leur instant. **Main-d'œuvre** (saisie à la journée) : une journée appartient à la période qui
contient son minuit UTC. Deux périodes contiguës, coupées à n'importe quelle heure, ne comptent donc jamais deux
fois la même journée (défaut corrigé : une coupure en cours de journée la comptait dans les deux).

## Cas « non calculable » (valeur absente, jamais zéro)

| Cas | Résultat |
|---|---|
| Aucune dépense enregistrée sur la période | aucun coût unitaire (le coût est inconnu, pas nul) |
| Total « Données insuffisantes » (aucun montant exploitable, ou devises multiples sans conversion) | aucun coût unitaire |
| Grandeur nulle ou négative (moins de deux relevés, compteur remis à zéro, aucune pesée valide, aucune mission) | coût unitaire correspondant absent |
| Une rotation terminée de la période sans pesée valide (absente, annulée ou dégradée en attente d'approbation) | **coût par tonne absent** : le tonnage connu n'est qu'un minimum, le diviser surestimerait le coût |
| Appelant sans `dispatch.indicators.read` sur le site de l'engin | tonnes à 0 et coût par tonne absent (l'écran affiche « tonnage non autorisé ») |

Total « Partiel » (une composante non valorisée) : le coût unitaire est fourni mais c'est **un minimum** ; l'écran
l'affiche suivi de « (minimum) ». Total « Estimé » (carburant ou pneus imputés) : coût unitaire estimé.

## Droits

`cost.vehicle.read` donne le coût complet. Le tonnage relève des indicateurs dispatch : il n'est servi, comme dans
la fiabilité et les sous-traitants, que sur les sites où l'appelant détient aussi `dispatch.indicators.read`. Le
coût par tonne permettrait de retrouver le tonnage (total / coût par tonne) : il suit la même règle. Défaut corrigé :
le chef d'atelier (`WORKSHOP_CHIEF`), qui lit le coût complet sans lire les pesées, recevait le tonnage.

## Limites

- Faute de champ nullable dans le contrat d'API, un tonnage non autorisé est transmis à `0.000` : seul l'écran le
  distingue d'une mesure nulle. Rendre `tonnes` nullable exige de régénérer `frontend/src/api/schema.d.ts`.
- Aucun motif n'accompagne un coût par tonne absent pour tonnage incomplet (pas de champ dédié ; la liste
  `missing` décrit les éléments de coût et est reprise par d'autres calculs).
- La progression entre le dernier relevé d'une période et le premier de la suivante n'est comptée dans aucune :
  avec des relevés rares, coûts par km et par heure surestimés (voir `docs/INDICATORS.md`).
- Le prix du carburant est la moyenne pondérée des livraisons jusqu'à la fin de la période demandée : la somme des
  coûts mensuels peut différer du coût d'un trimestre.
- Les heures moteur supérieures au temps écoulé sont écartées par la fiabilité, pas par le coût complet ; la saisie
  les refuse au-delà de 5 % (contrôle de vraisemblance des relevés).
- Les journées de main-d'œuvre sont des dates locales du site rattachées au minuit UTC ; l'historique est en mois
  civils UTC.
- Autres coûts (amortissement de l'engin, sous-traitance, assurances, location) non modélisés.
- Règles vérifiées sur données fictives ; aucune validation par un exploitant ni par la finance.
