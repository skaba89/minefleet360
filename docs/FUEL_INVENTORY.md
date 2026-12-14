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
