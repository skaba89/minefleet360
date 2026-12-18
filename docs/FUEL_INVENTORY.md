# Carburant — premier parcours de stock

## Parcours livré

1. Un administrateur, responsable des opérations ou responsable carburant crée une cuve rattachée à un site, avec son code, son type (gazole ou essence) et sa capacité en litres.
2. Une réception ajoute une entrée positive au journal. La référence du bon de livraison est unique par cuve. Le verrou de la cuve empêche deux réceptions concurrentes de dépasser sa capacité.
3. Une demande de ravitaillement désigne une cuve, un véhicule, le conducteur actuellement affecté, le volume et, si le véhicule en possède un, le type et la valeur du compteur.
4. La demande réserve immédiatement le volume demandé. Le stock disponible est le solde du journal moins les réservations en attente.
5. Une autre personne approuve ou refuse la demande. L'approbation ajoute la sortie au journal append-only ; le refus libère la réservation. Une personne ne peut pas approuver sa propre demande.

## Intégrité et autorisations

- Les tables sont isolées par tenant via RLS forcée et clés étrangères composites tenant/site.
- Le solde est dérivé des mouvements positifs (réceptions) et négatifs (ravitaillements approuvés) ; aucune colonne de solde modifiable n'est maintenue.
- Les écritures qui affectent une cuve la verrouillent. Les réservations et mouvements sont donc sérialisés pour éviter les stocks négatifs, les doubles sorties et les dépassements de capacité.
- Demandes, décisions et mouvements sont append-only en base. Les opérations importantes sont auditées sans enregistrer le volume ni les données du conducteur dans l'événement d'audit.
- L'accès de lecture est distinct de la gestion des cuves, des réceptions, de la demande et de la décision.

## Périmètre et suites

Les cuves acceptent un seuil bas facultatif. Quand le solde atteint ce seuil, une alerte persistante est créée et le compteur de notifications de l'en-tête est mis à jour. Un administrateur, responsable des opérations ou responsable carburant peut la prendre en compte ; son identité et la date sont conservées. Une réception ou une correction d'inventaire qui ramène le stock au-dessus du seuil clôt automatiquement l'alerte. Un nouveau franchissement crée un nouveau cycle, sans doublon tant que la cuve reste sous le seuil. Les alertes initiales sont aussi créées pour les cuves déjà sous leur seuil lors de la migration.

Un inventaire physique enregistre le solde attendu, la quantité comptée, l'écart, une référence et un motif. L'opération verrouille la cuve, empêche un comptage supérieur à sa capacité et refuse un comptage qui ne couvrirait pas les demandes en attente. L'écart crée, si nécessaire, un mouvement de correction append-only ; l'inventaire reste lui-même immuable et audité.

Le type de carburant est limité au gazole et à l'essence ; les volumes sont en litres. Les compteurs sont liés au type configuré pour la catégorie du véhicule et les valeurs validées doivent rester monotones entre ravitaillements approuvés.

## Consommation et écarts

La demande de ravitaillement permet de marquer un plein complet et exige alors un relevé de compteur. Le calcul porte sur l'intervalle entre deux pleins complets approuvés du même site, carburant et type de compteur. Les sorties approuvées intermédiaires, même sans compteur, sont cumulées. L'indicateur est exprimé en L/100 km pour un compteur kilométrique et en L/h pour un compteur horaire. L'historique antérieur à l'activation de cette saisie ne permet pas de reconstituer les pleins complets.

Après au moins trois périodes précédentes comparables, un taux supérieur à 1,5 fois la médiane des cinq dernières périodes au maximum, ou inférieur à cette médiane divisée par 1,5, est signalé « à examiner », avec son sens (`direction` : `HIGH` ou `LOW`). Ce signal est un indicateur de contrôle, pas une conclusion de fraude ; il peut aussi refléter une charge, un terrain ou une utilisation différente. Les accès limités à un site ne voient que l'historique autorisé pour ce site.

### Examen de la flotte (P06-C)

`GET /fuel/consumption-review` (`fuel.stock.read`, 7 à 90 jours) applique **la même règle** à tous les engins ravitaillés dans la période, sans avoir à ouvrir leurs fiches. Les écarts sont classés par volume estimé, dans les deux sens (filtre `direction`) : litres servis moins ce qu'aurait donné la référence de l'engin sur la même progression du compteur.

Chaque écart indique des faits à vérifier d'abord, tirés des relevés : ravitaillement sans compteur dans la période, période plus courte que la moitié de l'habituelle (le niveau réel du plein pèse alors beaucoup), période plus longue que le double de l'habituelle, écart de même sens à la période précédente. Une consommation trop basse invite d'abord à vérifier qu'aucun ravitaillement ne manque et que le compteur est juste. Ces faits ne désignent ni une cause ni une personne ; aucun conducteur n'est affiché.

La réponse compte aussi les engins **non évalués** : moins de trois périodes comparables, ou pas deux pleins complets avec un compteur en progression. Leur absence de la liste ne signifie pas que leur consommation est normale. Le seuil bas (1,5) est symétrique du seuil haut ; il n'a pas été validé par un exploitant. L'écart lui-même n'est pas enregistré : il est recalculé à chaque lecture.

