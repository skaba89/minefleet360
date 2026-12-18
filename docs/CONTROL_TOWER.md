# Tour de contrôle — signaux ouverts (FINAL99 P03-A)

Écran `/tour-de-controle`, API `GET /api/v1/control-tower/signals`, code `backend/app/control_tower/`.

La tour **lit** les signaux encore ouverts des modules existants. Elle ne crée ni table, ni copie, ni second
circuit : la prise en compte, l'affectation et la clôture restent dans le module d'origine, vers lequel chaque
signal renvoie.

## Sources

| Source | Permission exigée | Nature | Signal « ouvert » | Criticité d'origine | Responsable | Engin |
|---|---|---|---|---|---|---|
| `GPS_ALERT` | `fleet.gps_alert.read` | Anomalie technique | non prise en compte, ou encore en cours | aucune | personne qui l'a prise en compte ; `UNASSIGNED` avant | oui |
| `WHEEL_REVIEW` | `iot.registry.read` | Anomalie technique | sans décision `RESOLVED` (mesures physiques) | aucune | affectataire en cours | association valable à l'instant de la mesure, sinon non rattaché |
| `FUEL_PUMP_ANOMALY` | `fuel.anomaly.read` | Observation statistique | dossier non `CLOSED` | aucune | dernière personne désignée dans Carburant (0108) ; `UNASSIGNED` sinon | sans objet (pompe) |
| `FUEL_STOCK_ALERT` | `fuel.stock.read` | Observation statistique | alerte non résolue | aucune | personne qui l'a prise en compte ; `UNASSIGNED` avant | sans objet (cuve) |
| `WORK_ORDER` | `maintenance.work_order.read` | Incident déclaré | OT correctif non terminé | priorité de l'OT | mécanicien assigné | oui |
| `VEHICLE_IMMOBILIZED` | `fleet.vehicle.read` | État déclaré | engin au statut `IMMOBILIZED` | aucune | non suivi | oui |
| `HSE_INCIDENT` | `hse.incident.read` | Incident déclaré | déclaré ou en enquête | gravité de l'incident | non suivi | si renseigné |
| `MAINTENANCE_DUE` | `maintenance.preventive.read` | Échéance | échéance enregistrée `DUE` ou `SCHEDULED` | aucune | non suivi | oui |
| `TYRE_ALERT` | `maintenance.tyre.read` | Observation statistique | alerte du module Pneus, un signal par pneu et par alerte | aucune | non suivi | si monté |
| `VEHICLE_DOCUMENT` | `fleet.document.read` | Échéance | document échu d'un engin en service, sans document du même type en vigueur | aucune | non suivi | oui |
| `HSE_ACTION` | `hse.incident.read` | Échéance | action corrective `OPEN` dont l'échéance est dépassée | aucune | porteur de l'action | celui de l'incident ou de l'inspection |
| `GPS_QUARANTINE` | `fleet.gps.manage` | Anomalie technique | positions refusées encore `PENDING`, **un signal par traceur** | aucune | non suivi | oui |
| `DRIVER_LICENSE` | `workforce.driver_license.read` | Échéance | permis échu d'un conducteur en poste, non renouvelé dans sa catégorie | aucune | non suivi | sans objet (matricule du conducteur) |
| `DRIVER_QUALIFICATION` | `workforce.driver_qualification.read` | Échéance | habilitation échue d'un conducteur en poste, non reconduite | aucune | non suivi | sans objet (matricule du conducteur) |
| `HSE_INSPECTION` | `hse.inspection.read` | État déclaré | inspection en échec critique **restée sans suite** (voir ci-dessous) | aucune | aucun désigné | si l'inspection porte sur un engin |
| `DATA_QUALITY_ANOMALY` | `supervision.quality.read` **et** la lecture du module du contrôle | Observation statistique | anomalie de qualité suivie `OPEN` ou `IN_PROGRESS` (P9-08, `DATA_QUALITY.md`) | aucune | responsable désigné ; `UNASSIGNED` avant | non rattaché (la référence nomme la donnée) |

**Conducteurs** : la tour n'affiche que le matricule, jamais le nom ni le numéro de permis. Le renouvellement suit la
règle de l'écran des échéances du module Conducteurs : seule l'échéance la plus lointaine d'une même lignée compte ; une
habilitation reconduite sans date de fin solde aussi l'ancienne. Les
conducteurs inactifs sont écartés. Un titre suspendu ou retiré n'est pas une échéance : il n'apparaît pas.

**Inspections** : une inspection est en ajout seul, elle ne peut donc pas être « clôturée ». Elle quitte la tour quand une
action corrective non annulée lui est rattachée (son retard est alors suivi par `HSE_ACTION`), ou quand une inspection
ultérieure du même engin avec la même checklist est conforme. Une zone de travail n'a pas d'identifiant : seule une action
corrective solde son inspection. Cet affichage n'autorise ni n'interdit l'usage de l'engin.

