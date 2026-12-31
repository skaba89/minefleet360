# Architecture d'ingénierie des données : état réel et cible (FINAL99 P8-04)

> **Statut** : constat établi en lisant le code de `main` au commit `2d1cd808` (17 décembre 2026), puis cible proposée.
> Aucun code, aucune migration ni aucun outil n'est ajouté par ce document. Aucune suite de tests n'a été exécutée pour le
> rédiger : les tests cités sont des **preuves écrites** dont l'exécution relève de la CI.
>
> **Mise à jour P9-05 (journal d'ingestion)** : migration `0113`, journal en ajout seul des flux GPS traceur et
> TPMS, réconciliation lecture seule et ajout seul de `iot_wheel_measurement`. Les lignes concernées ci-dessous sont
> mises à jour ; le détail, les limites et la procédure de rejeu contrôlé sont au §7. Les tests cités pour P9-05
> (`tests/test_ingestion_journal.py`) ont été exécutés localement ; les autres restent des preuves écrites.
>
> **Mise à jour P9-06 (normalisation incrémentale)** : migration `0115`, curseurs par société et par flux, tables
> normalisées GPS et pesées, réconciliation source ↔ normalisé et commandes `minefleet ingestion-normalize` /
> `ingestion-normalize-reconcile`, rien de planifié (§9). Les tests `tests/test_ingestion_normalization.py` ont été
> exécutés localement.
>
> **Mise à jour P9-07 (data marts)** : migration `0116`, trois dimensions et quatre faits journaliers calculés à la
> lecture (vues `security_invoker` et une fonction SECURITY INVOKER), aucune table ni vue matérialisée, commande
> `minefleet mart-read`, réconciliation testée avec chaque module source (§10). Les tests `tests/test_data_marts.py`
> ont été exécutés localement.
>
> **Mise à jour P11-11 (API analytique)** : routes `GET /api/v1/analytics/{production|fuel|maintenance|availability}`
> et leurs exports CSV, en lecture seule sur les faits de `0116`, sans migration (§10.8). Les tests
> `tests/test_analytics_api.py` ont été exécutés localement.
>
> **Mise à jour P11-09 (saisies terrain rejouées)** : migration `0119`, journal d'ingestion étendu au flux
> `FIELD_REPLAY` (six saisies terrain envoyées avec `Idempotency-Key`), tardifs par repère, quarantaine de
> l'horodatage futur, réconciliation avec les tables métier, écarts listés et rattrapage idempotent du journal
> (§11). Les tests `tests/test_ingestion_field_replay.py` ont été exécutés localement. **Tous les flux ne sont pas
> couverts** : l'état par flux est au §11.1.
>
> **Mise à jour P12-11 (événements de mission et notes d'atelier)** : migration `0120`, même flux `FIELD_REPLAY`
> étendu aux événements et étapes de mission envoyés avec `client_event_id` et aux notes d'avancement d'atelier
> envoyées avec `Idempotency-Key` (§11.7). Les tests `tests/test_ingestion_mission_events.py` ont été exécutés
> localement. Le GPS téléphone reste hors périmètre (canal différé coupé).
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
- L'ingestion est **défensive** (authentification machine, contrat strict, anti-rejeu, fenêtres temporelles, RLS).
  Depuis P9-05, chaque message **authentifié** d'un traceur GPS ou d'une passerelle TPMS laisse une ligne dans
  `ingestion_journal` (issue, motif normalisé, contrat, empreinte, lien vers la ligne produite). Depuis P11-09,
  six saisies terrain envoyées avec `Idempotency-Key` y sont aussi journalisées (flux `FIELD_REPLAY`, §11). Les
  autres saisies utilisateur et le GPS téléphone restent sans trace serveur des refus.
- Les indicateurs sont **recalculés à chaque lecture** depuis les tables métier. Pas de data mart, pas de recalcul
  planifié. Depuis P9-06, une normalisation incrémentale **à la demande** (curseur par société et par flux) existe
  pour les positions GPS et les pesées ; aucun écran ni indicateur ne la lit encore (§9).
- Le contrôle de qualité existe (6 contrôles, historique figé, export). La réconciliation journal / table cible des
  deux flux machine existe en lecture seule (`app.ingestion_reconciliation`, `minefleet ingestion-reconcile`, §7).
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
| Quarantaine des refus | PARTIEL (futur seulement) | ABSENT | ABSENT | ABSENT | PARTIEL (trace `QUARANTINED` d'un horodatage futur, l'élément reste dans la file du terminal, §11) |
| Journalisation des refus | PRÉSENT (après authentification, §7) | ABSENT | PARTIEL (statut par point) | PRÉSENT (après authentification, §7) | PARTIEL (six saisies sous `Idempotency-Key`, après autorisation, §11 ; autres saisies : ABSENT) |
| Réconciliation journal / cible | PRÉSENT (§7) | ABSENT | ABSENT | PRÉSENT (§7) | PARTIEL (six saisies sous `Idempotency-Key`, §11) |
| Rejeu par l'émetteur | PRÉSENT | ABSENT | PRÉSENT | PRÉSENT | PRÉSENT pour 8 saisies |
| Retraitement côté serveur (backfill) | PARTIEL (normalisation dérivée rejouable, §9 ; pas de message brut) | PARTIEL (idem, §9) | PARTIEL (idem, §9) | ABSENT | PARTIEL (pesées seulement, §9) |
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
| Journalisation | PRÉSENT (P9-05) | Table `ingestion_journal` (0113) : une ligne par message authentifié, acceptée dans la transaction de la position, refus et quarantaine dans une session détachée (§7). Tests : `tests/test_ingestion_journal.py`. Avant P9-05, le seul journal était `gps_quarantine_write_failed` (échec d'écriture de la quarantaine), toujours présent. L'application n'a pas de journal d'accès HTTP (`app/main.py::request_meta` pose un identifiant de requête sans journaliser) et `infra/deploy/Caddyfile` ne contient pas de directive `log` : journal d'accès du proxy en production NON VÉRIFIÉ. Les métriques `GET /gps/metrics` (`gps_metrics.py`) mesurent latence et fraîcheur des points **acceptés** seulement. |
| Rejeu par l'émetteur | PRÉSENT | Renvoi sûr : aucune double écriture, séquence non avancée sur refus. L'émetteur ne distingue toujours pas « déjà reçu » de « refusé » (409 dans les deux cas, voir `GPS_INGESTION_BOUNDARY.md`) ; le journal, lui, les distingue (`DUPLICATE`/`DUPLICATE_SEQUENCE` contre `REJECTED`/`SEQUENCE_OUT_OF_ORDER` ou `DUPLICATE_CONFLICT`). |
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
| Contrat | PRÉSENT | `tpms_request.py::TpmsMessage` (modèle strict, clés répétées refusées, NaN refusés, fuseau obligatoire). Pas d'identifiant de version de contrat dans le message ni dans la mesure stockée ; le journal note `tpms-message` version 1 (P9-05). |
| Idempotence | PRÉSENT | `uq_iot_wheel_event (tenant_id, sensor_id, external_event_id)` + empreinte du contenu normalisé (`measurement_identity.py::measurement_digest`). Réponse `ACCEPTED`, `REPLAYED` (même contenu) ou 409 (contenu différent, la première mesure est gardée). Tests : `test_iot_telemetry_http.py::test_replay_after_lost_response_is_safe_and_divergence_is_refused`, `…::test_concurrent_identical_requests_store_one_measurement`. |
| Horodatage | PRÉSENT | `measured_at` (capteur) et `received_at` (serveur). Fenêtre `iot_future_tolerance_seconds` (30 s) et `iot_maximum_age_seconds` (3 600 s), réglables (`measurement_time.py`). Test : `test_iot_machine_ingestion_security.py::test_stale_or_future_event_is_refused_without_write`. |
| Hors ordre | PARTIEL | Aucune séquence : une mesure plus ancienne qu'une autre déjà reçue est acceptée dans la fenêtre. Son effet sur l'état de revue d'une roue n'a pas été établi ici (NON VÉRIFIÉ). |
| Quarantaine | ABSENT | Message invalide : 422 sans écriture de mesure ni écho (`test_iot_telemetry_http.py::test_invalid_messages_are_refused_without_echo_or_write`). |
| Journal | PRÉSENT (P9-05) | Une ligne par message authentifié : `ACCEPTED`, `DUPLICATE` (`REPLAYED`), `REJECTED` (conflit, contrat, capteur inconnu ou de mauvais type, fenêtre de temps, source révoquée). Empreinte identique à `iot_wheel_measurement.digest`. `tests/test_ingestion_journal.py::test_tpms_chaque_issue_journalisee`. |
| Provenance | PRÉSENT | `source_kind` (`PHYSICAL`/`SIMULATED`) recopié du capteur ; une source simulée ne produit jamais de mesure physique (`test_iot_machine_ingestion_security.py::test_simulated_source_can_never_produce_a_physical_measurement`). |
| Historisation | PRÉSENT (P9-05) | `iot_wheel_measurement` a reçu le trigger `tg_iot_wheel_measurement_append_only` (0113). Analyse : aucun chemin applicatif, aucune migration et aucune purge ne modifient ou ne suppriment une mesure ; `mf_app` n'avait déjà que `SELECT, INSERT`. Le trigger protège aussi contre le propriétaire. Une future purge devra passer par une fonction de migration qui en tient compte (comme `app.purge_gps_positions`, 0056). Test : `test_ingestion_journal.py::test_mesure_tpms_en_ajout_seul_meme_pour_le_proprietaire`. |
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

- **Quarantaine** : un refus revient au saisissant (422/409) ; la file hors ligne du navigateur garde l'élément en
  statut `rejected` (`offline-outbox.ts`). Le serveur ne garde aucun corps ; depuis P11-09, il garde une **trace**
  de chaque envoi sous `Idempotency-Key` des six saisies du §11 (issue, motif, empreinte, jamais le contenu).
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
  API -. issue de chaque message machine authentifié .-> J[(ingestion_journal<br/>ajout seul)]
  J --> R[app.ingestion_reconciliation<br/>lecture seule]
  M --> R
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
| **Data marts** | PARTIEL (P9-07) | Faits et dimensions **calculés à la lecture** (migration `0116`, §10) : production pesée par site-jour, carburant, maintenance et disponibilité par engin-jour. Aucune table d'agrégat ni vue matérialisée. `mining_readiness_report` et `data_quality_result` restent des instantanés métier figés. |
| **Indicateurs** | PRÉSENT, calculés à la lecture | Définitions uniques (`INDICATORS.md`) et accord entre modules vérifié par `tests/test_indicator_consistency.py`. Fonctions : `fleet.contracts.metered_progress`, `dispatch.contracts.measured_loads`, `costs.service`, `fuel.dashboard`, `maintenance/reliability.py`, `dispatch/cycle_statistics.py`. L'écran arrête les données aux 5 dernières minutes rondes (`frontend/src/components/PeriodIndicators.tsx`, `cutoff`). |

### 2.2 Ce qui manque, par ordre d'importance

1. **Traçabilité des refus** : faite pour les flux machine en P9-05 (§7). Reste : alerte ou écran quand un traceur
   ou une passerelle accumule des refus (aujourd'hui, lecture par la commande `minefleet ingestion-reconcile`), et
   GPS téléphone.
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
| Version de contrat dans la donnée stockée | PARTIEL (P9-05) | Ni `fleet_gps_position` ni `iot_wheel_measurement` ne gardent l'adaptateur ou la version ; le journal les garde (`contract_id`, `contract_version`) et pointe la ligne produite (`target_id`). |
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
| Messages reçus / acceptés / refusés | PRÉSENT (P9-05, flux machine) | `app.ingestion_reconciliation(from, to)` : par jour UTC, flux et site, acceptés, doublons, refus, quarantaine, lignes cibles, acceptations sans ligne cible, lignes cibles sans journal (§7). Les messages refusés **avant** authentification restent non comptés. |
| Stock carburant | PRÉSENT (métier) | Inventaire physique : écart entre solde attendu et compté, mouvement correctif en ajout seul (`FUEL_INVENTORY.md`). Index de pompe contre sorties approuvées : dossiers d'anomalie (`fuel/anomalies.py`). |
| Consommation | PRÉSENT (métier) | Examen de flotte `GET /fuel/consumption-review`, classement en ajout seul (`fuel_consumption_review`, 0109). |
| Compteurs pour le préventif | PARTIEL | Contrat de provenance `maintenance/preventive_meter_reconciliation.py` : aucun cumul brut n'est promu sans approbation ; la vérification documentaire reste externe. |
| Contrôles croisés entre domaines | PRÉSENT (P9-08) | Rotation terminée sans pesée, mission terminée sans rotation, carburant sur engin hors service, GPS hors affectation, traceur aux refus répétés (lu dans `ingestion_journal`) : `DATA_QUALITY.md`. |
| Mission sans GPS, capteur TPMS muet, traceur actif sans position | ABSENT | Candidats de la tranche 3 non réalisés (§8). |

### 3.4 Lignage

| Élément | État | Détail |
|---|---|---|
| Lignage des contrôles qualité | PRÉSENT | `data_quality_result.check_version`, `data_source` (tables lues) et, depuis P9-08, `parameters` (valeurs appliquées et origine), exportés. Chaque anomalie suivie porte aussi règle en clair, version, tables, paramètres et période (`lineage`). |
| Lignage des indicateurs | PARTIEL | Documentaire (`INDICATORS.md`, colonne « Code ») et vérifié par `test_indicator_consistency.py` ; aucune métadonnée de lignage stockée ni renvoyée par l'API. |
| Provenance d'une ligne | PARTIEL | GPS : `source` (`TRACKER`/`PHONE`), `device_id`, `phone_share_id`. TPMS : `source_kind`. Pesée : `source` (`WEIGHBRIDGE`/`MANUAL_DEGRADED`) — saisie humaine dans les deux cas. Version de contrat et liaison/passerelle émettrice : dans `ingestion_journal` pour les flux machine (P9-05). |
| Outil de lignage | ABSENT | Aucun, et aucun n'est recommandé (§5). |

### 3.5 Historisation, conservation, entretien

| Élément | État | Détail |
|---|---|---|
| Ajout seul | PRÉSENT | 39 tables protégées par trigger, même contre le propriétaire pour certaines (`DATA_CATALOG.md`). |
| Historique des statuts d'engin | PRÉSENT | `vehicle_status_history`. |
| Historique du site d'un engin | ABSENT | Aucune table trouvée. Conséquence documentée : coût et fiabilité suivent le **site actuel** de l'engin (`INDICATORS.md`, « Différences voulues »). Chemin de changement de site d'un engin : NON VÉRIFIÉ. |
| Versionnement des référentiels (type SCD2) | ABSENT | `row_version` sert la concurrence optimiste, pas l'historique. Exceptions : révisions du réseau minier (`mining_route_revision`), tarifs et budgets en ajout seul. |
| Purge GPS | PARTIEL | `minefleet purge-gps [--days N] [--apply]` (`app/cli.py::purge_gps`) appelle `app.purge_gps_positions` (0056). **Aucun timer** ne la lance (`infra/deploy/systemd/` : 5 timers, aucun pour la purge). La fonction supprime tous les tenants en une seule transaction, après `ALTER TABLE … NO FORCE ROW LEVEL SECURITY` (verrou exclusif sur la table pendant la purge) ; aucune écriture dans `audit_event` trouvée. Durée de 180 jours non approuvée. |
| Purge GPS et quarantaine (P11-12) | PARTIEL | Migration `0117` : purge réelle seulement avec `--days` et `--approval` (référence vérifiée aussi en base, `MF003`), société par société, exceptions alerte GPS / incident HSE ouverts appliquées, trace `audit_event` par société et plateforme ; quarantaine purgeable (`DISCARDED` seulement, `--target quarantine`). Toujours **aucun timer** et **aucune durée approuvée**. Détail : `DATA_QUALITY.md`, « Conservation et purges ». |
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

> **Réalisée par P9-05 sous une autre forme** (§7) : un journal par message (`ingestion_journal`) plutôt qu'une table
> de compteurs horaires ; les comptes se lisent par `app.ingestion_reconciliation`. Pas de ligne de journal JSON
> par refus (le journal en base suffit ; seul l'échec d'écriture est journalisé). La mesure de contention prévue
> ci-dessous n'a pas été faite.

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
| Durées de conservation : positions, quarantaine, alertes, mesures TPMS, clés de rejeu, audit, journal d'ingestion | Juriste, client | 4, 6, §7 |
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

---

## 7. Journal d'ingestion (P9-05)

### 7.1 Ce qui est fait

| Élément | Détail |
|---|---|
| Table | `ingestion_journal` (migration `0113`) : société, site, flux (`GPS_TRACKER`, `IOT_TPMS`), canal (`HTTP`), source (`source_ref` : liaison GPS ou passerelle TPMS), appareil (`device_ref` : `device_id` de la liaison, référence externe du capteur), contrat (`contract_id`, `contract_version` : `minefleet-json-v1`/1, `tpms-message`/1), horodatage source et réception, issue (`ACCEPTED`, `DUPLICATE`, `REJECTED`, `QUARANTINED`), motif normalisé (`reason_code`, liste fermée par contrainte), clé de déduplication (`seq:<séquence>` GPS, `<capteur>#<événement>` TPMS), empreinte SHA-256 (`payload_digest`), ligne produite (`target_table`, `target_id`). Ni coordonnées, ni corps, ni secret. |
| Sécurité | RLS forcée par société (`app.apply_tenant_rls`, `SELECT, INSERT` pour `mf_app`), trigger d'ajout seul `tg_ingestion_journal_append_only` (même le propriétaire). Contraintes : une acceptation a une ligne produite et pas de motif, toute autre issue a un motif. |
| Index | `(tenant_id, received_at, flow)` pour la réconciliation ; `(tenant_id, flow, source_ref, dedup_key)` pour reconnaître un rejeu ; `(tenant_id, target_table, target_id)` pour l'écart cible → journal. |
| Écriture | `app/ingestion/journal.py::IngestionTrace`, appelée par `gps_tracker_ingest.py::ingest_tracker` et `iot/telemetry_service.py::ingest_tpms_telemetry`, **après** authentification et limite de débit. Réponses et codes HTTP inchangés (tests existants GPS et TPMS rejoués). |
| Transaction | Acceptation (et rejeu TPMS reconnu, qui est validé) : **même transaction** que la ligne produite. Refus : la requête répond 409/422 et annule sa transaction ; la trace est donc écrite dans une **session détachée** (même mécanisme que la quarantaine GPS), sinon elle serait annulée avec la requête. Quarantaine GPS : même transaction détachée que la ligne de quarantaine. |
| Motifs GPS | `CONTRACT_INVALID` (décodage, 422), `DEVICE_MISMATCH` (401), `TIMESTAMP_TOO_OLD` (> 24 h), `POSITION_INVALID`, `BEFORE_BINDING_ACTIVATION`, `SOURCE_INACTIVE`, `TIMESTAMP_FUTURE` (`QUARANTINED`, lié à la ligne de quarantaine), `DUPLICATE_SEQUENCE` (rejeu identique, `DUPLICATE`), `DUPLICATE_CONFLICT` (même séquence, autre contenu), `SEQUENCE_OUT_OF_ORDER`, `DUPLICATE_DEVICE_TIME` (instant déjà stocké, `DUPLICATE`). |
| Motifs TPMS | `CONTRACT_INVALID`, `SENSOR_UNKNOWN`, `SENSOR_KIND_MISMATCH`, `TIMESTAMP_OUT_OF_WINDOW`, `DUPLICATE_EVENT` (`DUPLICATE`, lié à la mesure existante), `DUPLICATE_CONFLICT` (lié à la mesure gardée), `SOURCE_INACTIVE`. |
| Réconciliation | Fonction `app.ingestion_reconciliation(from, to)` (SECURITY INVOKER, RLS de l'appelant, aucune ligne sans contexte société, 31 jours au plus) : par jour UTC de réception, flux et site, `accepted`, `duplicate`, `rejected`, `quarantined`, `target_rows` (lignes de la table cible reçues ce jour-là : positions `TRACKER`, mesures TPMS), `accepted_missing_in_target`, `target_rows_without_journal`. Commande `minefleet ingestion-reconcile --tenant-id … --from … --to …` (JSON, transaction READ ONLY annulée). |
| Ajout seul `iot_wheel_measurement` | Trigger ajouté (voir §1.5). |
| Tests | `backend/tests/test_ingestion_journal.py` : chaque issue GPS et TPMS par la vraie API, refus avant authentification sans trace, panne du journal sans effet sur la réponse, isolation (lecture et écriture d'une autre société refusées), `mf_app` sans UPDATE/DELETE/TRUNCATE, trigger contre le propriétaire, réconciliation et ses écarts, CLI, aller-retour de migration (et refus du retour arrière hors test). |

### 7.2 Lecture des écarts

- `accepted_missing_in_target > 0` : une acceptation journalisée dont la ligne cible n'existe plus. Cause attendue :
  `minefleet purge-gps --apply` (les identifiants du journal ne sont pas des clés étrangères, voulu pour que le journal
  survive à la purge). Toute autre cause est une anomalie à examiner.
- `target_rows_without_journal > 0` : une ligne cible écrite hors des deux routes journalisées : données antérieures au
  déploiement de `0113`, jeu de démonstration (`app/demo/gps.py` appelle le service interne sans trace), écriture
  directe en base. À zéro attendu pour les jours postérieurs au déploiement, hors démonstration.
- `rejected` ou `quarantined` en hausse pour une source : traceur mal réglé (horloge, séquence remise à zéro),
  capteur non enregistré, passerelle en retard. Le détail se lit dans le journal par `source_ref`, `device_ref` et
  `reason_code`.

### 7.3 Rejeu contrôlé (procédure, aucun rejeu automatique)

Le serveur ne garde **aucun corps** de message (couche brute absente, tranche 6) : un rejeu ne peut venir que de
l'émetteur. Procédure :

1. **Constater** : `minefleet ingestion-reconcile --tenant-id <société> --from <jour> --to <jour>`, puis lire les
   lignes `REJECTED` du journal de la période (requête en lecture seule sous le contexte de la société), groupées par
   `source_ref`, `device_ref`, `reason_code`.
2. **Corriger la cause** chez l'émetteur ou dans le référentiel (horloge du traceur, enregistrement du capteur,
   liaison révoquée), avec une demande tracée (ticket) et l'accord de l'exploitant.
3. **Rejouer par la route normale**, jamais par écriture directe : la passerelle TPMS renvoie les événements avec le
   **même** `external_event_id` tant qu'ils sont dans la fenêtre `iot_maximum_age_seconds` ; le résultat est
   `ACCEPTED` si la mesure manquait, `DUPLICATE` si elle existait (aucune double écriture). Pour le GPS traceur, une
   séquence inférieure à la dernière acceptée reste refusée (`SEQUENCE_OUT_OF_ORDER`) : un point perdu ne peut pas
   être réinséré par cette route ; seul le canal différé du téléphone (coupé par défaut) insère à sa place.
   Un point en quarantaine n'est jamais promu : il est seulement rejeté motivé.
4. **Vérifier** : relancer la réconciliation ; le journal garde la ligne du refus initial **et** celle du rejeu (ajout
   seul), ce qui fait la preuve du rejeu.
5. **Interdits** : écrire directement dans `fleet_gps_position` ou `iot_wheel_measurement` (l'écart apparaît en
   `target_rows_without_journal`), désactiver un trigger, modifier ou supprimer une ligne du journal.

### 7.4 Limites

- P9-05 ne journalisait que les flux **machine**. Depuis P11-09, six saisies terrain sous `Idempotency-Key` le sont
  aussi (§11). GPS téléphone direct et différé (session utilisateur, différé coupé par défaut) : non couverts.
- Refus **avant** authentification (jeton absent ou faux, type de contenu, taille, délai de lecture) et refus pour
  **débit** (429) : non journalisés, volontairement (sinon n'importe qui remplirait la base). Le volume journalisé est
  donc borné par les limites de débit par liaison (60/min) et par passerelle.
- Trace d'un refus écrite au mieux : si la session détachée échoue, la réponse est inchangée, l'échec est journalisé
  (`ingestion_journal_write_failed`, logger `minefleet.ingest`, identifiants et type d'erreur seulement) et la ligne
  manque. Les acceptations, elles, ne peuvent pas manquer (même transaction).
- GPS : un rejeu de même séquence d'un point accepté **avant** le déploiement du journal est classé `DUPLICATE`
  sans comparaison de contenu (aucune empreinte antérieure).
- L'empreinte porte sur le contenu normalisé (coordonnées comprises pour le GPS) : non réversible en pratique, mais
  pseudonyme ; classée donnée de gestion dans `docs/data_catalog.yaml`.
- **Aucune purge** du journal (une ligne par message accepté ou refusé) : durée de conservation à décider (§4,
  tableau des décisions).
- Réconciliation : performance non mesurée sur des volumes réels (NON VÉRIFIÉ) ; jour en UTC, non dans le fuseau du
  site.
- Pas d'écran ni de route API : les exposer touche des fichiers réservés à d'autres lots (routeur principal, matrice
  d'autorisation, contrat OpenAPI). Lecture par la commande d'exploitation seulement.

### 7.5 Suite proposée

1. Route en lecture `GET /ingestion/reconciliation` (permission de supervision existante à choisir) et écran
   d'exploitation ; nécessite la matrice d'autorisation et le contrat OpenAPI.
2. Contrôle qualité « source machine en refus répétés » dans `app/data_quality` (tranche 3), lu depuis le journal.
3. Journal du GPS téléphone différé quand il sera activé (le statut par point existe déjà).
4. Décision de conservation du journal, puis purge par lots et par société (tranche 4).
5. Couche brute (tranche 6) : seule elle permettrait un rejeu côté serveur.

## 8. Contrôles croisés et anomalies suivies (P9-08)

### 8.1 Ce qui est fait (tranche 3, en partie)

- Cinq contrôles croisés ajoutés à `app/data_quality/service.py`, dans le cadre existant (états, masquage par
  module, historique, export) : voir `DATA_QUALITY.md`.
- **Réconciliation avec le journal d'ingestion** (§7.5, point 2) : `GPS_TRACKER_REJECTIONS` lit `ingestion_journal`
  (flux `GPS_TRACKER`) par traceur et par site sur la période et signale une part de refus et de quarantaine
  supérieure au paramètre.
- Paramètres de détection par société (`data_quality_threshold`, ajout seul), tous **valeurs de travail**.
- Anomalies suivies : `data_quality_anomaly` et `data_quality_anomaly_event` (ajout seul), cycle, responsable,
  lignage, export CSV, signal de la tour de contrôle.
- Migration 0114 : RLS forcée et trigger d'ajout seul sur les trois tables ; aller-retour testé.
- Aucun nouvel outil, aucune dépendance (ni dbt, ni file de messages, ni orchestrateur).

### 8.2 Les deux `xfail` de `tests/test_retention_simulation.py`

**Mise à jour P11-12** : les deux défauts sont corrigés par la migration `0117` et les deux `xfail` sont retirés
(les tests passent) ; voir `DATA_QUALITY.md`, section « Conservation et purges ». Analyse d'origine (P9-08) :

| Test | Cause | Recommandation |
|---|---|---|
| `test_defect_gps_purge_function_writes_an_audit_trace` | `app.purge_gps_positions` (fonction propriétaire, toutes sociétés) supprime des positions sans écrire dans `audit_event` : une purge n'est pas tracée en base. La commande `minefleet purge-gps` affiche seulement le nombre de lignes sur la sortie standard, sans trace durable. | Garder. Le correctif est une migration qui fait écrire à la fonction un événement d'audit par société (nombre de lignes, borne), livrée avec la tranche 4 (purge planifiée). Le `xfail` strict passera alors en échec et devra être retiré dans la même PR : c'est son rôle. |
| `test_defect_gps_quarantine_has_a_purge_path` | Aucune fonction ni route ne supprime `fleet_gps_quarantined_position` : la quarantaine n'est jamais purgée et survit à la purge des positions. | Garder. Le correctif dépend d'une **décision juridique** de durée de conservation (catalogue des données) ; le coder avant serait inventer une durée. |

Ces deux `xfail` documentent des défauts réels et connus ; les supprimer masquerait le défaut, les transformer en
`skip` empêcherait de voir leur correction.

### 8.3 Suite proposée

1. Contrôles candidats restants : traceur actif sans position sur la période ; capteur TPMS enregistré sans mesure ;
   passerelle TPMS aux refus répétés (même modèle que `GPS_TRACKER_REJECTIONS`, flux `TPMS`) ; positions en
   quarantaine en attente ; mission terminée sans position GPS.
2. Ouverture planifiée des anomalies (commande d'exploitation), après mesure du coût sur des volumes réels.
3. Route `GET /ingestion/reconciliation` et écran (§7.5, point 1).
4. Notification des anomalies : nécessite un canal de notification non lié aux alertes GPS.
5. Décisions du propriétaire : dépendance XLSX ; validation ou réglage des quatre valeurs de travail ; durée de
   conservation des anomalies et réglages.

## 9. Normalisation incrémentale, première tranche (P9-06)

### 9.1 Choix des domaines

| Domaine | Retenu | Raison |
|---|---|---|
| GPS (positions, toutes sources d'un engin) | **oui, table** | Flux le plus volumineux et seul à recevoir des points **tardifs** (24 h traceur, 12 h téléphone différé) et **hors ordre** (§1.2). La qualité d'un point (`gps_history.py::classify`) dépend du **dernier point retenu** : calcul en chaîne, non exprimable simplement par une vue, aujourd'hui refait à chaque lecture sur 24 h au plus. La table rend la qualité, le segment et le trou de signal disponibles sur toute la période, sans recopier de coordonnées. |
| Pesées | **oui, table** | Seule source de **tonnage mesuré** (CLAUDE.md : le GPS ne prouve pas la charge). Une correction (jusqu'à 92 jours) ou une décision tardive change le statut d'un ticket ancien : cas typique de retraitement. La chaîne de corrections (ticket d'origine, rang) exige une requête récursive, absente aujourd'hui. |
| TPMS | non | Coupé par défaut, aucune passerelle réelle raccordée (§1.5) : rien à normaliser de réel. |
| Missions et rotations | non | Lignes **modifiées en place** (statut, horaires) sans instant de modification fiable : un curseur demanderait un `updated_at` ou un trigger, hors de cette tranche. |
| Carburant | non (tranche suivante) | Même modèle que les pesées (sortie + décisions en ajout seul) ; à faire après validation de cette tranche. |

### 9.2 Ce qui est fait

| Élément | Détail |
|---|---|
| Migration `0115` | `normalization_watermark` (clé société + flux), `gps_position_normalized`, `weighing_ticket_normalized` : RLS forcée (`app.apply_tenant_rls`), `mf_app` en `SELECT, INSERT, UPDATE`, **aucune suppression** applicative. Index de curseur `ix_fgp_received` sur `fleet_gps_position`, `ix_wt_recorded`, `ix_wtd_decided`. Fonction `app.normalization_reconciliation(from, to)`. Aller-retour testé ; retour arrière refusé hors local/test/CI (`guard_destructive`). |
| Provenance | Clé primaire = clé de la ligne source (`gps_position_id`, `weighing_ticket_id`), **clé étrangère `ON DELETE CASCADE`** : une purge de rétention emporte la ligne dérivée (testé). Chaque ligne porte `rule_version` (`gps-norm-2` depuis le 29-12 : premier point confirmé par le suivant, décision D1 ; `weighing-norm-1`) et `normalized_at`. |
| GPS normalisé | `quality` (`OK`, `IMPRECISE`, `DUPLICATE_TIME`, `IMPLAUSIBLE_JUMP` ; `OUT_OF_ORDER` réservé, jamais produit en ordre d'enregistrement), `prev_retained_position_id`, `segment_s`, `segment_m` (seulement entre deux points retenus à 10 min au plus, règle `GAP` de `distance_km`), `gap_before`, `arrived_out_of_order` (un point enregistré plus tard a été reçu plus tôt), `delay_s` (réception − enregistrement). Règles **importées** de `app/fleet/gps_history.py` (précision ≤ 100 m, saut ≤ 150 km/h, trou > 10 min) : pas de seconde définition. |
| Pesée normalisée | `status` (`VALID`, `PENDING_APPROVAL`, `VOIDED`, même règle que `dispatch/weighing.py::_status`), `counts_as_measured`, `root_ticket_id`, `correction_rank`, `replaced_by_ticket_id`, `last_change_at`, copie des clés (site, mission, rotation, engin), `weighed_at`, `net_kg`. |
| Traitement | `app/ingestion/normalization.py::normalize`, par société et par flux : verrou consultatif de session (`pg_try_advisory_lock`, connexion dédiée), lots transactionnels (lignes + curseur dans la même transaction), écriture `ON CONFLICT … DO UPDATE … WHERE … IS DISTINCT FROM`. |
| Curseur GPS | `(received_at, gps_position_id)` de `fleet_gps_position`. Pour chaque engin touché par un lot : recherche de l'**ancre** (dernier point normalisé retenu enregistré avant le plus ancien point du lot), recalcul de la chaîne depuis l'ancre, réécriture des points déjà normalisés qui suivent s'ils changent. Sans ancre : contexte de 24 h avant le point le plus ancien, seuls les points du lot et suivants sont écrits. |
| Curseur pesées | `(instant serveur, ticket)` sur l'union : enregistrement d'un ticket, décision (`decided_at`), enregistrement d'un ticket correctif (qui change le ticket remplacé). Chaque ticket touché est recalculé en entier. |
| Réconciliation | `app.normalization_reconciliation` (SECURITY INVOKER, aucune ligne sans contexte société, 31 jours au plus), par **jour UTC de l'instant métier** (enregistrement GPS, pesée), flux et site : `source_rows`, `normalized_rows`, `pending_rows` (source sans ligne normalisée, après le curseur : pas encore due), `missing_rows` (avant le curseur : **écart à examiner**), `stale_rows` (autre version de règle, ou statut de pesée changé depuis le dernier passage), `kept_rows` (points retenus, pesées mesurées). |
| Commandes | `minefleet ingestion-normalize --tenant-id … [--flow gps\|weighing\|all] [--dry-run] [--batch-size N] [--max-rows N]` (JSON par flux ; codes 0 à jour, 1 travail restant, 2 refus, 3 échec, 4 déjà en cours) et `minefleet ingestion-normalize-reconcile --tenant-id … --from … --to …` (lecture seule, transaction annulée). Rôle applicatif, RLS de la société. |
| Simulation de conservation | `app/governance/retention.py` : une clé étrangère `ON DELETE CASCADE` entrante n'est plus comptée comme blocage de purge (`referenced_by`) mais listée dans `deleted_in_cascade` ; pour `fleet_gps_position` : `gps_position_normalized`. Aucune purge activée, aucune règle de conservation propre aux tables dérivées (elles suivent leur source). |
| Contexte société | `normalize` reçoit la fonction qui pose le contexte RLS ; seule `app/ingestion/cli.py::normalize_tenant` (module autorisé par `tests/test_architecture.py`) la fournit. |
| Tests | `backend/tests/test_ingestion_normalization.py` (10 tests, exécutés localement, voir §9.5). |

### 9.3 Valeurs de travail (non qualifiées)

| Paramètre | Valeur | Rôle |
|---|---|---|
| `COMMIT_LAG` | 2 min | Horizon = maintenant − 2 min : une ligne horodatée par une transaction encore ouverte a le temps d'être validée. |
| `REPROCESS_WINDOW` | 15 min | Chaque passage relit 15 min avant le curseur (lignes validées en retard au-delà de l'horizon). Une ligne validée plus de 15 min + 2 min après son horodatage serveur est **manquée** et apparaît en `missing_rows`. |
| `GPS_LATE_WINDOW` | 24 h | Contexte recherché quand aucun point retenu antérieur n'est normalisé ; égal à la tolérance d'acceptation du traceur. |
| Lot, plafond | 2 000 lignes (≤ 10 000), 50 000 par passage (≤ 500 000) | Borne le travail et la durée de chaque transaction (délai d'instruction de 30 s du moteur). |

Le retard **métier** (point enregistré il y a 20 h, pesée corrigée 30 jours plus tard) n'a pas de borne dans ce
traitement : le curseur porte sur l'instant **serveur**, donc tout événement tardif est vu au passage suivant ; seule
la fenêtre de contexte GPS (24 h) borne la recherche d'ancre.

### 9.4 Reprise, à blanc, ce qui n'est pas fait

- **Reprise** : un échec (base ou autre) annule le lot en cours ; le curseur reste celui du dernier lot validé ;
  `last_run_status = FAILED` et `last_error_code` (SQLSTATE ou nom de classe, jamais un message) sont écrits à part.
  Relancer la même commande suffit. Pas de compteur cumulé : rien ne peut être compté deux fois.
- **À blanc** (`--dry-run`) : tous les lots dans une transaction annulée ; le résultat donne lignes lues et lignes qui
  seraient écrites ; curseur et tables inchangés.
- **Changement de règle** : changer `RULE_VERSIONS` fait repartir le flux du début au passage suivant (lignes
  réécrites avec la nouvelle version, `stale_rows` signale les anciennes entre-temps).
- **Rien n'est planifié** : pas de timer systemd, pas de boucle sur toutes les sociétés (`--tenant-id` obligatoire).
  L'activation, sa fréquence et l'ajout d'une boucle `_for_each_tenant` sont des décisions du propriétaire.
- **Aucun lecteur** : aucun écran, indicateur ni route ne lit encore les tables normalisées ; aucune route n'a été
  ajoutée (fichiers réservés : routeur principal, matrice d'autorisation, contrat OpenAPI). Une route de lecture
  exigerait une permission de supervision et les droits par site.

### 9.5 Mesures et tests exécutés

Mesure locale, **jeu fictif** sur le VPS de développement partagé (6 cœurs, mémoire libre ≈ 0,5 à 0,8 Go au moment
de la mesure, base PostgreSQL de test dans un conteneur, autres charges présentes) : une seule exécution par cas, sans
répétition ni intervalle de confiance. Ces chiffres **ne valent pas performance de production** (NON VÉRIFIÉ sur
volumes réels).

| Cas | Lignes lues | Lignes écrites | Durée |
|---|---|---|---|
| Premier passage, 20 engins × 1 000 points (20 000 positions), lots de 2 000 | 20 000 | 20 000 | 6,4 s |
| Second passage immédiat (fenêtre de 15 min relue) | 620 | 0 | 0,16 s |
| 200 points tardifs hors ordre (10 par engin), recalcul des chaînes | 820 | 200 | 2,3 s |

Tests `tests/test_ingestion_normalization.py` (exécutés localement, 10 réussis) : deux exécutions = mêmes lignes
(horodatages compris) ; point hors ordre et point tardif de 20 h, avec égalité au calcul complet de la chaîne ;
reprise après panne au milieu (lot 2 sur 3) sans doublon et égale au calcul complet ; verrou tenu ailleurs et deux
exécutions réellement simultanées (fil parallèle) ; à blanc, plafond et horizon ; pesées corrigées puis annulées plus
tard (écart `stale_rows` puis résorbé) ; isolation entre sociétés (lecture, écriture, mise à jour, sans contexte),
absence de DELETE pour `mf_app` ; réconciliation et ligne « manquante » ; commandes CLI et codes de retour ; purge en
cascade ; aller-retour de migration.

### 9.6 Limites

- **Construction des index** `ix_fgp_received` (et des deux index des pesées) sans `CONCURRENTLY` (transaction
  Alembic) : bloque les insertions GPS pendant la construction. Durée NON MESURÉE sur des volumes réels ; sur une base
  volumineuse, prévoir une fenêtre ou créer l'index à part avant la migration (décision du propriétaire).
- **Volume** : une ligne normalisée par position (taille de `fleet_gps_position` à peu près doublée en lignes, sans
  coordonnées). Conservation alignée sur la source par la cascade.
- **Chaîne sans ancre** : pour le premier point d'un engin ou après une longue absence de points retenus, la chaîne
  commence au contexte de 24 h ; elle peut différer, au premier point, du tracé de l'écran qui commence à sa propre
  fenêtre (même règle, autre point de départ).
- **Instants serveur** : le curseur suppose que `received_at` (GPS) et `recorded_at`/`decided_at` (pesées) sont posés
  à l'écriture et validés dans les 17 min ; au-delà, la ligne est signalée en `missing_rows` et un passage avec un
  curseur remis à zéro (curseur effacé par le propriétaire de la base) la rattrape. Aucune commande ne remet le
  curseur à zéro aujourd'hui.
- **Verrou** : clé `hashtextextended` de (société, flux) ; une collision de hachage ne ferait que signaler `LOCKED` à
  tort.
- **Fuseau** : jours de réconciliation en UTC, pas dans le fuseau du site (comme §7).
- `segment_m` est une distance dérivée des positions : classée « localisation » dans le catalogue par prudence.

### 9.7 Décisions du propriétaire et suite proposée

1. Activer ou non un passage planifié (timer, fréquence, boucle sur les sociétés actives) ; sonde de fraîcheur
   (`last_run_finished_at`, `last_run_status`) dans `probe-scheduled-jobs.sh`.
2. Fenêtre de construction de `ix_fgp_received` sur la production (ou index créé à part).
3. Valider ou ajuster les valeurs de travail du §9.3.
4. Premier lecteur : kilométrage par engin et par jour depuis `gps_position_normalized` (somme de `segment_m` des
   points retenus), avec test d'égalité au calcul à la lecture (tranche 5) ; route de lecture avec permission et
   droits par site.
5. Domaine suivant : carburant (sorties et décisions), sur le même modèle que les pesées ; puis missions et rotations
   après ajout d'un instant de modification fiable.

## 10. Data marts industriels, première tranche (P9-07)

### 10.1 Choix des faits

Quatre faits, choisis parce que chacun a **déjà** un calcul de référence dans un module (donc une réconciliation
possible) et qu'ils répondent aux questions d'exploitation les plus fréquentes (accueil, fiabilité, carburant,
dispatch) :

| Fait | Pourquoi | Écarté ou reporté |
|---|---|---|
| Production pesée par site-jour | Seul tonnage **mesuré** (pesées) ; indicateur central des sites ; corrections et approbations tardives à refléter sans recalcul manuel. | Tonnage estimé (capacité nominale) : volontairement absent. GPS : jamais une source de tonnage. |
| Carburant par engin-jour | Premier poste de coût variable ; deux écrans (carburant, coût complet) lisent les mêmes litres. | Valorisation (prix moyen pondéré) : reste dans `costs.service`, méthode d'imputation et non mesure. |
| Maintenance par engin-jour (clôture d'OT) | Main-d'œuvre, pièces et remise en service, base du MTTR et des coûts atelier. | Pneus : coût au km dépendant de toute la vie du pneu, non additif par jour. |
| Disponibilité par engin-jour | Disponibilité technique, immobilisation et pannes, base du MTBF ; jour sans événement nécessaire (un jour sans OT est disponible). | Utilisation et heures moteur : dépendent des relevés d'horamètre de part et d'autre du jour (non additif sans règle d'attribution). |

Non retenus dans cette tranche : **HSE** (incidents et inspections déjà comptés par l'écran HSE ; aucun calcul
d'indicateur à réconcilier, taux de fréquence sans heures travaillées validées) ; **rentabilité par contrat** :
**aucun fait tant que la méthode de répartition des coûts entre contrats n'est pas approuvée** (un engin et ses
coûts servent plusieurs missions et contrats ; `mission.contract_id` existe, mais répartir carburant, atelier et
main-d'œuvre au prorata des tonnes, des heures ou des rotations est une décision de gestion, pas un calcul
technique). Aucune dimension contrat n'est donc créée.

### 10.2 Forme : vues sous la RLS de l'appelant, aucune copie

| Objet | Nature | Grain (clé) | Sources |
|---|---|---|---|
| `mart_dim_site` | vue | `(tenant_id, site_id)` | `site`, `tenant` (fuseau par défaut) |
| `mart_dim_vehicle` | vue | `(tenant_id, vehicle_id)` | `vehicle`, `vehicle_category`, `mart_dim_site` |
| `mart_dim_material` | vue | `(tenant_id, material_id)` | `material` |
| `mart_site_production_day` | vue | `(tenant_id, site_id, day, material_id)` | `rotation`, `mission`, `weighing_ticket`, `weighing_ticket_decision` |
| `mart_vehicle_fuel_day` | vue | `(tenant_id, vehicle_id, site_id, day)` | `fuel_issue`, `fuel_issue_decision` |
| `mart_vehicle_maintenance_day` | vue | `(tenant_id, vehicle_id, day)` | `work_order`, `work_order_labour`, `spare_part_movement` |
| `app.mart_vehicle_availability_day(from, to[, vehicle])` | fonction | `(tenant_id, vehicle_id, day)` | `work_order`, `mart_dim_vehicle` |
| `mart_rotation` (0121, P12-12, §10.9) | vue | `(tenant_id, rotation_id)` : une ligne par rotation terminée | `rotation`, `mission`, `mart_dim_site` |

- **Sécurité** : vues `WITH (security_invoker = true)` : la RLS forcée des tables lues s'applique au rôle qui lit
  la vue, jamais au propriétaire ; filtre explicite `tenant_id = app.current_tenant_id()` en plus, donc **aucune
  ligne sans contexte société** ; `mf_app` en `SELECT` seulement (la vue `mart_dim_material`, seule à table unique
  et donc modifiable par PostgreSQL, refuse l'écriture faute de droit) ; fonction SECURITY INVOKER, 366 jours au
  plus. `tests/test_security_p10a.py` n'admet une vue lisible par `mf_app` que si elle est déclarée **et**
  `security_invoker` ; `scripts/gen_data_catalog.py` refuse une vue non classée ou sans `security_invoker`.
- **Droits par site** : non portés par la base (comme pour les tables). Tout lecteur applicatif doit filtrer
  `site_id` selon le périmètre de l'utilisateur : `app/marts/read.py::read_mart(site_ids=…)` le prévoit.
- **Disponibilité en fonction** : un fait journalier qui doit contenir les jours **sans** événement exige un
  calendrier ; une vue n'a pas de paramètre et ne peut pas borner `generate_series` (un calendrier ouvert produirait
  engins × tous les jours à chaque lecture).
- **Pas de vue matérialisée** : PostgreSQL n'y applique pas la RLS (§5.3), et la mesure (§10.5) ne justifie pas
  de stockage à ce volume. Pas de table d'agrégat non plus : elle sera à construire (tranche 5) seulement quand
  une mesure sur volumes réels dépassera le seuil fixé par le produit.
- **Provenance** : chaque fait porte `rule_version` (`mart-production-1`, `mart-fuel-1`, `mart-maintenance-1`,
  `mart-availability-1`) ; les tables sources sont celles du tableau ; le calcul étant fait à la lecture, il n'y a
  ni retard ni ligne périmée : une pesée corrigée 30 jours plus tard ou une sortie approuvée le lendemain change
  le fait dès la lecture suivante.
- **Jour** : jour **local** du site (`site.timezone`, sinon `tenant.default_timezone`, même règle que
  `organization.contracts.site_timezone`) ; une rotation déchargée à 23 h 30 UTC peut appartenir au lendemain
  local (testé). Réconcilier avec un écran demande donc une période alignée sur les minuits locaux.

### 10.3 Règles de calcul (reprises des modules, pas de seconde définition métier)

| Fait | Règle | Calcul de référence |
|---|---|---|
| Production | Rotations `COMPLETED`, jour local de `unloaded_at`, site **de la mission**. Pesée « vivante » = non annulée (au plus une par rotation). Mesurée si pont-bascule ou saisie dégradée approuvée (`measured_net_kg`, `measured_rotations`) ; sinon en attente (`pending_*`), jamais additionnée au mesuré ; rotations sans pesée : `unweighed_rotations` (ni nulles ni estimées). `cycle_seconds_total` (déchargement − début de chargement) permet la moyenne ; `overload_tickets`. | `dispatch.weighing.indicators` (route `/dispatch-indicators`) et `dispatch.contracts.measured_loads` |
| Carburant | Sorties par jour local de `requested_at`, site de la sortie. `approved_liters` : décision `APPROVED` (l'approbation crée le mouvement `ISSUE` de même volume, daté de la demande) ; `rejected_issues`, `pending_issues` / `pending_liters` (sans décision), `approved_full_tank_issues`. | `fuel.dashboard` (litres distribués, par engin et par site) ; mêmes sorties que `costs.service` |
| Maintenance | OT clôturés hors `REJECTED`/`CANCELLED`, jour local de `closed_at` (fuseau du site **actuel** de l'engin). `corrective_closed`, `corrective_repair_seconds` (clôture − signalement, MTTR = somme / nombre), `labour_minutes` (toute la main-d'œuvre de l'OT), pièces : sorties `ISSUE` liées, `parts_cost_known` (somme des sorties valorisées, NULL si plusieurs devises le même jour ; l'API et la commande rendent aussi NULL si aucune sortie n'est valorisée, P14-04), `parts_currency`, `parts_issues_unvalued`. | `maintenance.reliability` (`closed_corrective`, `mttr_hours`, `labour_hours`, `parts_cost_known`, `parts_cost_complete`) |
| Disponibilité | Pour chaque engin et chaque jour local de la période : `service_seconds` = jour ∩ [mise en service, réforme] ∩ [.., maintenant[ ; `downtime_seconds` = union des intervalles [signalement si OT bloquant, sinon début d'intervention ; clôture ou maintenant[ (multirange PostgreSQL, sans double compte) découpée sur la durée de service du jour ; `failures` = OT correctifs signalés dans le jour. Disponibilité = (Σ service − Σ immobilisation) / Σ service. | `maintenance.reliability` (`service_hours`, `downtime_hours`, `availability_percent`, `failures`) |

Différences connues avec les écrans, voulues ou documentées :

- La fiabilité **omet** un engin réformé sans OT et, pour un OT hors des dates de service, compte toute la période
  (`service_dates_conflict`) ; le fait garde la règle simple (service selon les dates, immobilisation découpée
  sur le service) : ces cas restent à lire dans l'écran.
- Le coût complet date la main-d'œuvre au **jour de saisie** et les pièces au jour de sortie ; le fait maintenance
  suit la fiabilité (OT clôturé). Les deux sommes diffèrent sur une période qui coupe un OT : c'est la différence
  déjà documentée entre écrans (INDICATORS.md, « Différences voulues »).
- Les missions terminées (événement `COMPLETED`, autre date) ne sont pas dans le fait production.
- Les cycles trop courts (`rotation_min_cycle`, réglage applicatif) ne sont pas comptés par la vue.

### 10.4 Réconciliation (tests exécutés localement)

`backend/tests/test_data_marts.py` (8 tests, exécutés localement : 8 réussis) :

| Test | Égalité vérifiée sur jeu fictif |
|---|---|
| Production | Par (site, matière) : rotations, tonnage et rotations mesurés, en attente, surcharges, temps de cycle moyen = `/dispatch-indicators` ; tonnage mesuré = `measured_loads`. Jeu : pesée corrigée (l'original annulé ne compte pas), saisie dégradée en attente puis approuvée (32 t → 66 t), rotation jamais pesée. |
| Jour local | Site à UTC+14 : la rotation déchargée à 23 h 30 UTC tombe le lendemain local. |
| Carburant | Litres approuvés = litres distribués du tableau de bord carburant, par engin et par site (110 L) ; rejet et attente comptés à part. |
| Disponibilité et maintenance | Pour chaque engin (fuseau UTC+1, cinq jours locaux, période de la fiabilité alignée sur les minuits locaux) : durée de service, immobilisation, disponibilité, pannes, correctifs clôturés, MTTR, main-d'œuvre, coût pièces connu (200 GNF) et complétude = `/maintenance/reliability`. Jeu : OT chevauchants (20 h comptées une fois), OT bloquant et non bloquant, OT signalé avant la mise en service (découpé à 13 h, service 72 h), OT hors période, engin sans OT. |
| Sécurité | Vues ordinaires `security_invoker`, `mf_app` en lecture seule, rien pour `PUBLIC`, fonction non SECURITY DEFINER ; aucune ligne sans contexte ; écriture refusée ; période > 366 jours refusée ; dans chaque test de réconciliation, une seconde société avec ses propres données : **aucune ligne d'une autre société** dans aucune vue ni dans la fonction, dans les deux sens. |
| CLI | `minefleet mart-read` : codes 0 et 2, filtre par site, quatre faits lisibles. |
| Migration | Aller-retour `0116` ↔ `0115`. |

Exécutés aussi localement : `tests/test_data_catalog.py` (dont la détection d'une vue non classée ou sans
`security_invoker`), `tests/test_architecture.py`, les deux tests de catalogue RLS de `tests/test_security_p10a.py`,
`tests/test_migration_rls_dml.py`, l'aller-retour de migration de `tests/test_ingestion_normalization.py`.

### 10.5 Mesures

Jeu **fictif** inséré directement dans la base jetable locale (une société, un site, 50 engins, 365 jours :
146 000 rotations, 127 750 pesées, 18 250 sorties de carburant, 2 000 OT clôturés), lu sous `mf_app` avec le
contexte de la société, sur le VPS de développement partagé (autres charges présentes, mémoire libre ≈ 1 Go). Trois
exécutions par cas, valeurs extrêmes données ; **ne vaut pas performance de production** (NON VÉRIFIÉ sur volumes
réels).

| Lecture | Lignes rendues | Durée (3 exécutions) |
|---|---|---|
| Production, 30 jours | 30 | 261 à 301 ms |
| Production, 365 jours | 366 | 667 à 738 ms |
| Carburant, 90 jours | 4 500 | 55 à 59 ms |
| Maintenance, 90 jours | 500 | 18 à 26 ms |
| Disponibilité, 90 jours | 4 590 | 62 à 75 ms |
| Disponibilité, 366 jours | 18 666 | 296 à 364 ms |

Constat : le filtre de jour d'une vue n'est pas poussé vers les index (le jour dépend du fuseau de chaque site) ;
la production lit toutes les rotations terminées de la société à chaque lecture, d'où 30 jours presque aussi
coûteux que 365. À ce volume, aucune matérialisation n'est justifiée ; au-delà, la tranche 5 (table d'agrégat
rafraîchie par commande, test d'égalité avec ces vues) reste la voie prévue.

### 10.6 Limites

- Calcul à la lecture : le coût croît avec l'historique de la société (production surtout) ; NON MESURÉ sur
  volumes réels.
- Site **actuel** de l'engin pour la maintenance et la disponibilité (tranche 7 : historique du site, décision
  requise).
- Une migration future qui change le type ou supprime une colonne lue par une vue devra supprimer puis recréer la
  vue (PostgreSQL le refuse sinon).
- Lecture par `minefleet mart-read` (opérateur, toute la société), par l'API analytique (§10.8, P11-11) et par
  les tests ; aucun écran.
- Aucune donnée personnelle : identifiants d'engins, de sites et de matières seulement ; ni conducteur, ni
  mécanicien, ni position.

### 10.7 Décisions du propriétaire et suite proposée

1. **Rentabilité par contrat** : approuver une méthode de répartition des coûts (tonnes, heures, rotations ou
   imputation directe) avant tout fait ; ensuite seulement, dimension contrat et fait contrat-jour.
2. **Route de lecture** (créée par P11-11, §10.8 ; une route par fait) — proposition d'origine : `GET /api/v1/marts/{fait}?from=&to=&site_id=` ; permission par
   fait reprise des écrans sources (`dispatch.indicators.read` pour la production, `fuel.stock.read`
   (tableau de bord carburant), `maintenance.reliability.read` pour maintenance et disponibilité), filtre `site_id` par
   `auth.scope`, 366 jours au plus, export CSV ; tests IDOR et inter-sociétés comme ceux-ci. Demande les fichiers
   réservés (routeur principal, matrice d'autorisation, OpenAPI).
3. Seuil de temps de réponse au-delà duquel matérialiser (tranche 5), à mesurer sur une copie de volumes réels.
4. Faits suivants possibles : heures moteur et utilisation (règle d'attribution d'un segment d'horamètre à cheval
   sur deux jours), kilométrage depuis `gps_position_normalized` (§9.7, point 4), HSE si un taux validé est défini.

### 10.8 API analytique en lecture seule (P11-11)

Lecture contrôlée des quatre faits de `0116`, **sans migration ni recalcul** : `app/marts/read.py::read_mart_page`
lit la vue (ou la fonction) telle quelle, ajoute les seuls libellés des dimensions (`mart_dim_site.code`,
`mart_dim_vehicle.fleet_number`, `mart_dim_material.code`) et filtre dans la requête (sites, engin ou matière,
`LIMIT/OFFSET`). Code : `app/marts/router.py`, `service.py`, `schemas.py`. Aucun écran dans ce lot.

| Route (`/api/v1`) | Permission | Filtres | Réconciliée avec |
|---|---|---|---|
| `GET /analytics/production` | `dispatch.indicators.read` (écran source) | `from`, `to`, `site_id`, `material_id`, `page`, `page_size` | `GET /dispatch-indicators` |
| `GET /analytics/fuel` | `fuel.stock.read` (écran source) | `from`, `to`, `site_id`, `vehicle_id`, pagination | `GET /fuel/dashboard` |
| `GET /analytics/maintenance` | `maintenance.reliability.read` (écran source) | idem | `GET /maintenance/reliability` |
| `GET /analytics/availability` | `maintenance.reliability.read` (écran source) | idem | `GET /maintenance/reliability` |
| `GET /analytics/rotations` (P12-12, §10.9) | `dispatch.indicators.read` (écran source) | `from`, `to`, `site_id`, `vehicle_id`, `material_id`, pagination | `GET /dispatch-indicators/cycles` |
| `GET /analytics/{fait}/export` | `analytics.production.export`, `analytics.fuel.export`, `analytics.maintenance.export` (maintenance et disponibilité), `analytics.rotations.export` | mêmes filtres, sans pagination | — |

- **Permissions** : la lecture reprend la permission de l'écran source (mêmes données agrégées, donc aucun rôle
  nouveau). L'export, action distincte et journalisée, a une permission par domaine dont les rôles et portées sont
  **identiques** à ceux de l'écran source (ancres YAML de `authz_matrix.yaml` ; égalité vérifiée par
  `test_permissions_are_those_of_the_source_screens`). Une route par fait, parce qu'une route porte une seule
  permission (`SecuredRoute`) : la forme `/marts/{fait}` proposée en §10.7 ne le permettait pas.
- **Société** : RLS de l'appelant (vues `security_invoker`). **Sites** (non portés par la base) : appliqués par
  l'application. `site_id` hors périmètre, d'une autre société ou inexistant → 404 identique ; `vehicle_id` d'un
  engin dont le site actuel n'est pas couvert, ou d'une autre société → 404 ; `material_id` d'une autre société
  → 404 ; sans filtre, seules les lignes des sites couverts par la permission sont lues.
- **Bornes** : `from` et `to` obligatoires (jours locaux, bornes incluses), `to < from` ou plus de 366 jours → 422
  `VALIDATION_ERROR` ; paramètre inconnu (dont `tenant_id`) → 422 ; `page_size` ≤ 200 (réglage commun). La
  production admet 366 jours alors que l'écran dispatch est limité à 92 jours (`indicators_max_period`) : même
  borne que la commande `mart-read` et la fonction de disponibilité.
- **Réponse** : `items` (lignes de la vue, champ pour champ, sans `tenant_id`, avec `rule_version`), `page`,
  `page_size`, `total` ; `freshness` = `computed_at` (instant du calcul : vues recalculées à chaque lecture),
  `last_source_at` (dernier enregistrement source du fait sur le périmètre de sites lu, toutes dates : rotation
  déchargée, pesée ou décision ; sortie ou décision carburant ; clôture d'OT, main-d'œuvre ou sortie de pièces ;
  signalement, début ou clôture d'OT pour la disponibilité), `materialized: false` ; `provenance` = vue ou
  fonction, migration `0116`, `rule_version`, tables sources, écran de réconciliation, grain, règle du jour ;
  `limits` (différences connues de §10.3).
- **Export CSV** : séparateur « ; », BOM UTF-8, formules neutralisées (`data_quality.export.to_csv`) ; colonnes
  `day`, `site_code`, `fleet_number` ou `material_code`, mesures, `rule_version` : **aucun identifiant technique,
  aucune personne** (ni nom, ni e-mail, ni UUID de compte). Borné à 50 000 lignes (`X-Export-Truncated`), en-têtes
  `X-Computed-At`, `X-Last-Source-At`, `X-Rule-Version`, `X-Source`, `X-Export-Rows`. Journal d'audit
  `analytics.mart.export` (fait, période, filtres, lignes, total, troncature).

**Faits non ajoutés** (règle : un fait seulement s'il existe une source de référence pour le réconcilier) :

- Rotations et performance opérationnelle : déjà couvertes par `mart_site_production_day` (`rotations_completed`,
  `cycle_seconds_total` → temps de cycle moyen, réconcilié avec `/dispatch-indicators`). Ce que l'écran calcule en
  plus — missions terminées (date d'événement `COMPLETED`), cycles trop courts (`rotation_min_cycle`, réglage
  applicatif), rotations par engin — exigeait une **nouvelle vue, donc une migration** : faite depuis par P12-12
  (`mart_rotation`, migration 0121, §10.9), au grain de la rotation parce que les statistiques de
  `/dispatch-indicators/cycles` (dispersion, rotations inhabituelles) ne sont pas additives par jour. Les missions
  terminées restent hors fait.
- Coûts, contrats, rentabilité : **aucun fait** tant que la méthode de répartition n'est pas approuvée (§10.1,
  §10.7 point 1).
- HSE et qualité : aucun indicateur validé à réconcilier (pas de taux de fréquence sans heures travaillées
  validées) ; rien d'ajouté.

**Mesure** (jeu de test local, base jetable sur le VPS de développement partagé, client de test en processus,
5 lectures par cas ; NON VÉRIFIÉ sur volumes réels) : 11 engins, 5 OT clôturés, 3 rotations. Production, carburant,
maintenance sur 31 ou 366 jours : 24 à 48 ms (une première lecture à froid à 489 ms) ; disponibilité 31 jours
(341 lignes) : 36 à 61 ms ; 366 jours (4 026 lignes, page de 200) : 99 à 131 ms ; export disponibilité 366 jours
(4 026 lignes) : 199 ms. Les mesures de §10.5 (50 engins, 365 jours : production 365 jours 667 à 738 ms)
restent la référence de volume.

**Pas de matérialisation.** Seuil proposé qui la justifierait (à valider par le produit, valeur de travail) :
p95 d'une lecture de l'API au-delà de **2 s** sur une copie de volumes réels pour une période de 366 jours, ou
production 30 jours au-delà de **1 s** (la vue lit toutes les rotations terminées de la société). La voie reste
celle de §10.2 : table d'agrégat rafraîchie par commande, avec test d'égalité avec les vues, jamais une vue
matérialisée (pas de RLS).

**Tests** (`backend/tests/test_analytics_api.py`, exécutés localement : 5 réussis) : permissions (lecture =
écran source, export = mêmes rôles) ; réconciliation API = vue = écran pour la production, le carburant, la
maintenance et la disponibilité ; IDOR (site, engin, matière hors périmètre ou d'une autre société → 404 ;
rôle limité à un site : aucune ligne d'un autre site) ; autre société : aucune ligne ; rôle sans permission →
403 ; bornes (dates inversées, 367 jours, paramètre inconnu, `page_size` 201 → 422 ; 366 jours admis) ;
pagination (pages successives = lecture complète, page au-delà : vide et total exact) ; CSV (en-tête, codes, aucun
UUID, somme des litres, journal d'audit) ; troncature de l'export. Les tests générés de `tests/test_authz_matrix.py`
couvrent aussi les huit routes (refus par rôle, lecture autorisée par rôle et portée, absence de fuite entre
sociétés et entre sites).

### 10.9 Fait des rotations (P12-12, migration 0121)

**Objet** : vue `mart_rotation`, `security_invoker`, filtre `tenant_id = app.current_tenant_id()`, `mf_app` en
lecture seule, rien pour `PUBLIC`, **aucune matérialisation** (aucune mesure ne la justifie, §10.5 et §10.8).
`rule_version = mart-rotation-1`.

**Grain : la rotation terminée** (clé `(tenant_id, rotation_id)`), et non jour × site × trajet × engin. La
référence, `dispatch.cycle_statistics` (`GET /dispatch-indicators/cycles`), calcule par trajet et sur une
période la médiane, les quartiles et les rotations inhabituelles : statistiques **non additives** (la médiane de
deux jours n'est pas la moyenne des médianes journalières). Seul le grain de la rotation les retrouve exactement ;
tout agrégat (jour, trajet, engin, matière) s'en déduit par simple somme, sans double compte possible (une ligne
= une rotation ; la vue ne joint pas les pesées, qui peuvent être plusieurs par rotation : original annulé et
correctif). Volume : une ligne par rotation ; l'export reste borné à 50 000 lignes (`X-Export-Truncated`).

**Règles** (reprises de `cycle_statistics` et `weighing.indicators`, aucune seconde définition) :

| Colonne | Règle |
|---|---|
| périmètre | rotations `status = 'COMPLETED'` ; rotations ouvertes ou abandonnées absentes, comme dans les écrans |
| `site_id`, `origin_location_id`, `destination_location_id`, `material_id` | ceux **de la mission** (trajet = origine, destination) |
| `vehicle_id` | engin de la rotation ; **aucune personne** (ni conducteur ni répartiteur) |
| `day` | jour **local** de `unloaded_at`, fuseau du site sinon de la société (`mart_dim_site`) |
| `unloaded_at` | instant UTC du déchargement (pour réaligner une fenêtre d'écran) |
| `cycle_seconds` | `unloaded_at − loading_started_at`, secondes **exactes** (`numeric`, sans arrondi ; l'écran arrondit à l'affichage) |
| `loading_seconds`, `haul_seconds`, `unloading_seconds` | étapes de `cycle_statistics` (chargement, trajet en charge, vidage) ; bornes garanties non nulles pour une rotation terminée par `ck_rotation_order` et `ck_rotation_completed`, donc jamais absentes ni remplacées par zéro |

**Cycles trop courts** : le seuil (`rotation_min_cycle`, 5 min par défaut, plancher 1 s dans
`cycle_statistics`) est un **réglage applicatif** que la base ne connaît pas : la vue n'écarte rien, et la
réponse de l'API porte `short_cycle_threshold_seconds` (même expression que l'écran des cycles). L'écran
dispatch (`short_cycles`) compare au réglage sans plancher : identique tant que le réglage est ≥ 1 s.

**API** : `GET /api/v1/analytics/rotations` (permission de l'écran source `dispatch.indicators.read`) et
`GET /api/v1/analytics/rotations/export` (nouvelle permission `analytics.rotations.export`, rôles et portées
**identiques**, ancre `*weighing_readers`, journal `analytics.mart.export`). Filtres `from`, `to` (jours locaux,
366 jours au plus), `site_id`, `vehicle_id`, `material_id`, pagination ; mêmes garde-fous que les quatre autres
faits (§10.8) : hors périmètre ou autre société → 404, permission absente → 403, bornes → 422. Lignes de la vue
plus les codes de site, de lieux (`origin_code`, `destination_code`), de matière et le numéro de parc. Export CSV
(« ; », BOM, formules neutralisées) : `day`, `site_code`, `unloaded_at` (UTC, `Z`), `sequence`, codes de lieux,
`fleet_number`, `material_code`, durées, `rule_version` ; **sans identifiant technique** (ni rotation, ni
mission, ni engin, ni site en UUID) ni personne. `freshness.last_source_at` = dernier déchargement terminé du
périmètre.

**Réconciliation** (`backend/tests/test_mart_rotation.py`, exécutés localement : 5 réussis) :

| Test | Égalité vérifiée sur jeu fictif |
|---|---|
| Écran des cycles | Par trajet : nombre de rotations retenues, médiane, quartiles, rotations inhabituelles (recalculés depuis les lignes avec `percentile_cont`, `IQR_FACTOR`, `MEDIAN_FACTOR`, `MINIMUM_ROTATIONS` du module) = `/dispatch-indicators/cycles` ; cycles écartés (2) = `excluded_short` ; la rotation inhabituelle de l'écran = la ligne du fait, étapes comprises. Jeu : 13 rotations dont 2 trop courtes et une à 240 min, 12 rotations sur un autre site, une autre société. |
| Écran dispatch | Par (site, matière) : rotations, temps de cycle moyen, cycles courts = `/dispatch-indicators`. |
| Fait production | Par (site, jour, matière) : nombre de rotations et somme exacte des cycles = `mart_site_production_day` ; une rotation avec deux pesées (original annulé et correctif) compte une fois. |
| Minuit | Site à UTC+1 : déchargement à 23:59:59 local → jour J, à 00:00:00 local (encore J en UTC) → J+1 ; J et J+1 lus ensemble = union sans trou ni doublon ; écran des cycles sur les minuits **locaux** = fait (2, puis 3) ; sur les minuits UTC, la rotation de 00:00 locale change de jour (1 : écart attendu, à ne pas « corriger »). |
| Sécurité et API | Vue ordinaire `security_invoker`, lecture seule, rien sans contexte ; autre société : aucune ligne, et site, engin, matière de A → 404 en lecture et en export ; rôle limité à S2 : aucune ligne, S1 ou l'engin → 404 ; RH et administrateur société → 403 ; bornes → 422 ; pagination ; CSV (en-tête, aucun UUID ni compte, instants en `Z`, somme des cycles) ; journal d'audit. |
| Migration | Aller-retour `0121` ↔ `0120` (révision précédente lue dans le script) ; les vues de 0116 restent en place. |

**Limites** : comme la production, le filtre de jour n'est pas poussé vers les index (le jour dépend du fuseau
de chaque site) : chaque lecture parcourt toutes les rotations terminées de la société ; **NON MESURÉ** sur ce
fait (seule la mesure de §10.5 sur la production, même parcours, sert de repère : 365 jours de 146 000 rotations
lus en 667 à 738 ms). Site et trajet sont ceux de la mission (pas d'historique de lieu). Aucun écran.

**Alembic** : `0121` révise `0120` (P12-11) ; une seule tête.

**0122 (P14-04, 30-12-2026)** : `mart_vehicle_maintenance_day` réécrite en une passe, mêmes lignes et même
règle `mart-maintenance-1`. La définition de 0116 joignait son CTE à son propre agrégat par devise : le CTE
était matérialisé sur tout l'historique et relu par ligne (coût quadratique en OT clôturés ; 106 ms filtré sur
un site contre 11 ms pour la société sur le jeu `bench-marts`). Équivalence testée contre le texte de 0116
(`test_maintenance_single_pass_returns_the_rows_of_the_0116_definition`). `0122` révise `0121` ; une seule tête.

**0123 (P14-04, 31-12-2026)** : `app.mart_vehicle_availability_day(from, to, vehicle)` filtre l'engin DANS la
fonction (101 ms au p95 pour un engin sur 366 jours, presque le coût de la flotte, faute de filtre visible du
planificateur). Même corps et même règle `mart-availability-1` ; la forme `(from, to)` reste et délègue avec
`NULL`. L'API paginée passe l'engin demandé. `0123` révise `0122` ; une seule tête.

## 11. Saisies terrain rejouées dans le journal d'ingestion (P11-09)

### 11.0 Choix du flux

Restes notés après P9-05/P9-06 : GPS téléphone, saisies terrain, conservation. Une seule famille est traitée ici :
les **saisies terrain rejouées** depuis la file hors ligne du navigateur. Raisons, établies en lisant le code :

| Critère | GPS téléphone direct | Saisies terrain sous `Idempotency-Key` |
|---|---|---|
| Clé de déduplication | aucune (refus 409 si `recorded_at` ≤ dernier point) | `Idempotency-Key`, liée à la société et au compte (`idempotency_record`) |
| Événements tardifs | aucun : fenêtre de 2 min, sinon refus ; le canal différé (12 h) est **coupé** | réels : incident HSE au passé non borné, relevés et pannes 7 jours, carburant 24 h |
| Point d'accroche commun | `phone_point` seulement | `idempotency.claim` / `complete`, déjà dans la transaction métier de six créations |
| Réconciliation avec la table métier | partielle (positions `PHONE`) | exacte : une clé finalisée en 201 = une ligne métier |
| Donnée personnelle | position d'un travailleur, rattachée à son partage | aucune en clair (clé pseudonyme, pas de corps) |

Le GPS téléphone reste à faire (§11.6) ; le journaliser sans clé ni tardifs n'apporterait que des comptes de refus.

### 11.1 État par flux (fait / restant)

| Flux | Journal | Tardifs | Quarantaine | Réconciliation | Rattrapage |
|---|---|---|---|---|---|
| GPS traceur | FAIT (P9-05) | drapeau `late` sur la position (900 s) | futur seulement | FAIT | ABSENT (pas de message brut) |
| TPMS (coupé par défaut) | FAIT (P9-05) | fenêtre réglable | ABSENT | FAIT | ABSENT |
| Pesée sous `Idempotency-Key` | **FAIT (P11-09)** | **FAIT** (repère) | **FAIT** (refus sur `weighed_at` futur) — NON TESTÉ par l'API | **FAIT** | **FAIT** (journal seulement) |
| Incident HSE sous clé | **FAIT** (testé) | **FAIT** (testé) | **FAIT** (refus sur `occurred_at` futur, testé) | **FAIT** | **FAIT** |
| Inspection HSE sous clé | **FAIT** (testé) | **FAIT** | **FAIT** (refus sur `performed_at` futur) — quarantaine NON TESTÉE par l'API | **FAIT** | **FAIT** |
| Signalement de panne sous clé | **FAIT** | **FAIT** | **FAIT** (refus sur `reported_at` futur) — NON TESTÉ par l'API | **FAIT** | **FAIT** |
| Sortie de carburant sous clé | **FAIT** | **FAIT** | ABSENT (refus sans détail) | **FAIT** | **FAIT** |
| Relevé de compteur sous clé | **FAIT** | **FAIT** (testé) | **FAIT** (refus sur `read_at` futur, testé) | **FAIT** | **FAIT** |
| Événements et étapes de mission sous `client_event_id` | **FAIT (P12-11, 0120)**, testé | **FAIT** (repère par site, testé) | **FAIT** (refus sur `occurred_at` futur, testé) | **FAIT** (ligne à ligne, testé) | **FAIT** (depuis `mission_event`, testé) |
| Note d'avancement d'atelier sous clé | **FAIT (P12-11, 0120)**, testé ; cible = événement `NOTED` | heure serveur (jamais tardif en pratique) | sans objet : aucun horodatage dans le corps | **FAIT** (par ligne ou par clé) | **FAIT** si l'événement est désigné sans ambiguïté, sinon compté et laissé |
| Mêmes saisies **sans** clé (saisie en ligne, étape sans `client_event_id`) | RESTANT | — | — | — | — |
| Création de mission (`client_request_id`, répartiteur en ligne) | RESTANT (pas une saisie de la file terrain) | | | | |
| Carburant : index de pompe, réceptions, inventaires (aucune clé) | RESTANT | | | | |
| GPS téléphone direct et différé | RESTANT | | | | |
| Conservation et purge du journal | RESTANT : aucune purge, durées non approuvées (0117) | | | | |

### 11.2 Ce qui est fait

| Élément | Détail |
|---|---|
| Migration | `0119` (`down_revision = "0118"`, après la migration de supervision de P11-23). Aucune table nouvelle, aucune colonne de texte nouvelle. `ingestion_journal` reçoit `watermark_at` et `late` ; contraintes étendues (flux `FIELD_REPLAY`, canal `BACKFILL`, motifs, tables cibles) ; index unique partiel « une acceptation par ligne métier » ; index du repère ; index `idempotency_record (tenant_id, created_at) WHERE state = 'COMPLETED'`. |
| Provenance | `flow = 'FIELD_REPLAY'`, `channel = 'HTTP'` (ou `BACKFILL`), `contract_id = 'field-<saisie>'`, `contract_version = 1`, `source_recorded_at` = horodatage métier **stocké** (relu dans la ligne créée, donc après l'éventuel ramenage à l'heure serveur), `received_at` = instant de réservation de la clé (égal à `idempotency_record.created_at`). Pas d'appareil : le navigateur n'en transmet aucun (`device_ref`, `source_ref` NULL, imposé par contrainte). |
| Déduplication | `dedup_key = 'k:' + SHA-256("<compte>:<clé>")` (pseudonyme, ni compte ni clé en clair, vérifié par test) ; `payload_digest` = `idempotency_record.request_hash` (méthode + chemin + corps ; corps jamais conservé). |
| Issues | `ACCEPTED` écrite par `idempotency.complete` via un crochet (`IdempotencyClaim.on_complete`), **dans la transaction de la ligne métier** : l'une ne va pas sans l'autre. `DUPLICATE`/`DUPLICATE_KEY` : rejeu reconnu ; `DUPLICATE`/`DUPLICATE_CONTENT` : pesée identique déjà enregistrée sous une autre clé (RM-074). `REJECTED` : `IDEMPOTENCY_KEY_REUSED`, `IDEMPOTENCY_IN_PROGRESS`, `VALIDATION_FAILED`, `REFERENCE_NOT_FOUND`, `ACCESS_DENIED`, `BUSINESS_CONFLICT`, `BUSINESS_RULE`. `QUARANTINED`/`EVENT_TIME_FUTURE` : refus qui désigne l'horodatage métier **et** horodatage postérieur à la réception (horloge du terminal suspecte). Refus et rejeux : session détachée (comme P9-05) ; une panne de cette écriture ne change pas la réponse (testé). |
| Site d'un refus | Repris du corps seulement s'il appartient à la société (lecture sous RLS) ; sinon NULL (testé avec le site d'une autre société). Saisies sans `site_id` dans le corps (pesée, panne, carburant, compteur) : NULL pour un refus. |
| Tardifs | `watermark_at` = plus grand `source_recorded_at` déjà accepté pour (société, saisie, site), lu dans le journal à l'acceptation ; `late = source_recorded_at < watermark_at` (contrainte). **Aucun seuil** : un tardif reste accepté, les fenêtres métier existantes décident seules du refus. Sous concurrence, deux acceptations simultanées peuvent ne pas se voir : un tardif peut être manqué, jamais inventé. |
| Réconciliation | `app.ingestion_reconciliation` (0113) remplacée : flux machine **identiques**, plus `FIELD_REPLAY` par jour UTC de réception et site : `target_rows` = lignes métier créées sous une clé finalisée en 201 (chemins et types de ressource fixés), `accepted_missing_in_target`, `target_rows_without_journal`. `app.field_replay_gaps(from, to)` liste chaque écart (`ACCEPTED_MISSING_IN_TARGET`, `TARGET_WITHOUT_JOURNAL`). SECURITY INVOKER, RLS de l'appelant, 31 jours au plus. |
| Commandes | `minefleet ingestion-reconcile` (inchangée, montre aussi le nouveau flux) ; `minefleet ingestion-field-gaps` (écarts, puis acceptés/tardifs/repère courant par jour, saisie, site ; lecture seule) ; `minefleet ingestion-field-backfill [--apply]` (§11.3). |
| Sécurité | RLS forcée et `mf_app` en `SELECT, INSERT` seulement (inchangés), trigger d'ajout seul. Tests : écriture pour une autre société refusée, `UPDATE`/`DELETE` refusés, fonction de site aveugle à une autre société, même clé dans deux sociétés = deux lignes distinctes. |

### 11.3 Rejeu contrôlé

Le serveur ne garde aucun corps : il ne peut **pas** recréer une saisie perdue. Deux rejeux existent :

1. **Par l'émetteur** (inchangé) : la file du terminal renvoie l'élément avec la **même** clé. Résultat journalisé :
   `DUPLICATE_KEY` si la saisie existe, `ACCEPTED` si l'envoi précédent avait été refusé (une saisie en
   `EVENT_TIME_FUTURE` est acceptée quand l'horloge est revenue dans la fenêtre, testé).
2. **Rattrapage du journal** (`minefleet ingestion-field-backfill --tenant-id … --from … --to … [--apply]`) : pour les
   lignes métier créées sous une clé et sans acceptation journalisée (`TARGET_WITHOUT_JOURNAL` : données antérieures
   à `0119`, panne), insère l'acceptation en canal `BACKFILL` depuis `idempotency_record`. Sans `--apply` : comptes
   seulement, transaction annulée. Avec `--apply` : idempotent (index unique, relancé : 0 insertion, testé). Aucune
   donnée métier n'est écrite ; `source_recorded_at`, `late` et `watermark_at` restent NULL (rien n'est inventé).
   Procédure : constater (`ingestion-field-gaps`), lancer à blanc, faire valider par l'exploitant, `--apply`, relancer
   la réconciliation.

`ACCEPTED_MISSING_IN_TARGET` n'a pas de rattrapage : aucune suppression applicative de ces six tables n'existe ; un tel
écart est une anomalie à examiner (écriture directe en base, restauration partielle).

### 11.4 Données personnelles et conservation

Aucune donnée personnelle **en clair** n'est ajoutée : ni compte, ni clé, ni texte saisi (vérifié par test sur
`to_jsonb` des lignes). `dedup_key` est **pseudonyme** : quiconque lit `idempotency_record` (qui contient déjà compte
et clé en clair) peut relier une ligne du journal à un compte. Le journal suit donc les règles de 0117 : **aucune purge
active**, durée non approuvée. `docs/data_catalog.yaml` / `DATA_CATALOG.md` (fichiers réservés, non modifiés ici)
classent `dedup_key` en donnée de gestion et décrivent le journal comme « machine » : mise à jour à décider par le
propriétaire du catalogue (aucun test ne l'exige, aucune colonne de texte n'a été ajoutée).

### 11.5 Limites

- Refus **avant** le routeur : corps JSON invalide (422 de FastAPI), clé mal formée, permission absente (403 de
  `Require`), débit : non journalisés (comme P9-05 avant authentification).
- Erreurs autres qu'`AppError` (base indisponible, violation de contrainte traduite par le gestionnaire global) : non
  journalisées ; la saisie n'est pas créée.
- Quarantaine : quand le refus désigne le champ d'horodatage métier (`details[].field`) et que cet horodatage est
  postérieur à la réception. La sortie de carburant refuse sans détail : toujours `VALIDATION_FAILED`. Testé par
  l'API pour l'incident HSE et le relevé de compteur ; la règle est testée unitairement (`test_classement_des_refus`).
- Tests par l'API : incidents et inspections HSE, relevés de compteur. Pesée, panne et carburant passent par le même
  code (`FieldReplay` dans leur route) et leurs suites hors ligne existantes ont été rejouées sans changement, mais
  leur trace dans le journal n'a pas de test dédié (dont `DUPLICATE_CONTENT` de la pesée).
- Les saisies **sans** clé (formulaire en ligne) ne sont pas journalisées : le flux est celui de la file terrain.
- Réconciliation : appel d'une fonction par ligne (`app.field_replay_target_site`) ; volumes de saisie faibles,
  performance **NON MESURÉE** sur des volumes réels. Jour en UTC, non dans le fuseau du site.
- La dernière entrée du journal vue par `infra/deploy/observability_sql.py` et par `monitor.snapshot()` (0118)
  inclut désormais ce flux ; `monitor.snapshot()` n'est pas modifiée par ce lot (pas de compte par flux).
- Ni écran ni route API (fichiers réservés : routeur principal, matrice d'autorisation, OpenAPI).

### 11.6 Suite proposée

1. GPS téléphone : journal du canal différé quand il sera activé (clé `client_point_id`, statut par point existant).
2. ~~Événements de mission (`client_event_id`)~~ : fait par P12-11 (§11.7).
3. Décision de conservation du journal (tous flux), puis purge par lots tracée sur le modèle de 0117.
4. Mise à jour du catalogue des données (classement de `dedup_key`, libellé du journal).

### 11.7 Événements de mission et notes d'atelier (P12-11, migration 0120)

Code relu avant le choix : `app/dispatch/service.py` (`record_event`, contrainte `uq_me_client_event`),
`frontend/src/lib/offlineMissionEvents.ts` (l'identifiant d'opération de la file sert de `client_event_id`, étapes
d'avancement seulement), `app/maintenance/router.py` et `frontend/src/lib/offlineDrafts.ts` (note `NOTE` rejouée avec
`Idempotency-Key`).

| Élément | Événement ou étape de mission | Note d'avancement d'atelier |
|---|---|---|
| Déclencheur | `POST /missions/{id}/events` avec `client_event_id` (saisie différée ou en ligne) | `POST /work-orders/{id}/progress` avec `Idempotency-Key` |
| Contrat | `field-mission-event`, version 1 | `field-work-order-note`, version 1 |
| Ligne cible | `mission_event` (événement créé) | `work_order_event` : événement `NOTED` inséré **par la transaction** (repéré par `xmin`, sans heuristique) |
| Clé de déduplication | `e:` + SHA-256 de l'identifiant client (unique par société) | `k:` + SHA-256 de « compte:clé » (comme 0119) |
| Empreinte | SHA-256 de « mission:type:identifiant » : ce que le service compare pour reconnaître un renvoi (l'heure déclarée d'un renvoi est ignorée) ; recalculable en base, donc identique au rattrapage | `idempotency_record.request_hash` (version `If-Match` et corps) |
| `ACCEPTED` | écrite par le service dans la transaction de l'événement ; `received_at` = `mission_event.recorded_at`, `source_recorded_at` = `occurred_at` stocké | écrite par `idempotency.complete` (crochet 0119) ; `received_at` = réservation de la clé ; `source_recorded_at` = heure serveur de l'événement |
| `DUPLICATE` | renvoi reconnu (même mission, même type) ; même transaction ; désigne l'événement existant | rejeu reconnu ; l'événement est relu dans l'acceptation journalisée sous la même clé |
| `REJECTED` | motifs de 0119 ; identifiant déjà utilisé pour un autre type ou sur une autre mission (violation de `uq_me_client_event`) : `IDEMPOTENCY_KEY_REUSED` | motifs de 0119 ; action autre que `NOTE` avec clé : `VALIDATION_FAILED` |
| `QUARANTINED` | `EVENT_TIME_FUTURE` : refus sur `occurred_at` postérieur à la réception | jamais : le corps ne porte aucun horodatage métier |
| Tardifs | repère par (société, `mission_event`, site), sans seuil ; les fenêtres de `record_event` décident seules du refus | même calcul, sur l'heure serveur : tardif seulement si l'horloge serveur recule |
| Site d'un refus | site de la mission si elle est visible sous RLS ; mission d'une autre société : NULL (testé) | site de l'ordre de travail visible sous RLS, sinon NULL |
| Rattrapage | depuis `mission_event` (identifiant client non NULL), canal `BACKFILL`, idempotent (testé) | depuis `idempotency_record` : événement `NOTED` du même compte sur le même ordre entre réservation et finalisation de la clé ; **un seul** candidat exigé, sinon `target_id` NULL, compté dans `keyed_rows_without_target` et non inséré (rien n'est deviné) |

Migration `0120` (`down_revision = "0119"`) : aucune table, aucune colonne ; contraintes `ck_ingestion_journal_target`
et `ck_ingestion_journal_field` étendues (deux tables cibles, préfixe `e:` réservé au contrat mission), nouvelle
contrainte `ck_ingestion_journal_field_contract` (contrat connu et cohérent avec la table cible) ; index partiel
`ix_me_client_event_recorded` sur `mission_event (tenant_id, recorded_at) WHERE client_event_id IS NOT NULL` ; les
quatre fonctions de 0119 (`field_replay_target_site`, `field_replay_keyed_rows`, `ingestion_reconciliation`,
`field_replay_gaps`) remplacées à signature identique, toujours SECURITY INVOKER sous la RLS de l'appelant. Les flux
machine de la réconciliation sont inchangés. Retour arrière destructif (refusé hors local/test/ci) : seules les
lignes des deux nouveaux contrats sont supprimées, définitions 0119 relues dans le fichier 0119 (testé).

Commandes : inchangées (`ingestion-reconcile`, `ingestion-field-gaps`, `ingestion-field-backfill [--apply]`) ; elles
couvrent les deux contrats. Un écart `TARGET_WITHOUT_JOURNAL` de note dont l'événement n'est pas désigné a
`target_id` NULL.

`monitor.snapshot()` (0118) : non modifiée ; la dernière entrée du journal (toutes lignes de la société) inclut ces
lignes, dont la réception est l'enregistrement de l'événement ou la réservation de la clé. `tests/test_ops_observability_sql.py`
a été rejoué sans changement.

Limites et restes :

- Étape de mission **sans** `client_event_id` (répartiteur en ligne) et création de mission (`client_request_id`) :
  non journalisées (pas un envoi de la file terrain).
- Refus avant le routeur (corps invalide, dont saisie différée sans identifiant ou sans heure, `If-Match` absent,
  permission absente) : non journalisés, comme en 0119.
- Repère sous concurrence : deux acceptations simultanées peuvent ne pas se voir (un tardif manqué, jamais inventé).
- GPS téléphone : **hors périmètre**, le canal différé est coupé ; le journaliser sans clé ni tardifs n'apporterait
  que des comptes de refus (§11.0).
- Note d'atelier : la clé désigne l'ordre de travail ; l'événement est désigné par la transaction (en direct) ou par
  un candidat unique (rattrapage). Volumes et performance de la réconciliation **NON MESURÉS** sur données réelles.
- Catalogue des données (fichiers réservés, non modifiés) : à mettre à jour par son propriétaire — journal « machine »
  à requalifier (saisies terrain, événements de mission, notes d'atelier), nouveaux contrats `field-mission-event` et
  `field-work-order-note`, préfixe `e:` de `dedup_key` (pseudonyme d'un identifiant client aléatoire), tables cibles
  `mission_event` et `work_order_event`.
- Aucune purge ; conservation toujours en attente de décision (0117).
