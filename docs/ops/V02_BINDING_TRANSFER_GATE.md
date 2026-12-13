# V02 — Association capteur-roue et transfert entre sites

État : modèle choisi et testé en développement (P04-B, migration 0107). **Non essayé en recette ni sur le terrain.** Aucun déploiement n'est autorisé par ce document.

## Modèle

Une association relie un capteur, un engin, une position et, s'il est suivi, le pneu monté, sur `[valid_from, valid_to[`.

- `site_id` est le site au moment de la pose. Il ne change jamais.
- Tant que l'association est ouverte, capteur, engin et pneu doivent être du même site. Un changement de site est refusé : `409 WHEEL_BINDING_OPEN`.
- Après clôture, l'équipement peut changer de site et l'historique reste tel quel.
- Aucun chevauchement n'est possible pour un capteur, une position ou un pneu (0101).
- Une ligne ne change qu'une fois, à sa clôture, et n'est jamais supprimée. La base l'impose, y compris au propriétaire des tables.

Les clés étrangères par société et la RLS sont inchangées.

## API

| Route | Permission |
|---|---|
| `GET /api/v1/iot/wheel-bindings?sensor_id=&vehicle_id=&at=` | `iot.registry.read` |
| `POST /api/v1/iot/wheel-bindings` | `iot.binding.manage` |
| `POST /api/v1/iot/wheel-bindings/{id}/close` | `iot.binding.manage` |

`iot.binding.manage` : administrateur de société, responsable d'exploitation, chef d'atelier. Chaque ouverture et chaque clôture est auditée avec son auteur.

- Le site et le pneu sont déduits des fiches, jamais reçus.
- `replace: true` clôt au même instant les associations ouvertes du capteur, de la position et du pneu, dans la même transaction.
- Le démontage d'un pneu clôt l'association qui le désigne (`TYRE_DISMOUNTED`).
- L'ouverture exige le provisionnement IoT de la société ; la clôture reste toujours possible.

## Écran

« Équipements IoT », bouton « Voir l’historique » d'un capteur : roue équipée, pose, dépose et poses précédentes. Les heures saisies sont celles du site.

## Dates

- Ni pose ni dépose dans le futur.
- Pose antidatée de 7 jours au plus, car elle rattache à l'engin des mesures déjà reçues. **Cette durée est un choix technique à confirmer par l'exploitation.**
- Dépose antidatée sans limite : un capteur perdu depuis longtemps doit pouvoir être clos à la vraie date. Les mesures postérieures ne sont alors plus rattachées à un engin.
- Saisie erronée : clore avec le motif `ENTRY_ERROR`, juste après la pose.

## Limites

- Monter un pneu sous un capteur déjà associé ne complète pas l'association : la clore et la rouvrir.
- Réformer un engin ne clôt pas ses associations.
- Le transfert d'un capteur d'un site à l'autre n'a pas encore d'écran ni de route.

## Retour arrière

`downgrade 0106` est refusé hors local, test et CI. Même en test, PostgreSQL le refuse si une association close désigne un équipement transféré depuis.