Échéances des documents, des titres de conducteurs et des actions : jour local du site, comme dans leurs modules. L'alerte de pneu est recalculée
à la lecture avec les seuils du module ; un test vérifie que les deux calculs donnent le même résultat.

La quarantaine se traite sur la fiche de l'engin : les positions en attente y sont listées et rejetées avec un motif.

## Nature des signaux

- **Observation statistique** : valeur calculée comparée à un seuil ou une tolérance. Elle ne prouve ni panne ni fraude.
- **Anomalie technique** : règle automatique déclenchée par la mesure d'un équipement, à examiner par une personne.
- **Incident déclaré** : panne ou événement déclaré par une personne.
- **Échéance** : date ou compteur atteint ou dépassé. Elle ne prouve pas une panne.
- **État déclaré** : statut d'un engin ou constat d'inspection saisi par une personne. Le motif peut être un entretien
  prévu : le classer en incident serait faux.

**Aucun signal n'est une alarme certifiée.** Les criticités sont celles des modules, jamais converties ni
complétées : « Haute » (atelier) et « Élevée » (HSE) partagent le code `HIGH` sans être déclarées équivalentes.

## Autorisations

`supervision.signal.read` ouvre l'écran, **aucune source**. Chaque source est lue avec la permission de son module,
sur les sites de **cette** permission ; un rôle atelier sur un site et carburant sur un autre ne combine pas les
deux. Les rôles porteurs sont l'union exacte des lecteurs d'au moins une source (test automatique).

Le nom du mécanicien suit la règle de l'atelier : masqué au dispatcher et au HSE, y compris dans le filtre par
responsable. Pour les revues de roue, la tour ne renvoie que l'identifiant de l'affectataire ; le module IoT
réserve son nom aux décideurs du site. Même règle pour les alertes GPS et de stock : leurs modules ne montrent que
l'identifiant de la personne, la tour aussi. Ces deux modules ne permettent pas de désigner quelqu'un d'autre.

Le champ `sources` de la réponse décrit la couverture réelle :

| État | Sens |
|---|---|
| `AVAILABLE` | lue sur tout le périmètre demandé |
| `PARTIAL` | lue seulement sur `covered_site_ids` |
| `NO_DATA` | aucune mesure GPS ou de roue reçue (quarantaine GPS comprise) : l'absence de signal ne prouve rien |
| `NOT_AUTHORIZED` | permission absente sur ce périmètre |

## Échéances (P03-C)

`due_at` reprend l'échéance **déjà enregistrée** par le module ; la tour n'en fixe et n'en déduit aucune.

| Source | Échéance |
|---|---|
| Atelier | remise en service prévue, saisie à l'approbation ou à l'affectation |
| Entretien | date de l'échéance ; aucune si elle porte sur un compteur |
| Action HSE, document, permis, habilitation | date limite, échue le lendemain à 0 h, heure du site |
| Pneu | contrôle périodique dépassé seulement |

`overdue` compare cette échéance à l'instant de lecture ; `overdue_only=true` ne garde que les retards. Les alertes
GPS, revues de roue, anomalies et stocks de carburant, incidents et inspections HSE n'enregistrent aucune échéance : l'écran le dit
(« Aucune date enregistrée ») et **ils n'apparaissent pas dans le filtre des retards, même anciens**. Les rappels
ci-dessous s'en chargent, sans leur inventer d'échéance.

L'accueil indique à chacun le nombre de signaux dont il est responsable et ouvre la tour déjà filtrée.

## Rappels et escalade (P03-C)

Un signal que personne n'a pris en compte passe en rappel (`REMINDER`), puis en escalade (`ESCALATED`) :

| Source | Attend | Rappel après | Escalade après | Peut le traiter |
|---|---|---|---|---|
| Revue de roue | une prise en compte | 1 h | 4 h | `iot.review.decide` |
| Alerte GPS | une prise en compte | 30 min | 2 h | `fleet.gps_alert.manage` |
| Stock de carburant bas | une prise en compte | 4 h | 24 h | `fuel.alert.acknowledge` |
| Anomalie de pompe | une prise en charge (dossier `OPEN`) | 24 h | 72 h | `fuel.anomaly.manage` |
| Action HSE en retard | sa réalisation | dès l'échéance dépassée | 3 jours | `hse.incident.manage` |

- **Destinataires** : le rappel va au responsable ou, s'il n'y en a pas, aux personnes qui peuvent traiter le signal
  sur son site ; l'escalade va en plus à toutes ces personnes. `reminders_only=true` ne renvoie que les rappels
  adressés au lecteur, parmi les signaux qu'il a déjà le droit de lire.
- **Affichage seulement** : une ligne sur l'accueil et une étiquette dans la tour. Aucun e-mail ni SMS, aucune
  décision ni immobilisation automatique, rien d'enregistré. Une personne qui n'ouvre pas l'application n'est pas
  prévenue : ce n'est pas un dispositif d'alerte de sécurité.
- Les délais courent jour et nuit, depuis le début du signal (ou l'échéance dépassée pour l'action HSE). Pour une
  revue de roue ou une anomalie réaffectée, ils ne repartent pas de zéro.
