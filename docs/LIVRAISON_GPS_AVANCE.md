# Livraison — GPS avancé : zones, trajets, alertes de zone, immobilisations, rétention

Branche `feature/gps-geofencing` (empilée sur `feature/vehicle-total-cost`), migration `0056`.
Roadmap P1 n° 11 « GPS industrialisé ».

## Périmètre

| Élément | Détail |
|---|---|
| Zones (géofences) | polygone PostGIS (`geography`, WGS 84) par site : limite de site, chargement, déchargement, atelier, station carburant, zone interdite ; validité géométrique et surface vraisemblable (100 m² à 2 000 km²) contrôlées **en base** ; désactivation, jamais de suppression |
| Historique de trajet | `GET /vehicles/{id}/gps/track` : fenêtre de 24 h maximum, 5 000 points maximum (signalé si tronqué), distance mesurée, interruptions de réception (> 10 min), immobilisations (≥ 15 min dans un rayon de 50 m), points tardifs (reçus > 5 min après l'enregistrement), points écartés, statut du signal (récent ≤ 2 min, ancien ≤ 30 min, perdu) |
| Entrées / sorties de zones | calculées sur l'historique (PostGIS `ST_Covers`) pour un engin ou pour tout un site (`GET /gps/geofence-events`) ; recalcul à partir des positions ordonnées par heure d'enregistrement : **un message en retard est replacé à sa place**, sans fausse alerte |
| Qualité des données | positions imprécises (> 100 m) et sauts physiquement impossibles (> 150 km/h) exclus de la distance et des transitions ; aucune interpolation : un trou reste un trou |
| Rétention | `minefleet purge-gps [--target positions\|quarantine] [--days N] [--apply --approval <réf>]` (simulation par défaut ; `MF_GPS_RETENTION_DAYS`, 180 j = valeur de travail de simulation ; purge réelle seulement avec `--days` et `--approval`, auditée, P11-12 ; 7 j minimum imposés en base) ; seule voie de suppression des positions, par la fonction `app.purge_gps_positions` réservée au propriétaire du schéma |
| Interface | menu « Zones GPS » (liste, création par sommets « latitude, longitude », désactivation) ; panneau « Historique de trajet » sur la fiche engin (finalité, synthèse, tracé schématique sans fond de carte tiers) |

## Protection des données de localisation

- `fleet.gps.history` : OPS_MANAGER, HSE, AUDITOR (T). **Pas de dispatcher** (temps réel uniquement) ni de direction.
- **Finalité obligatoire** à chaque consultation (enquête incident, analyse d'exploitation, diagnostic, sûreté, litige
  client) ; chaque lecture écrit un événement d'audit (`fleet.gps.track.read`, `fleet.gps.geofence_events.read`)
  avec la finalité et la période.
- Les positions restent en ajout seul pour l'application : le rôle applicatif ne peut ni modifier, ni supprimer, ni
  appeler la fonction de purge (testé).
- La durée de conservation (180 j par défaut) est une **proposition** à valider avec un juriste local.
- Le partage de position par navigateur n'est pas un suivi continu en arrière-plan : les interruptions sont
  montrées telles quelles.

## Autorisations

| Permission | Rôles |
|---|---|
| `fleet.geofence.read` | TENANT_ADMIN (T), DIRECTION (T), OPS_MANAGER, DISPATCHER (S), HSE, AUDITOR (T) |
| `fleet.geofence.manage` | TENANT_ADMIN (T), OPS_MANAGER, HSE |
| `fleet.gps.history` | OPS_MANAGER, HSE, AUDITOR (T) |

## Vérifications

- `tests/test_gps_advanced.py` : validation des zones (doublon, polygone croisé, surface minuscule, coordonnées hors
  limites, droits, isolation) ; trajet synthétique avec entrée/sortie, arrêt de 20 min, trou de 42 min, point
  imprécis et saut écartés, message tardif, audit avec finalité, flux par site, désactivation de zone ; règles
  d'accès (dispatcher refusé, finalité manquante ou inconnue, fenêtre > 24 h, portée site, autre tenant) ; charge
  bornée à 5 000 points (troncature signalée, temps mesuré) ; purge réservée au propriétaire, borne de 7 jours,
  simulation puis suppression, ajout seul maintenu pour l'application.
- Tests d'autorisation générés (les routes à paramètres obligatoires reçoivent `purpose`/`site_id`).
- Vitest `GpsHistory.test.tsx`.

## Limites

- **Intégration d'un fournisseur de traceurs** non réalisée : elle exige la spécification réelle du fournisseur
  (format, authentification, horodatage). Le point d'entrée authentifié existant (`/gps/telemetry`) et le contrat de
  passerelle restent la frontière (`docs/GPS_INGESTION_BOUNDARY.md`).
- Alertes calculées à la demande (pas de notification poussée ni d'historisation des événements de zone).
- Pas de fond de carte pour le tracé (le fond OSM intégré ne permet pas de tracer une ligne) ; tracé schématique.
- La purge lève brièvement la RLS forcée de la table (verrou exclusif) : à planifier hors des heures de pointe.
- Les mesures de charge locales ne remplacent pas un test sur volume réel en recette.

## P9-15 — Intelligence GPS : qualité des points, arrêts atypiques, temps par zone

Lot FINAL99 P9-15, **sans migration ni nouvelle route** : la réponse de `GET /vehicles/{id}/gps/track` est
étendue (champs ajoutés, aucun retiré), mêmes droits (`fleet.gps.history`), même finalité obligatoire, même audit,
même isolation (RLS société, portée site vérifiée avant toute lecture). `GET /vehicles/gps/latest` et le flux SSE
exposent en plus le drapeau d'ingestion `clock_skew_suspect`.

Règle absolue : **aucune position n'est inventée, interpolée ni extrapolée** par ces calculs. Tout résultat se
déduit des seules positions mesurées et **retenues** ; une position ancienne ou douteuse est marquée, jamais
corrigée ni déplacée.

### Qualité de chaque point (`points[].quality`, `points[].clock_skew_suspect`)

| Valeur | Règle (déterministe, ordre d'enregistrement) |
|---|---|
| `OK` | retenu pour la distance, les arrêts, les zones et la relecture |
| `IMPRECISE` | précision annoncée > 100 m |
| `DUPLICATE_TIME` | même heure d'enregistrement que le point retenu précédent (ex. traceur + téléphone au même instant) |
| `OUT_OF_ORDER` | heure antérieure au point retenu précédent (ne se produit pas via la route, qui trie ; garde-fou de la fonction) |
| `IMPLAUSIBLE_JUMP` | vitesse implicite > 150 km/h depuis le point retenu précédent |

`clock_skew_suspect` est le drapeau posé **à l'ingestion** (écart enregistrement / réception au-delà de
`MF_GPS_CLOCK_SKEW_TOLERANCE_SECONDS`, 300 s par défaut) ; `null` = position antérieure à cette évaluation.
`clock_suspect_points` en donne le total. Sur la carte en direct, une position à l'horloge suspecte est affichée
« Signal ancien ou invalide », jamais comme position actuelle (`gpsSignalState`).

### Arrêts atypiques (`stops[].geofence_ids`, `atypical`, `atypical_reasons`, `stop_classification`)

Un arrêt reste défini comme avant (≥ 15 min dans un rayon de 50 m de la mesure d'ancrage, coupé par un trou
> 10 min). Les zones de l'arrêt sont les zones actives du site du véhicule couvrant la **mesure d'ancrage**
(PostGIS `ST_Covers`, aucune position moyenne ou estimée). Motifs :

| Motif | Règle | Statut du seuil |
|---|---|---|
| `OUTSIDE_OPERATIONAL_ZONES` | ancrage hors de toute zone d'exploitation (chargement, déchargement, atelier, carburant, autre) ; la limite de site et la zone interdite n'en sont pas | jugé **seulement** si le site a au moins une zone d'exploitation active (`stop_classification = AVAILABLE`) ; sinon `NO_OPERATIONAL_ZONE` et aucun motif inventé |
| `RESTRICTED_ZONE` | ancrage dans une zone interdite | règle de zone, pas de seuil |
| `LONG_STOP` | arrêt ≥ 60 min | **valeur de travail NON QUALIFIÉE** (`ATYPICAL_STOP_MIN`), à valider par l'exploitation |

### Temps passé et d'attente par zone (`zone_times`)

Pour chaque zone active où au moins une position retenue a été mesurée :

- `visits` : nombre de passages (suites de positions retenues consécutives dans la zone) ;
- `measured_minutes` : somme des intervalles entre deux mesures consécutives **toutes deux dans la zone** et
  séparées de 10 min au plus ;
- `unmeasured_minutes` : intervalles entre deux mesures dans la zone séparés par un trou de signal (> 10 min) :
  **présence non prouvée, non comptée** dans le temps mesuré ;
- `stopped_minutes` : temps d'attente = durée des arrêts dont la mesure d'ancrage est dans la zone ;
- `inside_at_window_start` / `inside_at_window_end` : déjà dans la zone au premier point retenu / encore dedans au
  dernier ; les durées sont alors **minorées** par la période demandée.

Un passage dans une zone entre deux mesures hors zone n'est pas vu (aucune supposition). Une zone d'une autre
société (RLS) ou d'un autre site n'est jamais prise en compte (testé).

### Trajets inhabituels et écarts de parcours : non réalisés (pas de référence exploitable)

Le dépôt possède un graphe de pistes minières versionné (`mining_route_revision`, `mining_route_segment` avec tracé
`LineString`, migrations 0081 et 0092), mais il ne constitue **pas** une référence de parcours utilisable pour juger
un trajet :

1. une révision `APPROVED` reste une **preuve d'étude**, pas une activation opérationnelle (« Operational activation
   is a later transition », `mining_publication_service`) : il n'existe aucune notion de réseau **en vigueur** par
   site, et plusieurs révisions approuvées peuvent coexister ;
2. aucun trajet, affectation ou rotation n'est rattaché à un itinéraire attendu (origine, destination, segments) :
   on ne sait pas quel parcours le véhicule *devait* suivre ;
3. la tolérance latérale (largeur de couloir) acceptable autour d'une piste n'est pas qualifiée.

Calculer un « écart » dans ces conditions reviendrait à inventer la référence. Prérequis pour un lot futur (décision
du propriétaire, migration attribuée par le coordinateur) : transition d'activation d'une révision par site, lien
trajet → itinéraire attendu, tolérance de couloir qualifiée.

### Fraîcheur, perte de signal, déduplication : inventaire vérifié

| Sujet | Existant | P9-15 |
|---|---|---|
| Fraîcheur du trajet | `signal` FRESH ≤ 2 min / STALE ≤ 30 min / LOST / NONE | inchangé |
| Fraîcheur en direct | `gpsSignalState` (âge mesure et réception ≤ 2 min, futur ≤ 2 min, source active) | + horloge suspecte d'ingestion ⇒ « Signal ancien ou invalide » |
| Perte de signal | alerte `SIGNAL_LOST` par balayage (`gps_signal_sweep`, `docs/GPS_ALERTS.md`) ; trous > 10 min du trajet | trous jamais comblés, testés aussi en relecture |
| Horodatage futur | refusé et mis en quarantaine (`gps_future_quarantine`) | inchangé |
| Doublons à l'ingestion | séquence par liaison + unicité équipement/instant (`DUPLICATE_SEQUENCE`, `DUPLICATE_DEVICE_TIME`) | inchangé |
| Doublons inter-équipements | écartés silencieusement des calculs | marqués `DUPLICATE_TIME`, non relus |

### Estimation d'arrivée

Aucune estimation d'arrivée n'est produite par ces analyses : la règle de `app.dispatch.smart_eta` (jamais de temps
dérivé d'une distance à vol d'oiseau ni d'une vitesse instantanée) est respectée ; un test vérifie qu'aucun champ
d'ETA, d'arrivée ou de durée n'est exposé par le contrat du trajet.

### Interface

- Fiche engin, « Historique de trajet » : arrêts atypiques (badge et motifs), positions à l'horloge suspecte,
  tableau « Temps passé dans les zones » (passages, temps mesuré, dont arrêts, temps sans signal non compté,
  mention « durée minorée par la période »).
- `TrackReplay` : ne relit que les positions retenues, triées par heure d'enregistrement (tri stable ; un doublon
  d'instant n'est relu qu'une fois) ; les positions écartées ou illisibles sont comptées (« position(s) douteuse(s)
  non relue(s) ») ; l'horloge suspecte de la mesure affichée est signalée.

### Vérifications P9-15

- `tests_unit/test_gps_track_analysis.py` : qualité des points (motif par point, aucune réécriture), trou non comblé,
  motifs d'arrêt, arrêt coupé par un trou, temps par zone (mesuré / non mesuré / attente / minoré), absence d'ETA.
- `tests/test_gps_track_intelligence.py` (PostGIS) : arrêt ordinaire en zone de chargement, arrêt atypique en zone
  interdite, doublon inter-équipements marqué, horloge suspecte, zones d'un autre site et d'une autre société
  ignorées, refus 404 hors site et hors société ; site sans zone d'exploitation.
- Vitest : `replay.test.ts` (ordre, positions écartées, horloge), `TrackReplay.test.tsx` (trou en lecture, points
  hors ordre, horloge suspecte et positions douteuses), `FleetMap.test.tsx` (#1033 : groupe à signal ancien,
  fermeture de la liste), `gpsSignal.test.ts`, `GpsHistory.test.tsx`.

### Points ouverts (décision du propriétaire)

- **Glissement visuel entre deux mesures** : la relecture (`TrackReplay`, pendant la lecture) et la carte en direct
  (`FleetMap`, 0,8 s vers la nouvelle mesure d'un engin isolé) affichent des positions intermédiaires **non
  mesurées**. Elles sont signalées (« position estimée pour l'animation, non mesurée ») et jamais enregistrées, mais
  restent une interpolation à l'écran. P9-15 ne les a pas modifiées (comportement validé et testé par des lots
  antérieurs) : à trancher — conserver l'animation signalée ou passer en déplacement par sauts de mesure en mesure.
- Seuil `LONG_STOP` (60 min) et liste des zones « d'exploitation » à qualifier par l'exploitation.
- Écarts de parcours : voir les prérequis ci-dessus.

## P12-14 — GPS et cartographie Enterprise : audit de l'existant et compléments

Lot FINAL99 P12-14, **sans migration, sans nouvelle route, sans changement du contrat OpenAPI** (vérifié :
export OpenAPI identique avant / après). Le présent document reste la référence GPS « avancé » ; aucun document
parallèle n'est créé.

### Audit (état au 2026-12-19, `main` 8eacc201)

| Capacité | État | Où (preuve dans le dépôt) | Limite constatée |
|---|---|---|---|
| Positions temps réel | **Existant** | `gps_live_router.py`, `gps_stream_router.py` (SSE + LISTEN/NOTIFY), `LiveFleetPage`, `FleetMap` ; `docs/GPS_LIVE_MAP.md`, `docs/GPS_SSE_LISTEN_NOTIFY.md` | capacité 1 000 engins non prouvée (`docs/GPS_SSE_CAPACITY.md`) |
| Historique | **Existant** | `GET /vehicles/{id}/gps/track` (24 h max, 5 000 points, finalité + audit) | fenêtre glissante, pas de rapport journalier par site |
| Relecture (TrackReplay) | **Existant** | `TrackReplay.tsx`, `lib/replay.ts` | glissement visuel interpolé signalé (décision ouverte, voir P9-15) |
| Géofencing | **Existant** | CRUD `/geofences`, entrées/sorties (`transitions`, `/gps/geofence-events`), `GeofenceDrawMap`, `GeofenceOverviewMap` | événements calculés à la demande, non historisés |
| Alerte d'immobilisation en zone | **Partiel** | `gps_zone_dwell.py` (fonction pure), colonne `dwell_threshold_minutes` (0077, désactivée) | aucune alerte produite (`docs/GPS_ZONE_DWELL_P*.md`) |
| Trajets | **Partiel** | trajet = positions retenues d'une fenêtre, distance, trous, arrêts | pas de découpage en voyages (départ / arrivée) ni de lien mission → itinéraire attendu |
| Arrêts | **Existant** | `stop_runs`, `classified_stops` (zones d'ancrage, motifs d'atypie) | seuils = valeurs de travail (ci-dessous) |
| Temps d'attente | **Existant** | `zone_times[].stopped_minutes` | idem |
| Temps par zone | **Existant** | `zone_times[]` (mesuré / non mesuré / minoré par la période) | passage entre deux mesures hors zone non vu (par construction) |
| Positions obsolètes | **Existant** | `signal` FRESH / STALE / LOST / NONE, `gpsSignalState`, alerte `SIGNAL_LOST` | — |
| Qualité du signal | **Existant** | `points[].quality`, `clock_skew_suspect`, quarantaine des horodatages futurs | — |
| Anomalies | **Partiel** | `SIGNAL_LOST`, `OVERSPEED`, arrêts atypiques, sauts incohérents écartés | trajets inhabituels / écarts de parcours absents (pas de référence de parcours, voir P9-15) |
| Regroupement de marqueurs | **Existant** | `lib/markerLayout.ts` (écartement, regroupement, cible 24 px) | — |
| Reconnexion | **Existant** | `lib/gpsRetry.ts` (repli exponentiel borné à 30 s), repli en polling 15 s ; `docs/GPS_WEAK_NETWORK_RECONNECT.md` | — |
| Consommation réseau | **Partiel** | SSE au lieu de polling, polling de secours borné, tuiles PMTiles locales | aucune mesure d'octets par engin et par heure sur réseau réel |
| Cartes claires / sombres | **Existant** | `lib/basemap.ts` (`MapTheme`, contraste vérifié par `basemap.test.ts`) | — |
| Distance géodésique (calculée) | **Existant** | `haversine_m` (sphère 6 371 km) ; « vol d'oiseau » des suggestions de dispatch | — |
| Distance mesurée par GPS | **Existant, libellé précisé (P12-14)** | `distance_km` = somme des distances géodésiques entre positions retenues successives, trous exclus | minorant du parcours réel |
| Distance routière | **Absent (volontaire)** | aucune source cartographique de pistes **en vigueur** (révisions de pistes = preuve d'étude) | non inventée : affichée « non disponible » |
| Estimation (ETA) | **Absent (volontaire)** | règle `app.dispatch.smart_eta` | jamais dérivée d'une distance ou d'une vitesse |

### Compléments livrés

1. **Seuils explicites** (`TrackThresholds`, `WORKING_THRESHOLDS` dans `gps_history.py`) : trou de réception,
   rayon et durée d'arrêt, arrêt long, précision maximale, vitesse implicite maximale. Les fonctions pures
   (`classify`, `usable`, `distance_km`, `gaps`, `stop_runs`, `stops`, `stop_reasons`, `classified_stops`,
   `zone_times`) reçoivent ces seuils en paramètre ; la route utilise les valeurs par défaut, **inchangées** :

   | Seuil | Valeur de travail | Statut |
   |---|---|---|
   | `gap` (trou de réception) | 10 min | **valeur de travail NON QUALIFIÉE** |
   | `stop_radius_m` (rayon d'arrêt) | 50 m | **valeur de travail NON QUALIFIÉE** |
   | `stop_min` (durée minimale d'arrêt) | 15 min | **valeur de travail NON QUALIFIÉE** |
   | `atypical_stop_min` (`LONG_STOP`) | 60 min | **valeur de travail NON QUALIFIÉE** (P9-15) |
   | `max_accuracy_m` (précision maximale) | 100 m | **valeur de travail NON QUALIFIÉE** |
   | `max_speed_kmh` (saut incohérent) | 150 km/h | **valeur de travail NON QUALIFIÉE** |

   L'arrêt est détecté **sans vitesse instantanée** (souvent absente) : uniquement par le rayon autour de la
   mesure d'ancrage et la durée. Aucun réglage par site ou par société n'est exposé : ce serait un contrat et un
   stockage nouveaux, à décider (voir ci-dessous).
2. **Distances distinguées à l'écran** (fiche engin, « Historique de trajet ») : « Distance mesurée par GPS »
   avec sa définition (somme géodésique, trous exclus, minorant), « Distance routière : non disponible », et
   aucune heure d'arrivée estimée.
3. **Bords non mesurés des arrêts** (`lib/trackStops.ts`, sans appel serveur supplémentaire) : un arrêt qui
   commence à la première position retenue, se termine à la dernière, ou s'achève sur une interruption de
   réception est affiché « durée minorée » avec le motif (début / fin non mesuré). Les positions écartées par le
   serveur ne comptent pas comme première ou dernière position.
4. **Tests de bord** : position en quarantaine exclue du trajet ; arrêt et temps de zone traversant minuit
   **heure du site** (fuseau UTC+05:30 de test) d'un seul tenant, instants UTC inchangés ; trou de réception qui
   coupe l'arrêt et reste « non mesuré » ; site hors portée, autre société et identifiant d'engin d'une autre
   société (IDOR) → 404 ; flux de zone d'une autre société indiscernable d'un identifiant inexistant.

### Vérifications P12-14

- `tests_unit/test_gps_track_thresholds.py` : valeurs de travail inchangées et figées, chaque seuil est un
  paramètre (durée, rayon, trou, précision, arrêt long, trou de temps de zone), arrêt à travers minuit, trou qui
  coupe l'arrêt, points écartés hors calcul, distance = somme géodésique sans champ routier ni ETA.
- `tests/test_gps_track_edges.py` (PostGIS, RLS) : quarantaine, minuit du site, trou de réception, portée et IDOR.
- Vitest : `lib/trackStops.test.ts` (bords, positions écartées, trou, minuit, formats ISO), `GpsHistory.test.tsx`
  (libellés de distance, arrêt à travers minuit heure du site avec bords non mesurés).

### Décisions à prendre (propriétaire, exploitation)

- Qualifier sur trajets terrain les six valeurs de travail ci-dessus ; décider si elles doivent devenir
  paramétrables par site (stockage, audit et contrat nouveaux : lot distinct, migration attribuée).
- Découpage en voyages (départ / arrivée entre deux arrêts) et rapport journalier **par journée du site** :
  nécessitent un contrat de réponse ou une route nouvelle (sérialisation par le coordinateur).
- Distance routière : seulement après activation d'un réseau de pistes **en vigueur** par site (voir P9-15).


### P13-07a — début d'arrêt non mesuré après coupure GPS

Le serveur coupe déjà les arrêts sur chaque trou de réception. L'affichage signalait la
fin non mesurée avant une coupure, mais pas le début non mesuré au premier point retenu
après une coupure. `stopEdges` distingue désormais ce bord (`STARTS_AFTER_GAP`) et conserve
les autres motifs ; un arrêt encadré par deux coupures signale les deux bords. La durée
mesurée, les coordonnées et le contrat API restent intacts : aucune interpolation ni
estimation supplémentaire. Deux tests unitaires et un test d'affichage couvrent ces
scénarios. Les seuils restent des valeurs de travail NON QUALIFIÉES terrain.