### Suite donnée à un écart

Une personne ayant `fuel.anomaly.manage` sur le site classe l'écart : expliqué, erreur de saisie, contrôle mécanique à faire ou à surveiller, avec un commentaire d'au moins 10 caractères. Il n'existe **aucun classement « fraude »**. Le registre `fuel_consumption_review` (migration 0109) est en ajout seul : un nouveau classement s'ajoute au précédent, il ne le remplace pas.

- Les écarts sans action restante sont masqués par défaut, leur nombre reste annoncé ; `include_reviewed=true` les affiche. Un « contrôle mécanique à faire » reste affiché tant que l'atelier n'a pas reçu la demande, ou s'il l'a rejetée ou annulée.
- La vérification garde la consommation, la référence et le surplus vus par la personne. Si un ravitaillement approuvé plus tard change ce calcul, l'écart revient dans la liste, « à revérifier ».
- Le classement et sa date sont visibles avec `fuel.stock.read` ; le commentaire et son auteur demandent `fuel.anomaly.read` (la finance ne les voit pas).
- Classer ne corrige aucun relevé et n'ouvre aucun ordre de travail.

### Demande de contrôle à l'atelier

Après un classement « contrôle mécanique à faire », une personne ayant `maintenance.work_order.request` et `fuel.stock.read` sur le site peut créer un ordre de travail depuis l'écart. C'est la création habituelle (`POST /work-orders`, champ facultatif `fuel_gap`), suivie de l'approbation habituelle : rien n'est automatique, l'engin n'est pas immobilisé.

- Le lien est gardé dans `fuel_consumption_work_order` (migration 0110, ajout seul).
- Refus (409) si la période n'est plus un écart, si le classement est différent ou périmé, ou si un ordre de travail est déjà en cours pour cet écart.
- Avec les droits actuels, seul le responsable d'exploitation réunit les deux permissions. Le responsable carburant classe ; il voit que l'atelier est saisi, mais ni le numéro ni l'état de l'ordre, qui demandent `maintenance.work_order.read`.

## Achats fournisseurs

Les fournisseurs sont référencés par site. Une commande indique la cuve destinataire, le volume, le prix unitaire, la devise et une référence unique. La personne qui crée la commande ne peut pas l'approuver elle-même. Une commande approuvée peut être réceptionnée en plusieurs livraisons, sans jamais dépasser le volume commandé ni la capacité de la cuve. Chaque réception possède un bon de livraison unique et alimente le journal de stock dans la même transaction ; elle peut aussi clôturer automatiquement une alerte de stock bas.

Les alertes sont internes à l'application ; les canaux externes (courriel, SMS ou messagerie) ne sont pas encore configurés. L'intégration des pompes reste à construire. Les sorties GPS ne sont pas une mesure de carburant.

## Analyses déterministes (P9-13)

`GET /fuel/dashboard?analysis=true` (`fuel.stock.read`, aucune nouvelle route ni permission, aucune table) ajoute un bloc `analysis` au tableau de bord. Sans ce paramètre, la réponse est inchangée (`analysis: null`) : le calcul, plus coûteux, n'est fait que sur demande (page Carburant, panneau « Analyse de la consommation et des stocks »). Code : `backend/app/fuel/analysis.py` (`method_version` = `fuel-analysis-v1`).

**Aucun appel à un modèle de langage.** Tout est recalculé à chaque lecture à partir des sorties approuvées, du journal de stock et des commandes ; rien n'est enregistré. L'explication en langage naturel par l'IA viendra après qualification de la passerelle IA.

### Vocabulaire et usage

- Un résultat hors de l'habituel est un **écart**, une **anomalie à vérifier** : jamais une fraude, jamais une conclusion sur une personne. Aucun conducteur n'apparaît dans la réponse.
- Un écart peut venir d'une charge, d'un terrain, d'une activité différente, d'un relevé de compteur faux ou d'un ravitaillement non saisi.
- Le traitement d'un écart reste celui de l'examen de la flotte (P06-C) : classement, éventuel contrôle à l'atelier. La règle « 1,5 × médiane » de P06-C et le score robuste ci-dessous sont deux lectures distinctes ; elles peuvent ne pas signaler les mêmes périodes.

### Méthodes