- Ces délais sont un **choix par défaut du produit**, délégué par le propriétaire le 13 décembre 2026, identiques pour
  tous les clients et à confirmer par un exploitant. Ils sont définis dans `control_tower/reminders.py`.

## Filtres et pagination

Site, engin (identifiant ou n° de parc), catégorie, nature, criticité (`NONE` : non attribuée), état, responsable
et période `[occurred_from, occurred_to[` sur l'horodatage d'origine. Total et page viennent d'une même requête ;
l'ordre (date décroissante, source, identifiant) est total.

## Synthèse par site (P03-B)

`GET /api/v1/control-tower/sites`, affichée au-dessus de la liste quand aucun site n'est sélectionné et que le
lecteur en voit plusieurs. Même permission, mêmes sources et mêmes requêtes que la liste : un compteur ne peut pas
contredire les signaux affichés.

Pour chaque site et chaque source : signaux ouverts, à prendre en compte, critiques, date du plus ancien et, pour
le GPS et les roues, date de la dernière mesure encore conservée.

- Un compteur n'est `0` que si la source a été lue. Sinon il vaut `null` : `NOT_AUTHORIZED` (droit absent sur **ce**
  site) ou `NO_DATA` (aucune mesure reçue sur **ce** site). L'écran affiche « Non consulté », « Aucune mesure » ou
  « n (partiel) ».
- `critical` n'existe que pour l'atelier et le HSE, seuls modules à attribuer une criticité.
- L'écran affiche l'**âge** de la dernière mesure, sans la déclarer « en retard » : aucun seuil de fraîcheur n'est
  approuvé. La date est celle de la mesure, pas celle de sa réception.
- Un site désactivé reste listé et le dit : ses signaux ouverts ne doivent pas disparaître avec lui.
- Les filtres de la liste ne s'appliquent pas à la synthèse (indiqué à l'écran).

## Limites

- Non couverts : échéances proches (documents, permis, habilitations), actions HSE réalisées en attente de vérification.
- Polices d'assurance non couvertes : le module n'enregistre pas quelle police en remplace une autre. La tour devrait
  soit garder à jamais les anciennes polices, soit masquer un vrai défaut de couverture. À traiter d'abord dans Juridique.
- Une échéance d'entretien n'apparaît qu'une fois enregistrée par l'évaluation de l'atelier ; la tour ne la calcule pas.
- Un ancien document échu reste listé tant qu'il n'est ni remplacé ni retiré, comme dans l'écran des échéances.
- Un document renouvelé par un document encore valable disparaît ici, même si ce dernier échoit bientôt.
- L'horodatage d'une alerte d'usure ou de pression est celui du dernier contrôle connu, pas celui de l'usure.
- Une perte de signal, une vitesse ou un stock bas n'est signalé que si le seuil du site ou de la cuve est réglé ;
  la tour ne vérifie pas ce réglage.
- La provenance physique ou simulée n'existe que pour les roues. Les mesures simulées n'y produisent aucune revue.
- Les liens GPS, IoT et Carburant ouvrent l'écran du module, pas l'enregistrement : ces écrans n'ont pas d'adresse par élément.
- Une immobilisation portée par un OT correctif visible du lecteur n'apparaît que sous l'OT, même si un filtre écarte cet OT.
- D'une page à l'autre, un signal peut être décalé si un autre s'ouvre ou se ferme entre les deux lectures.

## Performance

> Mesures ci-dessous antérieures au réglage `jit=off`. Sur un volume équivalent, la page 1 passe ensuite à
> environ 0,35 s ; voir `docs/ops/P02C_IOT_SQL_MEASURES.md`.

Mesure du 2026-12-13 sur la base de test isolée (PostgreSQL réel, RLS active, machine partagée et chargée) :
une société, un site, 100 000 alertes GPS, 50 000 OT, 100 000 mesures de roue et 20 000 revues, soit
**23 007 signaux ouverts**.

| Lecture | Durée |
|---|---|
| Page 1, sans filtre (`EXPLAIN ANALYZE` : 1 220 ms) | 1,7 s |
| Page 100, sans filtre | 1,2 s |
| Page 1, signaux du jour (148) | 0,17 s |

Le total exact oblige à parcourir tous les signaux ouverts : le temps suit leur nombre, pas la page demandée.
Les revues de roue pèsent 1 020 ms sur 1 220 (20 000 revues jamais résolues, lues une à une par clé primaire).
Les alertes GPS (47 ms) et les OT (25 ms) sont lus par parcours séquentiel.

Aucun index n'est créé par ce lot. Candidats si ces volumes sont atteints en exploitation, **gain non mesuré** :

- `gps_alert (tenant_id, site_id, opened_at) WHERE acknowledged_at IS NULL OR closed_at IS NULL` ;
- `work_order (tenant_id, site_id, reported_at)`, partiel sur les OT correctifs non terminés.

Ils ne réduiraient pas le coût des revues de roue, qui dépend du nombre de revues laissées sans résolution.
