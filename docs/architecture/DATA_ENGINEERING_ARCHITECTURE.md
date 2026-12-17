# Architecture d'ingénierie des données : état réel et cible (FINAL99 P8-04)

> **Statut** : constat établi en lisant le code de `main` au commit `2d1cd808` (17 décembre 2026), puis cible proposée.
> Aucun code, aucune migration ni aucun outil n'est ajouté par ce document. Aucune suite de tests n'a été exécutée pour le
> rédiger : les tests cités sont des **preuves écrites** dont l'exécution relève de la CI.
>
> Il reprend le lot P05-A « Architecture des données », jamais commencé, et prépare le lot P7-07. Il complète, sans les
> répéter, [`DATA_CATALOG.md`](../DATA_CATALOG.md) (tables, classement, données personnelles),
> [`DATA_QUALITY.md`](../DATA_QUALITY.md) (contrôles et historique), [`INDICATORS.md`](../INDICATORS.md) (définitions),
> [`AI_GATEWAY.md`](../AI_GATEWAY.md), [`GPS_INGESTION_BOUNDARY.md`](../GPS_INGESTION_BOUNDARY.md),
> [`INTEGRATION_GPS_OFFLINE.md`](../INTEGRATION_GPS_OFFLINE.md) (cible GPS d'origine) et
> [`INDUSTRIAL_IOT_WHEEL_SAFETY_ADR.md`](../INDUSTRIAL_IOT_WHEEL_SAFETY_ADR.md).

## Légende

| Mention | Sens |
|---|---|
| **PRÉSENT** | Trouvé dans le code, avec au moins un test qui le vérifie (fichier cité). |
| **PARTIEL** | Existe, mais pas pour tous les cas, ou sans test, ou désactivé par défaut. La limite est dite. |
| **ABSENT** | Recherché dans le code, les migrations et l'infrastructure, non trouvé. |
| **NON VÉRIFIÉ** | Dépend de la production ou d'un comportement que ce document n'a pas pu établir. |

Chemins relatifs à `backend/` sauf mention contraire.

---

## 0. Synthèse

- Toutes les données entrent par l'**API transactionnelle** FastAPI et s'écrivent **directement dans les tables
  métier** PostgreSQL 16 (RLS forcée). Il n'y a ni zone brute, ni file de messages, ni entrepôt, ni vue, ni vue
  matérialisée (aucun `CREATE VIEW` dans `alembic/versions/` ; `0004_audit.py` crée des partitions, pas des vues).
- Deux flux sont **machine à machine** : traceurs GPS (`POST /api/v1/gps/telemetry`, actif) et passerelles TPMS
  (`POST /api/v1/iot/telemetry/tpms`, **coupé par défaut**). Tous les autres sont des **saisies utilisateur**, dont
  plusieurs rejouables depuis la file hors ligne du navigateur grâce à `Idempotency-Key`.
- L'ingestion est **défensive** (authentification machine, contrat strict, anti-rejeu, fenêtres temporelles, RLS),
  mais **peu observable** : un message refusé ne laisse aucune trace, sauf l'horodatage futur GPS mis en quarantaine.
- Les indicateurs sont **recalculés à chaque lecture** depuis les tables métier. Pas de data mart, pas de watermark de
  traitement, pas de recalcul planifié.
- Le contrôle de qualité existe (6 contrôles, historique figé, export) mais ne réconcilie pas une source avec une cible.
- Recommandation outillage (§5) : **pas de dbt** ; tables de synthèse ordinaires sous RLS forcée, alimentées par
  les tâches planifiées systemd déjà en place, seulement quand une mesure montre que le calcul à la lecture ne suffit
  plus.

### Tableau synthétique des propriétés d'ingestion

Colonnes : GPS traceur, GPS téléphone en direct, GPS téléphone différé, TPMS, saisies terrain (pesées, carburant,
compteurs, missions, atelier, HSE). Le détail et les preuves sont au §1.

| Propriété | GPS traceur | GPS tél. direct | GPS tél. différé | TPMS | Saisies terrain |
|---|---|---|---|---|---|
| Point d'entrée dédié | PRÉSENT | PRÉSENT | PARTIEL (coupé par défaut) | PARTIEL (coupé par défaut) | PRÉSENT |
| Authentification machine | PRÉSENT | sans objet (session utilisateur) | sans objet (session) | PRÉSENT | sans objet (session) |
| Idempotence / déduplication | PRÉSENT | PARTIEL | PRÉSENT | PRÉSENT | PARTIEL (selon la saisie) |
| Horodatage appareil et serveur séparés | PRÉSENT | PRÉSENT | PRÉSENT | PRÉSENT | PARTIEL |
| Événements tardifs | PRÉSENT (24 h, drapeau `late`) | ABSENT (2 min, sinon refus) | PRÉSENT (12 h) | PRÉSENT (fenêtre réglable) | PRÉSENT (fenêtres bornées) |
| Événements hors ordre | PARTIEL | ABSENT (refus) | PRÉSENT | PARTIEL (NON VÉRIFIÉ sur les états) | PARTIEL (refus pour missions et compteurs) |
| Quarantaine des refus | PARTIEL (futur seulement) | ABSENT | ABSENT | ABSENT | sans objet (refus 422 au saisissant) |
| Journalisation des refus | ABSENT | ABSENT | PARTIEL (statut par point) | ABSENT | PARTIEL (audit des refus d'autorisation seulement, NON VÉRIFIÉ en détail) |
| Rejeu par l'émetteur | PRÉSENT | ABSENT | PRÉSENT | PRÉSENT | PRÉSENT pour 8 saisies |
| Retraitement côté serveur (backfill) | ABSENT | ABSENT | ABSENT | ABSENT | ABSENT |
| Conservation du message brut | ABSENT | ABSENT | ABSENT | ABSENT | sans objet |
| Isolation société (RLS) | PRÉSENT | PRÉSENT | PRÉSENT | PRÉSENT | PRÉSENT |

---

## 1. Inventaire des flux d'ingestion

### 1.1 Vue d'ensemble

| Flux | Point d'entrée | Authentification | Table cible | Activation |
|---|---|---|---|---|
| GPS traceur | `POST /api/v1/gps/telemetry` — `app/fleet/gps_live_router.py::tracker_telemetry` → `gps_tracker_ingest.py::ingest_tracker` → `gps_payload_ingestion.py::accept_gps_telemetry_payload` → `gps_atomic_ingestion.py::ingest_gps_atomically` | Jeton machine `Bearer gps_…` (identifiant de liaison + secret), vérifié contre une empreinte persistée | `fleet_gps_position`, `fleet_gps_device_sequence`, `gps_alert` | Actif |
| GPS téléphone, direct | `POST /api/v1/me/gps/shares/{id}/positions` — `gps_live_service.py::phone_point` | Session utilisateur + permission `fleet.gps.share`, partage lié à la session | `fleet_gps_position` (`source = PHONE`) | Actif |
| GPS téléphone, différé | `POST /api/v1/me/gps/shares/{id}/deferred-positions` — `gps_live_router.py::deferred_phone_points` → `gps_deferred_service.py::ingest_deferred` | Session + `fleet.gps.share`, revérifiées après lecture du lot | `fleet_gps_position` | **Coupé** : `gps_deferred_enabled = False` (`app/core/config.py`) |
| TPMS (pression, température, roue desserrée) | `POST /api/v1/iot/telemetry/tpms` — `app/iot/telemetry_router.py::tpms_telemetry` → `telemetry_service.py::ingest_tpms_telemetry` → `ingestion_review.py::ingest_and_review` | Jeton machine `Bearer iot_…` par passerelle — `machine_auth.py::authenticate_gateway` | `iot_wheel_measurement`, `iot_wheel_review_event` | **Coupé** : exige `iot_telemetry_enabled` **et** trois seuils approuvés, sinon 404 (`telemetry_policy`) |
| Pesées | `POST /api/v1/weighing-tickets` — `app/dispatch/router.py::record_weighing_ticket` → `dispatch/weighing.py` | Session + `dispatch.weighing.record` | `weighing_ticket`, `weighing_ticket_decision` | Actif ; **saisie humaine**, aucun connecteur de pont-bascule |
| Missions et rotations | `POST /api/v1/missions`, `POST /api/v1/missions/{id}/events` — `dispatch/service.py` | Session | `mission`, `mission_event`, `rotation` | Actif |
| Compteurs d'engins | `POST /api/v1/vehicles/{id}/meter-readings` — `fleet/records.py::record_reading` | Session | `vehicle_meter_reading` | Actif |
| Carburant | `POST /api/v1/fuel/issues`, `/fuel/pumps/{id}/meter-readings`, `/fuel/tanks/{id}/receipts`, `/fuel/tanks/{id}/stocktakes`, `/fuel/purchases/{id}/receipts` — `fuel/service.py` | Session | `fuel_issue`, `fuel_pump_meter_reading`, `fuel_stock_movement`, `fuel_stocktake`, `fuel_purchase_receipt` | Actif |
| Atelier | `POST /api/v1/work-orders`, `/work-orders/{id}/progress` — `maintenance/router.py` | Session | `work_order`, `work_order_event` | Actif |
| HSE | `POST /api/v1/hse/incidents` (`hse/router.py`), `POST /api/v1/hse/inspections` (`hse/inspections.py`) | Session | `hse_incident`, `hse_inspection`, `hse_inspection_answer` | Actif |
| Qualité des données (exécution) | `POST /api/v1/data-quality/runs` — `data_quality/router.py` | Session + `supervision.quality.run` | `data_quality_run`, `data_quality_result` | Actif |

Aucun flux n'importe de fichier (CSV, Excel) ni ne lit une API tierce. Aucun ERP n'est alimenté. La passerelle IA
(`app/core/ai_gateway.py`) est une **sortie** de texte agrégé, coupée par défaut ; elle n'ingère rien.

### 1.2 GPS traceur

| Propriété | État | Preuve et limite |
|---|---|---|
| Point d'entrée | PRÉSENT | Corps lu en flux borné (`MAX_GPS_PAYLOAD_BYTES`, 16 Kio pour `minefleet-json-v1`), délai de 10 s, `application/json` exigé, paramètres de requête inconnus refusés (`reject_unknown_query`). Aucune transaction ouverte pendant la lecture du corps. |
| Authentification machine | PRÉSENT | `ingest_tracker` : le tenant du jeton n'est qu'un sélecteur RLS jusqu'à la vérification du secret (`gps_authenticated_device.py::resolve_authenticated_gps_device`, `gps_credential_verify.py`). Liaison non révoquée, engin non retiré, société active, `device_id` du message égal à celui de la liaison. Débit : 1 000 requêtes/min par adresse avant authentification, 60/min par liaison après. Tests : `tests_unit/test_gps_authenticated_device.py`, `tests_unit/test_gps_credential_verify.py`, `tests/test_gps_payload_ingestion_db.py`. |
| Contrat | PRÉSENT | Registre d'adaptateurs (`gps_payload_adapters.py`, un seul : `minefleet-json-v1`), clés JSON répétées et profondeur excessive refusées, tenant/site/véhicule interdits dans le corps. Bornes physiques dans `gps_contract.py::valid_gps_position` (latitude, longitude, vitesse ≤ 250 km/h, cap, précision). Tests : `tests_unit/test_gps_payload_adapters.py`, `tests_unit/test_gps_contract.py`, harnais `tests/gps_adapter_contract.py`. |
| Idempotence | PRÉSENT | Deux verrous dans le même point de sauvegarde : séquence strictement croissante par liaison (`gps_sequence.py::advance_gps_sequence`, `INSERT … ON CONFLICT … WHERE last_sequence < EXCLUDED.last_sequence`) et unicité `uq_fgp_device_time (tenant_id, device_id, recorded_at)` (`0022_gps_positions.py`, `gps_position_write.py`). Un doublon répond **409**, pas un accusé de rejeu. Tests : `tests/test_gps_simulateur_degrades.py::test_doublon_sans_effet_et_compteur_non_avance`, `tests_unit/test_gps_sequence.py`. |
| Horodatage | PRÉSENT | `recorded_at` (appareil) et `received_at` (serveur, `clock.now()` à la réception) stockés tous deux, jamais corrigés. Drapeaux `late` (> `gps_late_threshold_seconds`, 900 s par défaut) et `clock_skew_suspect` (> 300 s) calculés à l'écriture (`gps_position_write.py::_drapeaux_qualite`, migration 0084). Test : `tests/test_gps_quality_flags.py`. |
| Tardifs | PRÉSENT | Acceptés jusqu'à 24 h (`valid_gps_position`). Politique « la mesure la plus récente fait foi » : un point ancien est stocké mais n'ouvre ni ne rouvre d'état d'alerte. Test : `tests/test_gps_late_state_contract.py::test_point_tardif_plus_ancien_ne_touche_aucun_etat`. |
| Hors ordre | PARTIEL | Un point **de séquence inférieure** est refusé (409) et perdu (`test_gps_simulateur_degrades.py::test_hors_ordre_refuse_et_historique_coherent`). Un point de séquence supérieure mais d'horodatage plus ancien est accepté. La cible d'origine (`INTEGRATION_GPS_OFFLINE.md` §1.3 : insérer à sa place) n'est donc tenue que si l'appareil numérote dans l'ordre d'émission. Recalcul des géofences après un point tardif : ABSENT. |
| Quarantaine | PARTIEL | Seul l'horodatage futur (> 2 min) est parqué dans `fleet_gps_quarantined_position` (migration 0094), via une session détachée pour survivre au refus (`gps_future_quarantine.py`). Consultation et rejet motivé par API (`GET/POST /vehicles/{id}/gps/quarantine…`). Coordonnées invalides, point trop ancien, point antérieur à l'association, séquence rejouée : **refus sans trace**. Test : `tests/test_gps_future_quarantine.py`. |
| Journalisation | ABSENT | Aucun `logger` dans `gps_tracker_ingest.py` ni dans les adaptateurs. Le seul journal est `gps_quarantine_write_failed` (échec d'écriture de la quarantaine). L'application n'a pas de journal d'accès HTTP (`app/main.py::request_meta` pose un identifiant de requête sans journaliser) et `infra/deploy/Caddyfile` ne contient pas de directive `log` : journal d'accès du proxy en production NON VÉRIFIÉ. Les métriques `GET /gps/metrics` (`gps_metrics.py`) mesurent latence et fraîcheur des points **acceptés** seulement. |
| Rejeu par l'émetteur | PRÉSENT | Renvoi sûr : aucune double écriture, séquence non avancée sur refus. Mais l'émetteur ne distingue pas « déjà reçu » de « refusé » (409 dans les deux cas, voir `GPS_INGESTION_BOUNDARY.md`). |
| Retraitement serveur | ABSENT | Aucun message brut conservé (`telematics_raw_event` prévu par `INTEGRATION_GPS_OFFLINE.md` §1.5, jamais créé ; dossier de décision `docs/audit/LEDGER_BRUT_RETENTION_OPTIONS.md`). Impossible de rejouer un message après correction d'un décodeur. |
| RLS | PRÉSENT | `set_tenant_context` depuis le jeton, RLS forcée sur les tables GPS (`DATA_CATALOG.md`). Test global `tests/test_database.py::test_dbt40_every_table_is_global_or_tenant_scoped_with_forced_rls` (le préfixe « dbt » y désigne les tests de base de données du dépôt, pas l'outil dbt). |
| Historisation | PRÉSENT | `fleet_gps_position` en ajout seul (trigger `tg_fleet_gps_position_append_only`, 0056). |

### 1.3 GPS téléphone, en direct

| Propriété | État | Preuve et limite |
|---|---|---|
| Authentification | sans objet | Session utilisateur ; partage lié à la session (`phone_point` : `share.auth_session_id`). |
| Idempotence | PARTIEL | Pas de clé : un point dont `recorded_at` ≤ dernier point reçu est refusé (409). Un renvoi après réponse perdue est donc refusé, pas reconnu. Débit : un point toutes les 5 s. |
| Horodatage | PRÉSENT | `recorded_at` du téléphone et `received_at` serveur. Les drapeaux `late` et `clock_skew_suspect` **ne sont pas calculés** pour ce chemin (colonnes laissées NULL dans `phone_point`). |
| Tardifs, hors ordre | ABSENT | Fenêtre [max(début du partage, maintenant − 2 min) ; maintenant + 5 s], sinon 422 ; plus ancien que le dernier point : 409. C'est le rôle du canal différé. |
| Quarantaine, journal | ABSENT | Refus renvoyé au téléphone, sans trace serveur. |
| RLS | PRÉSENT | Écriture sous le contexte de la session. |

### 1.4 GPS téléphone, différé (lots hors ligne)

| Propriété | État | Preuve et limite |
|---|---|---|
| Activation | PARTIEL | Route présente mais 404 tant que `MF_GPS_DEFERRED_ENABLED` n'est pas activé. Lot de 100 points et 64 Kio au plus, 4 320 points par partage (`gps_deferred_contract.py`). |
| Idempotence | PRÉSENT | `client_point_id` + empreinte du point (`client_point_fingerprint`) : statut par point `accepted`, `duplicate`, `conflict` ou `rejected`. Tests : `tests/test_gps_deferred_persistence.py`, `tests/test_gps_deferred_concurrency.py`, `tests/test_gps_deferred_api.py`. |
| Tardifs, hors ordre | PRÉSENT | Points de 12 h au plus, insérés à leur place chronologique (tri, intervalle minimal de 5 s entre captures). Ni alerte ni diffusion temps réel pour un point différé. |
| Journal | PARTIEL | Le statut par point est rendu au client ; rien n'est gardé côté serveur pour un point rejeté. |

### 1.5 TPMS (passerelles de capteurs de roue)

| Propriété | État | Preuve et limite |
|---|---|---|
| Point d'entrée | PARTIEL | Complet mais **coupé par défaut** ; aucune passerelle réelle raccordée (`INDUSTRIAL_IOT_WHEEL_SAFETY_ADR.md`). Test d'activation : `tests/test_iot_telemetry_http.py::test_disabled_route_is_absent_and_activation_requires_approved_limits`. |
| Authentification machine | PRÉSENT | `authenticate_gateway` : identifiant, secret vérifié contre `iot_gateway_credential.verifier`, révocation, validité, passerelle **physique** enregistrée, société et site actifs. Capteur résolu **dans** la passerelle authentifiée. Tests : `tests/test_iot_machine_ingestion_security.py` (rotation, révocation, autre société, société suspendue, site désactivé, débit). |
| Contrat | PRÉSENT | `tpms_request.py::TpmsMessage` (modèle strict, clés répétées refusées, NaN refusés, fuseau obligatoire). Pas d'identifiant de version de contrat dans le message ni dans la ligne stockée. |
| Idempotence | PRÉSENT | `uq_iot_wheel_event (tenant_id, sensor_id, external_event_id)` + empreinte du contenu normalisé (`measurement_identity.py::measurement_digest`). Réponse `ACCEPTED`, `REPLAYED` (même contenu) ou 409 (contenu différent, la première mesure est gardée). Tests : `test_iot_telemetry_http.py::test_replay_after_lost_response_is_safe_and_divergence_is_refused`, `…::test_concurrent_identical_requests_store_one_measurement`. |
| Horodatage | PRÉSENT | `measured_at` (capteur) et `received_at` (serveur). Fenêtre `iot_future_tolerance_seconds` (30 s) et `iot_maximum_age_seconds` (3 600 s), réglables (`measurement_time.py`). Test : `test_iot_machine_ingestion_security.py::test_stale_or_future_event_is_refused_without_write`. |
| Hors ordre | PARTIEL | Aucune séquence : une mesure plus ancienne qu'une autre déjà reçue est acceptée dans la fenêtre. Son effet sur l'état de revue d'une roue n'a pas été établi ici (NON VÉRIFIÉ). |
| Quarantaine, journal | ABSENT | Message invalide : 422 sans écriture ni écho (`test_iot_telemetry_http.py::test_invalid_messages_are_refused_without_echo_or_write`). Aucune trace serveur du refus. |
| Provenance | PRÉSENT | `source_kind` (`PHYSICAL`/`SIMULATED`) recopié du capteur ; une source simulée ne produit jamais de mesure physique (`test_iot_machine_ingestion_security.py::test_simulated_source_can_never_produce_a_physical_measurement`). |
| Historisation | PARTIEL | `iot_wheel_measurement` n'a **pas** de trigger d'ajout seul (`DATA_CATALOG.md`, section Capteurs) ; les décisions et événements de revue en ont un. |
| RLS | PRÉSENT | `set_tenant_context` puis RLS forcée ; `test_iot_machine_ingestion_security.py::test_credential_of_another_tenant_or_gateway_is_refused`. |

### 1.6 Saisies terrain (session utilisateur)

Mécanisme commun de rejeu : `app/core/idempotency.py` (D-14). Clé liée au tenant **et** au compte, empreinte SHA-256
de méthode + chemin + corps (le corps n'est pas conservé), finalisation dans la transaction métier, rejeu signalé par
`Idempotency-Replayed: true`, clé réutilisée avec un autre corps : 422. Tests : `tests/test_idempotency.py`,
`tests/test_idempotency_fingerprint.py`. Côté navigateur : `frontend/src/lib/offline-outbox.ts`,
`frontend/src/lib/offline-retry.ts`.

| Saisie | Dédoublonnage | Horodatage métier (saisi) et serveur | Tardifs / hors ordre | Preuve |
|---|---|---|---|---|
| Pesée | `Idempotency-Key` facultative ; renvoi identique sans clé → 200 (RM-074) | `weighed_at` saisi, `recorded_at` serveur | 7 jours en arrière (`weighing_backdate_tolerance`), 92 jours pour une correction ; jamais avant le chargement | `dispatch/weighing.py::_check_fields`, `tests/test_weighing_offline.py` |
| Événement de mission | `client_event_id` unique (`uq_me_client_event`, 0012) | `occurred_at` saisi, `recorded_at` serveur | 15 min, 12 h en saisie différée ; antérieur au dernier événement : **refusé** (`before_last_event`) | `dispatch/service.py::_occurred_at`, `tests/test_mission_events_offline.py` |
| Création de mission | `client_request_id` unique (`uq_mission_client_request`, 0014) | — | — | migration 0014 |
| Relevé de compteur | `Idempotency-Key` | `read_at` saisi (ramené à l'heure serveur s'il est en avance), `recorded_at` serveur | 7 jours ; antérieur au dernier relevé : refusé ; baisse et progression invraisemblable refusées | `fleet/records.py::_prepare`, `tests/test_meter_reading_offline.py` |
| Sortie de carburant | `Idempotency-Key` | `requested_at` saisi | 24 h en arrière, 5 s en avance | `fuel/service.py` (création de sortie), `tests/test_fuel_issue_offline.py` |
| Index de pompe, réception, inventaire, réception d'achat | **aucun** | `measured_at` / `occurred_at` saisis | futur refusé ; passé **non borné** pour réceptions et inventaires ; index de pompe strictement croissant | `fuel/service.py` |
| Ordre de travail, note d'avancement | `Idempotency-Key` | `reported_at` saisi | 7 jours (`field_backdate_tolerance`) | `maintenance/service.py`, `tests/test_breakdown_offline.py`, `tests/test_maintenance_note_idempotency.py` |
| Incident HSE | `Idempotency-Key` | `occurred_at` saisi | futur > 10 min refusé ; passé **non borné** (déclaration tardive légitime) | `hse/service.py`, `tests/test_hse.py::test_offline_replay_creates_the_incident_once` |
| Inspection HSE | `Idempotency-Key` | `performed_at` saisi | futur > 10 min refusé | `hse/inspections.py`, `tests/test_hse_inspections.py::test_offline_inspection_replay_creates_it_once` |

Constats transverses :

- **Quarantaine** : sans objet. Un refus revient au saisissant (422/409) ; la file hors ligne du navigateur garde
  l'élément en statut `rejected` (`offline-outbox.ts`). Le serveur ne garde rien.
- **Historisation** : 39 tables sont en ajout seul par trigger (`DATA_CATALOG.md`), dont pesées, mouvements et
  décisions carburant, événements de mission, relevés de compteur. Correction d'une pesée = annulation + ticket
  correctif (`replaces_ticket_id`). Par conception (`docs/ARCHITECTURE.md` §4), toute mutation métier écrit `audit_event` dans sa transaction (partitionné par
  mois, chaîné par `prev_hash`/`row_hash`, migration 0004).
- **Expiration des clés de rejeu** : `expires_at` est posé (7 jours par défaut, `idempotency_ttl`) et la RLS permet
  de supprimer une clé expirée (`test_idempotency.py::test_active_record_cannot_be_deleted_but_expired_record_can`),
  mais **aucune tâche ne les supprime** et `claim` ne tient pas compte de l'expiration. ABSENT.

---

## 2. Couches de données : actuel et cible

### 2.1 Ce qui existe

```mermaid
flowchart LR
  subgraph Entree[Entrée]
    T[Traceur GPS] --> API
    P[Passerelle TPMS<br/>coupée] --> API
    U[Saisie web / hors ligne] --> API
  end
  API[FastAPI<br/>contrat strict, auth, RLS] --> M[(Tables métier<br/>normalisées et contrôlées<br/>à l'écriture)]
  API -. refus horodatage futur .-> Q[(fleet_gps_quarantined_position)]
  M --> L[Calculs à la lecture<br/>indicateurs, coûts, fiabilité]
  M --> DQ[Contrôles qualité<br/>data_quality_run / result]
  L --> UI[Écrans, CSV]
  DQ --> UI
```

| Couche cible | État | Ce qui existe déjà |
|---|---|---|
| **Brut** (message tel que reçu) | ABSENT | Rien. Seule la quarantaine GPS garde des points **déjà décodés** (horodatage futur). |
| **Normalisé** | PRÉSENT | Les tables métier elles-mêmes : décodage et normalisation ont lieu avant l'insertion (`gps_contract.py`, `tpms_request.py`, schémas `StrictModel` de `app/core/http.py` : champ inconnu refusé). Positions et mesures gardent horodatages appareil et serveur. |
| **Contrôlé** | PARTIEL | Contrôles **à l'écriture** (fenêtres, monotonie, plausibilité, unicité, triggers). Contrôles **a posteriori** : 6 contrôles de `app/data_quality/service.py` (`DATA_QUALITY.md`), lancés à la demande seulement (`trigger_source = API`). Pas de statut de qualité par ligne, hormis `late`, `clock_skew_suspect` (GPS) et `source = MANUAL_DEGRADED` (pesées). |
| **Data marts** | ABSENT | Aucune table d'agrégat, aucune vue, aucune vue matérialisée (recherche de `CREATE VIEW` et `MATERIALIZED VIEW` dans `alembic/versions/` : aucune occurrence). `mining_readiness_report` et `data_quality_result` sont des instantanés métier figés, pas des agrégats réutilisables. |
| **Indicateurs** | PRÉSENT, calculés à la lecture | Définitions uniques (`INDICATORS.md`) et accord entre modules vérifié par `tests/test_indicator_consistency.py`. Fonctions : `fleet.contracts.metered_progress`, `dispatch.contracts.measured_loads`, `costs.service`, `fuel.dashboard`, `maintenance/reliability.py`, `dispatch/cycle_statistics.py`. L'écran arrête les données aux 5 dernières minutes rondes (`frontend/src/components/PeriodIndicators.tsx`, `cutoff`). |

### 2.2 Ce qui manque, par ordre d'importance

1. **Traçabilité des refus** : aujourd'hui, un traceur mal configuré ou une passerelle qui dérive est invisible tant
   que personne ne remarque l'absence de points (seule la perte de signal GPS ouvre une alerte,
   `fleet/gps_signal_sweep.py`).
2. **Entretien planifié** des volumes : partitions d'audit et purge GPS (§3.5).
3. **Réconciliation** entre sources (§3.3).
4. **Agrégats** : seulement si la mesure le justifie. Le contrôle le plus lourd mesuré, `GPS_CLOCK_SUSPECT`, prend
   309 ms pour 864 100 positions synthétiques (`DATA_QUALITY.md`). Aucune mesure n'est disponible sur les volumes
   réels de production (NON VÉRIFIÉ).
5. **Couche brute** : utile pour le retraitement, mais conditionnée à une décision de conservation.

---

## 3. Contrats, watermarks, réconciliation, lignage, historisation

### 3.1 Contrats de données

| Élément | État | Détail |
|---|---|---|
| Contrat d'entrée machine | PRÉSENT | GPS : identifiant d'adaptateur `minefleet-json-v1` choisi côté serveur, borne par adaptateur ≤ 1 Mio. TPMS : `TpmsMessage`, déclaré dans OpenAPI (`telemetry_router.py`, `_OPENAPI`). |
| Contrat d'entrée utilisateur | PRÉSENT | Modèles Pydantic stricts ; OpenAPI exporté et client TypeScript régénéré, divergence refusée en CI (`.github/workflows/ci.yml` : `export_openapi.py` puis `git diff --exit-code -- src/api/schema.d.ts`). |
| Version de contrat dans la donnée stockée | ABSENT | Ni `fleet_gps_position` ni `iot_wheel_measurement` ne gardent l'adaptateur ou la version de contrat ayant produit la ligne. |
| Contrat de sortie (export, entrepôt) | PARTIEL | `iot/warehouse_projection.py` définit une projection autorisée « sans déploiement d'entrepôt » ; export CSV de l'historique qualité (`data_quality/export.py`). Pas d'autre contrat de sortie. |
| Catalogue | PRÉSENT | `docs/data_catalog.yaml` + `scripts/gen_data_catalog.py`, vérifié contre la base (`tests/test_data_catalog.py`). |

### 3.2 Watermarks

| Élément | État | Détail |
|---|---|---|
| Haute eau par appareil | PRÉSENT | `fleet_gps_device_sequence.last_sequence` (séquence GPS), `fleet_gps_phone_share.last_recorded_at` (téléphone). Ce sont des garde-fous d'ingestion, pas des repères de traitement. |
| Fraîcheur | PARTIEL | `GET /gps/metrics` (âge des dernières positions, engins en retard) ; sonde des tâches planifiées `infra/deploy/probe-scheduled-jobs.sh` (marqueurs `/var/lib/minefleet-jobs/*.success`). Rien d'équivalent pour TPMS ni pour les saisies. |
| Repère de traitement incrémental | ABSENT | Aucun traitement ne reprend « depuis le dernier point traité » : il n'y a pas de traitement aval. |
| Données tardives et résultats figés | PARTIEL | Les exécutions qualité ne sont jamais recalculées ; une donnée tardive n'apparaît qu'à l'exécution suivante (`DATA_QUALITY.md`, « Données tardives »). Les indicateurs, recalculés à la lecture, intègrent les tardives d'office. |

### 3.3 Réconciliation source / cible

| Élément | État | Détail |
|---|---|---|
| Messages reçus / acceptés / refusés | ABSENT | Aucun compteur. Impossible de dire combien de messages un traceur a envoyés. |
| Stock carburant | PRÉSENT (métier) | Inventaire physique : écart entre solde attendu et compté, mouvement correctif en ajout seul (`FUEL_INVENTORY.md`). Index de pompe contre sorties approuvées : dossiers d'anomalie (`fuel/anomalies.py`). |
| Consommation | PRÉSENT (métier) | Examen de flotte `GET /fuel/consumption-review`, classement en ajout seul (`fuel_consumption_review`, 0109). |
| Compteurs pour le préventif | PARTIEL | Contrat de provenance `maintenance/preventive_meter_reconciliation.py` : aucun cumul brut n'est promu sans approbation ; la vérification documentaire reste externe. |
| Rotations terminées sans pesée, mission sans GPS, capteur muet | ABSENT | Pas de contrôle croisé entre domaines, hormis `WEIGHING_ENTERED_MANUALLY` et `GPS_CLOCK_SUSPECT` dans la qualité. |

### 3.4 Lignage

| Élément | État | Détail |
|---|---|---|
| Lignage des contrôles qualité | PRÉSENT | `data_quality_result.check_version` et `data_source` (tables lues), exportés. |
| Lignage des indicateurs | PARTIEL | Documentaire (`INDICATORS.md`, colonne « Code ») et vérifié par `test_indicator_consistency.py` ; aucune métadonnée de lignage stockée ni renvoyée par l'API. |
| Provenance d'une ligne | PARTIEL | GPS : `source` (`TRACKER`/`PHONE`), `device_id`, `phone_share_id`. TPMS : `source_kind`. Pesée : `source` (`WEIGHBRIDGE`/`MANUAL_DEGRADED`) — saisie humaine dans les deux cas. Version de contrat : ABSENT. |
| Outil de lignage | ABSENT | Aucun, et aucun n'est recommandé (§5). |

### 3.5 Historisation, conservation, entretien

| Élément | État | Détail |
|---|---|---|
| Ajout seul | PRÉSENT | 39 tables protégées par trigger, même contre le propriétaire pour certaines (`DATA_CATALOG.md`). |
| Historique des statuts d'engin | PRÉSENT | `vehicle_status_history`. |
| Historique du site d'un engin | ABSENT | Aucune table trouvée. Conséquence documentée : coût et fiabilité suivent le **site actuel** de l'engin (`INDICATORS.md`, « Différences voulues »). Chemin de changement de site d'un engin : NON VÉRIFIÉ. |
| Versionnement des référentiels (type SCD2) | ABSENT | `row_version` sert la concurrence optimiste, pas l'historique. Exceptions : révisions du réseau minier (`mining_route_revision`), tarifs et budgets en ajout seul. |
| Purge GPS | PARTIEL | `minefleet purge-gps [--days N] [--apply]` (`app/cli.py::purge_gps`) appelle `app.purge_gps_positions` (0056). **Aucun timer** ne la lance (`infra/deploy/systemd/` : 5 timers, aucun pour la purge). La fonction supprime tous les tenants en une seule transaction, après `ALTER TABLE … NO FORCE ROW LEVEL SECURITY` (verrou exclusif sur la table pendant la purge) ; aucune écriture dans `audit_event` trouvée. Durée de 180 jours non approuvée. |
| Purge quarantaine, alertes, mesures TPMS, clés de rejeu | ABSENT | Voir `DATA_CATALOG.md`. Simulation en lecture seule disponible : `minefleet retention-simulate` (`app/governance/retention.py`, `tests/test_retention_simulation.py`). |
| Partitions d'audit | PARTIEL | `minefleet audit ensure-partitions` (rôle propriétaire, réutilise `app.ensure_audit_partitions` de 0004) et `minefleet audit check-partitions` (lecture seule : partition par défaut vide, couverture ≥ M mois) ; unités `minefleet-audit-partitions.{service,timer}` mensuelles fournies **non activées** (`docs/ops/RUNBOOK_RESILIENCE.md` §8). Reste : activation sur serveur, procédure de redistribution de la partition par défaut (DB-03). |

---

## 4. Plan par tranches verticales

Chaque tranche est livrable seule, en une PR, avec migration Alembic si besoin, RLS forcée sur toute nouvelle table
(sinon `test_dbt40_…` échoue) et sans nouveau service. Classement par valeur décroissante à coût égal.

### Tranche 1 — Partitions d'audit entretenues (aucune décision requise)

- **Objectif** : supprimer le risque DB-03 avant qu'il ne se réalise.
- **Contenu** : commande `minefleet ensure-audit-partitions` (rôle propriétaire, comme `purge-gps`), timer mensuel
  sur le modèle de `minefleet-preventive-evaluate.timer` et `run-scheduled-job.sh`, marqueur de réussite lu par
  `probe-scheduled-jobs.sh`, sonde qui passe en CRITIQUE si `audit_event_default` contient une ligne.
- **Migrations** : aucune (la fonction existe).
- **Tests d'acceptation** : commande idempotente (deux appels, mêmes partitions) ; partitions créées avec RLS forcée
  et sans droit pour `mf_app` (comme `test_dbt44_audit_partitions_have_no_grant_for_app`) ; sonde en échec si une
  ligne est insérée dans la partition par défaut.
- **Risques** : faible. Une ligne déjà présente dans la partition par défaut bloque la création de la partition qui
  la couvrirait : la procédure de redistribution doit être écrite avant d'en avoir besoin.

### Tranche 2 — Journal et compteurs des issues d'ingestion machine

- **Objectif** : savoir, par société, site, source et heure, combien de messages ont été acceptés, rejoués ou refusés,
  et pour quel motif. Premier élément de réconciliation source/cible.
- **Contenu** :
  - une ligne de journal JSON par refus **après authentification** (`minefleet.ingest`, motif stable, identifiants,
    jamais de coordonnées, de secret ni de corps) dans `ingest_tracker`, `ingest_gps_atomically`,
    `ingest_tpms_telemetry` ;
  - table `ingestion_outcome_hourly (tenant_id, site_id, source, outcome, hour, count)` en `INSERT … ON CONFLICT DO
    UPDATE`, dans la transaction pour les acceptations, dans une session détachée pour les refus (même schéma que
    `gps_future_quarantine.py`) ;
  - enregistrement de l'adaptateur et de sa version (`minefleet-json-v1`) dans cette table, ce qui donne un premier
    lignage par lot horaire sans toucher aux tables de positions.
- **Migrations** : une table, RLS forcée, sans donnée personnelle.
- **Tests d'acceptation** : pour chaque motif (doublon, hors ordre, trop ancien, futur, coordonnées, liaison
  révoquée), le compteur augmente de 1 et aucune position n'est écrite ; un refus avant authentification n'écrit
  **rien** en base (déni de service) ; un refus n'est pas annulé par le rollback de la requête ; un tenant ne lit pas
  les compteurs d'un autre.
- **Risques** : écriture supplémentaire par message ; bornée par le débit déjà limité à 60 messages/min par liaison.
  Contention sur la ligne horaire d'un site très actif : à mesurer avec `scripts/gps/benchmark_ingest.py` avant
  fusion.
- **Décision requise** : aucune pour les compteurs. Conserver le **corps** des refus relève de la tranche 6.

### Tranche 3 — Contrôles croisés dans le cadre qualité existant

- **Objectif** : réconcilier les domaines sans nouvel outil, en ajoutant des contrôles à `app/data_quality/service.py`
  (versionnés par `check_version`, historisés par `data_quality_run`).
- **Candidats** (chacun indépendant) : rotation déchargée sans pesée valide ; traceur actif sans position sur la
  période ; capteur TPMS enregistré sans mesure ; sortie de carburant dont le compteur précède la dernière
  progression connue ; points GPS en quarantaine en attente.
- **Migrations** : aucune (contrôles dans le code ; la contrainte `ck_data_quality_result_counts` s'applique).
- **Tests d'acceptation** : mêmes états que les contrôles actuels (`CONFORME`, `NON_CONFORME`,
  `DONNEES_INSUFFISANTES`, `NON_AUTORISE`…) ; masquage par permission du module ; temps borné à 15 s par contrôle sur
  un jeu volumineux.
- **Risques** : faux positifs tant que les pratiques terrain ne sont pas connues ; c'est un constat, pas une faute.
- **Décision requise** : aucune pour constater ; un seuil ou une exécution planifiée relève de `DATA_QUALITY.md`,
  « Limites et hors lot ».

### Tranche 4 — Purge planifiée, par lots et tracée

- **Objectif** : appliquer une conservation approuvée sans verrou long.
- **Contenu** : purge GPS par société et par lots bornés, sous le contexte RLS de chaque société (`_for_each_tenant`
  de `app/cli.py`) au lieu de désactiver la RLS forcée sur toute la table ; événement d'audit par société
  (nombre, date limite) ; timer ; extension aux positions en quarantaine, alertes et clés de rejeu expirées.
- **Migrations** : nouvelle fonction de purge (ou adaptation de `app.purge_gps_positions`) qui respecte le trigger
  d'ajout seul.
- **Tests d'acceptation** : une société ne purge jamais une autre ; un lot interrompu reprend sans erreur ; le journal
  d'audit dit qui, quand, combien ; positions référencées par une alerte ouverte conservées
  (exceptions déjà modélisées par `retention.py`).
- **Décision requise** : **oui**, durées de conservation par catégorie (juriste, client) ; voir §6.

### Tranche 5 — Premier agrégat journalier, seulement si la mesure l'exige

- **Objectif** : servir les indicateurs sur 90 jours et plus quand le calcul à la lecture devient trop lent.
- **Préalable** : mesurer sur une copie de volumes réels le temps des routes d'indicateurs (accueil 90 jours) ; ne
  rien construire sous le seuil fixé.
- **Contenu** : table `mart_vehicle_day (tenant_id, site_id, vehicle_id, day, km, engine_hours, measured_tonnes,
  approved_litres, computed_at, source_version)`, RLS forcée ; table `mart_refresh (tenant_id, mart, period_start,
  period_end, refreshed_at, version)` comme repère ; recalcul glissant par société via timer. La fenêtre glissante
  doit couvrir les corrections tardives admises : 7 jours pour compteurs et sorties, **92 jours** pour les pesées
  corrigées.
- **Tests d'acceptation** : pour toute période, l'agrégat égale le calcul existant (même méthode que
  `test_indicator_consistency.py`) ; une pesée corrigée 30 jours plus tard modifie le jour concerné au recalcul
  suivant ; « inconnu » reste distinct de zéro.
- **Risques** : double source de vérité si la définition diverge ; c'est pourquoi le test d'égalité est bloquant.

### Tranche 6 — Couche brute des messages machine

- **Objectif** : retraiter un message après correction d'un décodeur, prouver une ingestion.
- **Contenu** : `telematics_raw_event` prévu par `INTEGRATION_GPS_OFFLINE.md` §1.5 et
  `docs/audit/LEDGER_BRUT_RETENTION_OPTIONS.md` ; corps chiffré ou haché selon la décision.
- **Décision requise** : **oui**, durée, contenu admis, base légale (dossier existant). Rien n'est à construire avant.

### Tranche 7 — Historique du site d'un engin

- **Objectif** : attribuer coûts et fiabilité au site **de la période** et non au site actuel.
- **Préalable** : établir si et comment un engin change de site aujourd'hui (NON VÉRIFIÉ).
- **Décision requise** : **oui**, règle métier d'attribution, validée par un exploitant.

### Ce qui demande une décision avant de coder

| Sujet | Décideur | Tranches |
|---|---|---|
| Durées de conservation : positions, quarantaine, alertes, mesures TPMS, clés de rejeu, audit | Juriste, client | 4, 6 |
| Conservation du message brut et de son contenu | Juriste, client | 6 |
| Sources approuvées : fournisseur et modèle de traceur, pont-bascule automatique, passerelle TPMS et seuils | Client, exploitant | 2 (activation TPMS), 6 |
| Activation du GPS téléphone différé | Produit, exploitant | 1.4 |
| Règle d'attribution d'un engin à un site dans le temps | Exploitant | 7 |
| Seuil de déclenchement d'un agrégat (temps de réponse acceptable) | Produit | 5 |

---

## 5. dbt et alternatives légères

### 5.1 Contraintes

- VPS partagé : 6 cœurs, 11 Go de RAM, dont environ 2 Go disponibles sur l'hôte de travail au moment de la rédaction (`free -g`, instantané).
  Conteneur PostgreSQL plafonné à 1 Go (`infra/deploy/docker-compose.prod.yml`, `mem_limit: 1g`), API à 768 Mo.
- Image `postgis/postgis:16-3.4` : pas de `pg_cron` ni de TimescaleDB.
- Invariants du dépôt : migrations Alembic seulement (`docs/ARCHITECTURE.md` §4), RLS forcée sur toute table
  société (`test_dbt40_…`), rôle applicatif `mf_app` sans contournement de la RLS (`test_dbt08_app_role_cannot_bypass_rls`).
- Tâches planifiées existantes : 5 timers systemd (`infra/deploy/systemd/`), boucle par société
  `app/cli.py::_for_each_tenant`, sonde `probe-scheduled-jobs.sh`.

### 5.2 dbt (dbt-core + dbt-postgres)

| Critère | Évaluation |
|---|---|
| Coût d'exécution | Processus Python ponctuel, sans démon ; mémoire non mesurée ici (NON VÉRIFIÉ). Le calcul se fait dans PostgreSQL : le plafond de 1 Go s'applique comme pour une requête applicative. |
| Compatibilité RLS forcée | **Mauvaise.** Sous `mf_app`, sans contexte société, `app.current_tenant_id()` vaut NULL et les modèles lisent 0 ligne. Il faudrait soit un rôle qui contourne la RLS (contraire à ADR-002 et à `test_dbt08`), soit une exécution par société avec la variable de session posée avant chaque modèle, ce que dbt ne fait pas nativement. |
| Tables produites | Créées par `CREATE TABLE AS` : sans RLS forcée ni clés composites tenant ; `test_dbt40` échouerait, sauf schéma séparé et post-hooks pour chaque modèle, que rien ne vérifie. |
| Cycle de vie du schéma | Deuxième outil de DDL à côté d'Alembic : contraire à l'invariant « migrations Alembic uniquement » ; contrôle de dérive (`check_schema_revision.py`, `staging-reset-catalog.sql`) à étendre. |
| Apport réel | Tests de données (`unique`, `not_null`, `relationships`) et lignage graphique. Les deux premiers sont déjà tenus par des contraintes SQL ; le lignage porterait sur des modèles qui n'existent pas encore. |
| Compétences | Une seconde chaîne (SQL Jinja, profils, cibles) pour une équipe réduite. |

**Conclusion** : dbt n'apporte rien tant qu'il n'y a pas plusieurs couches de modèles à enchaîner, et il heurte
deux invariants de sécurité. **Ne pas l'ajouter.** À réexaminer seulement si un entrepôt séparé, hors de la base
transactionnelle et sans RLS, est un jour décidé.

### 5.3 Vues matérialisées PostgreSQL

| Critère | Évaluation |
|---|---|
| RLS | PostgreSQL n'applique pas de politique RLS à une vue matérialisée : tout rôle qui peut la lire voit toutes les sociétés. Il faudrait la masquer derrière une vue filtrée par `app.current_tenant_id()`. |
| Rafraîchissement | `REFRESH MATERIALIZED VIEW` exécute la requête sous l'identité du propriétaire ; avec la RLS forcée et sans contexte société, le résultat serait vide (comportement à confirmer par un essai local avant toute décision). `CONCURRENTLY` exige un index unique et recalcule tout à chaque fois. |
| Incrémental | Aucun : recalcul complet, coûteux sur `fleet_gps_position`. |

**Conclusion** : inadaptées à ce modèle multi-société à RLS forcée.

### 5.4 Recommandation

1. **Pas de nouvel outil.** Le besoin immédiat est l'observabilité et l'entretien (tranches 1 à 4), pas la
   transformation.
2. Pour un agrégat (tranche 5) : **table ordinaire** avec `tenant_id`, clés composites et RLS forcée, créée par
   migration Alembic, alimentée par une commande `minefleet …` lancée par un timer systemd et exécutée société par
   société via `_for_each_tenant` sous `mf_app`. Recalcul glissant d'une fenêtre bornée, repère dans une table
   `mart_refresh`, test d'égalité avec le calcul à la lecture.
3. Pour les contrôles : étendre `app/data_quality` plutôt que d'introduire un cadre de tests de données.
4. Pour planifier : timers systemd et `probe-scheduled-jobs.sh`, déjà surveillés ; pas d'Airflow, pas de `pg_cron`.

---

## 6. Limites de ce document

- Établi par lecture du code et des tests, sans exécution. Les tests cités prouvent l'intention ; leur passage relève
  de la CI.
- Volumes et temps de réponse en production : NON VÉRIFIÉS. Journal d'accès du proxy en production : NON VÉRIFIÉ.
- Effet d'une mesure TPMS plus ancienne sur l'état de revue d'une roue : NON VÉRIFIÉ.
- Comportement exact d'une vue matérialisée sous RLS forcée : à confirmer par essai si l'option revient.
- Les états de ce document vieillissent avec le code : toute PR qui change une ligne du tableau du §0 doit le mettre à
  jour.