| Analyse | Méthode | Effectif minimal | Sous le minimum |
| --- | --- | --- | --- |
| Écart par engin | Chaque période entre deux pleins complets terminée dans la période du tableau de bord est comparée aux périodes précédentes **du même engin** (même site, carburant, compteur ; 12 au plus) : score robuste = (valeur − médiane) / (1,4826 × écart absolu médian) | 6 périodes antérieures | `INSUFFICIENT_DATA`, effectif affiché, aucun score |
| Écart par site | Volume distribué sur les 7 jours précédant la fin de la période, comparé aux 12 semaines précédentes au plus (semaines complètes postérieures à la première sortie du site ; une semaine sans sortie compte pour 0) | 6 semaines | `INSUFFICIENT_DATA` |
| Prévision par cuve | Moyenne journalière des sorties sur 28 jours. **Évaluation temporelle** : on l'apprend sur 28 jours passés et on la compare aux 7 jours suivants, en remontant semaine par semaine (4 essais au plus) ; aucun essai n'utilise de jour postérieur à sa semaine de test. Erreur = Σ \|prévu − réel\| / Σ réel sur les essais | 2 essais, soit 42 jours depuis le premier mouvement de la cuve | `INSUFFICIENT_DATA` (jours d'historique affichés) ; `NO_RECENT_CONSUMPTION` si aucune sortie sur 28 jours |
| Réapprovisionnement | Voir ci-dessous | prévision `AVAILABLE` | `NOT_COMPUTED` |

Seuils de travail (renvoyés dans `analysis.parameters`) : score robuste au-delà de ±3,5 (seuil usuel du « score z modifié » d'Iglewicz et Hoaglin) ; dispersion plancher de 5 % de la médiane, pour qu'un historique très régulier (écart absolu médian nul) ne signale pas le moindre écart ; erreur de prévision au-delà de 50 % signalée « prévision peu fiable » (`high_error`). **Aucun de ces seuils n'a été validé par un exploitant.**

La prévision donne la consommation journalière moyenne et une fourchette « moyenne × (1 ± erreur mesurée en test) » ; si l'erreur n'est pas mesurable (aucune sortie pendant les semaines de test), la fourchette est de ±100 %. On en déduit le stock théorique à 7 jours (il peut être négatif : rupture estimée avant 7 jours) et la couverture en jours (stock disponible / consommation), avec la même fourchette. Le jour en cours n'entre pas dans le calcul ; les jours sont des jours UTC.

### Suggestion de réapprovisionnement

Calcul explicable, **jamais une commande** : rien n'est créé, approuvé ni envoyé à un fournisseur.

1. Stock de sécurité = seuil bas de la cuve s'il est renseigné, sinon 0.
2. Consommation pendant le délai = consommation haute de la fourchette × délai d'approvisionnement.
3. Point de commande = stock de sécurité + consommation pendant le délai.
4. Position de stock = stock disponible (solde moins demandes en attente) + reste à livrer des commandes approuvées de la cuve. Ce reste n'est compté que si la personne a `fuel.purchase.read` sur le site ; sinon `incoming_liters` vaut `null`.
5. Position ≤ point de commande : `REORDER_SUGGESTED`, volume suggéré = capacité − stock attendu à la livraison (position − consommation moyenne × délai, au moins 0), jamais plus que la capacité, arrondi au litre inférieur. Sinon `NOT_NEEDED`, avec le nombre de jours avant d'atteindre le point de commande à la consommation moyenne.

Le délai d'approvisionnement (`lead_time_days`, 1 à 60 jours, **3 jours par défaut : valeur de travail**) doit être remplacé par le délai réel du fournisseur ; il est saisissable dans la page.

### Synthèses

- Par engin (100 lignes au plus, écarts d'abord ; `vehicles_total` donne le nombre réel) : volume et nombre de ravitaillements approuvés dans la période, périodes évaluées / terminées dans la période, nombre d'écarts, détail de la dernière période (valeur, médiane, écart absolu médian, effectif, score).
- Par site : volume distribué, engins ravitaillés, évalués, avec écart, à l'historique insuffisant (un engin ravitaillé sur plusieurs sites n'est compté évalué qu'une fois, sur son site d'affectation), nombre de cuves, stock disponible, contrôle hebdomadaire.
- Par cuve : stock disponible, prévision, essais de test (dates, prévu, réel), couverture, suggestion.

### Isolation et droits

Toutes les lectures sont filtrées par société (RLS forcée) et par les sites de la permission `fuel.stock.read` ; un engin n'apparaît que s'il est affecté à un site autorisé (même règle que la fiche de consommation). Un `site_id` d'une autre société ou hors portée renvoie 404 ; un rôle sans lecture carburant reçoit 403. Tests : `backend/tests/test_fuel_analysis.py` (dont société étrangère, site hors portée, filtre de site) et `backend/tests_unit/test_fuel_analysis_rules.py`.

### Limites

- La consommation par engin dépend des pleins complets avec relevé de compteur ; sans eux, pas d'analyse. L'historique antérieur à cette saisie n'est pas reconstituable.
- Le volume d'un site varie avec la production (tonnage, nombre d'engins actifs) : l'analyse ne normalise pas par l'activité. Un écart de site invite à regarder l'activité avant tout.
- Les engins ne sont pas comparés entre eux (catégories et usages différents) : seulement à leur propre historique.
- La prévision est une moyenne mobile : elle ne connaît ni le planning de production, ni la saisonnalité (saison des pluies), ni les arrêts programmés. Sa précision n'a été mesurée que sur des données fictives : **NON QUALIFIÉE** sur données réelles.
- Le délai fournisseur, le stock de sécurité et les seuils statistiques sont des valeurs de travail à arbitrer par l'exploitant.
