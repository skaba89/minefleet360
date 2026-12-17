# Runbook — supervision et résilience de l'API (Lot 20, P7)

Document d'exploitation. Il complète `docs/MONITORING_HEALTH.md` (sondes, alertes, notifications) avec le
comportement de l'API quand PostgreSQL est dégradé, les délais bornés, les signaux à suivre et la procédure de
diagnostic. **Les seuils proposés sont des valeurs techniques de départ, à valider** par l'exploitant en recette
sous charge réelle ; aucun n'est approuvé. Rien ici n'a été exécuté sur un serveur réel (VPS, recette ou
production) : les preuves sont des tests locaux, sur une base PostgreSQL 16 de test dédiée.

## 1. Sondes

| Sonde | Rôle | Dépend de la base | Réponse |
| --- | --- | --- | --- |
| `GET /api/v1/health` | vivacité (liveness) du processus API | **non** | `200 {"status":"ok"}` |
| `GET /api/v1/ready` | préparation (readiness) : `SELECT 1` avec le rôle restreint `mf_app` | oui | `200 {"status":"ok"}` ou `503 {"status":"unavailable"}` |
| `infra/deploy/probe-health.sh` | sonde HTTPS externe de `/health` | non | code 0 / 2 / 3 |
| `infra/deploy/probe-database.sh` | sonde HTTPS de `/ready` (aucun accès Docker ni identifiant SQL) | oui | code 0 / 2 / 3 |
| `infra/deploy/probe-backup-freshness.sh`, `probe-scheduled-jobs.sh`, `probe-all.sh` | sauvegardes, timers, consolidation | — | voir `MONITORING_HEALTH.md` |

Les deux routes sont anonymes et ne renvoient que `status` : ni version, ni nom d'hôte, ni rôle, ni chaîne de
connexion, ni donnée d'une société (vérifié par test). Les sondes curl sont bornées à 5 s de connexion et 12 s au
total.

**Règle de décision.** `/health` KO : processus, conteneur, proxy ou réseau ; redémarrer l'API peut aider.
`/health` OK et `/ready` KO : incident de base de données ; **ne pas redémarrer l'API en boucle**, elle se
reconnecte seule au rétablissement (testé). Un orchestrateur ne doit redémarrer le conteneur que sur la liveness.

Au démarrage, l'API vérifie que son rôle n'est ni super-utilisateur ni `BYPASSRLS` (DBT-48) : si PostgreSQL est
indisponible à ce moment, le démarrage échoue (en 5 s, voir §2) et `restart: unless-stopped` relance le
conteneur. C'est attendu ; corriger la base d'abord.

## 2. Délais bornés (état du code)

| Élément | Valeur | Où | Effet au dépassement |
| --- | --- | --- | --- |
| Établissement de connexion (`connect_timeout`) | 5 s | `app/core/db.py`, `app/core/ratelimit.py`, listener GPS | `/ready` 503 (journal `readiness_failed`) ; requête `503 SERVICE_BUSY`, `Retry-After: 2` (D-DEL-09) |
| Durée d'une instruction (`statement_timeout`) | 30 s (à valider) | `app/core/db.py` | PostgreSQL annule (`57014`) → `503 SERVICE_BUSY`, `Retry-After: 2` |
| Attente de verrou (`lock_timeout`) | 5 s (`MF_DB_LOCK_TIMEOUT_MS`, refusé au démarrage si ≤ 0 ou > 30 000) | `app/core/db.py` | `55P03` → `503 SERVICE_BUSY` |
| Attente d'une connexion du pool (`pool_timeout`) | 30 s | `app/core/db.py` | erreur `TimeoutError` SQLAlchemy → `503 SERVICE_BUSY`, `Retry-After: 2`, journal `database_pool_exhausted` (D-DEL-09) |
| Taille du pool applicatif | 5 + 10 en débordement, par worker | défaut SQLAlchemy | — |
| Pool des compteurs d'authentification | 2 + 5, `statement_timeout` 10 s, `lock_timeout` 5 s | `app/core/ratelimit.py` | — |
| Listener LISTEN/NOTIFY (SSE GPS) | 1 connexion par worker ; reconnexion après 2, 4… jusqu'à 30 s | `app/fleet/gps_notification_listener.py` | flux relus toutes les 15 s au plus |
| Flux SSE | 60 s maximum, 32 flux par worker | `app/fleet/gps_stream_router.py` | `429 RATE_LIMITED` au-delà |

Sur `cedd11c` (avant ce lot), l'établissement de connexion n'était pas borné : psycopg attend alors **130 s** par
défaut un serveur muet, au-delà du budget de 12 s de la sonde, et aucune instruction SQL n'était limitée dans
le temps (règle ST-85 de `docs/STRATEGIE_QUALITE_CI.md` non respectée). Ces constantes sont dans le code faute
de pouvoir modifier `config.py` dans ce lot ; voir les propositions du §6.

**Budget de connexions (calcul à partir du code, non mesuré)** : jusqu'à 15 (pool) + 7 (compteurs) + 1
(listener) = 23 connexions par worker, soit 46 pour les 2 workers par défaut (`MF_API_WORKERS`), plus les tâches
planifiées (une session chacune). Le `max_connections` effectif du serveur est à relever (défaut PostgreSQL :
100) ; garder une marge pour les connexions d'administration et de sauvegarde.

## 3. Comportements vérifiés localement

Tous dans `backend/tests/test_ops_resilience.py`, exécutés sur une base `*_test` isolée. Les pannes sont
simulées **sur la base de test seulement** : retrait du droit `CONNECT` de `mf_app` sur la base courante puis
`pg_terminate_backend` filtré par `datname = current_database()` et rôle applicatif, ou serveur TCP local muet.
Le service PostgreSQL de la machine n'est jamais arrêté.

| Scénario | Résultat attendu et vérifié |
| --- | --- |
| Base refusant les connexions | `/ready` 503 `{"status":"unavailable"}` et journal `readiness_failed` (type d'erreur seul), `/health` 200, requête authentifiée `503 SERVICE_BUSY` + `Retry-After: 2` (D-DEL-09) au corps normalisé `{code, message_fr, details, request_id}` sans trace, sans nom de base, de rôle ni de pilote |
| Rétablissement | `/ready` 200 et requête métier 200, **sans redémarrer l'API** |
| Toutes les connexions applicatives coupées (équivalent d'un redémarrage PostgreSQL) | `pool_pre_ping` écarte les connexions mortes : `/ready` et requête métier 200 immédiatement |
| PostgreSQL muet (connexion TCP acceptée, aucune réponse) | `/ready` 503 en moins de 12 s (5,03 s mesurés une fois, machine partagée) au lieu de 130 s ; même borne pour le pool des compteurs d'authentification |
| Pool saturé (aucune connexion libre avant `pool_timeout`) | `503 SERVICE_BUSY` + `Retry-After: 2`, journal `database_pool_exhausted` ; la même route répond dès qu'une connexion est rendue |
| Connexion coupée pendant une instruction ou un `COMMIT` | reste `500 INTERNAL_ERROR` : l'issue d'une écriture est incertaine, le client n'est pas invité à la rejouer |
| Instruction trop longue | `503 SERVICE_BUSY` + `Retry-After: 2`, journal `database_error` avec `sqlstate 57014` sans texte SQL |
| Exception inattendue | `500 INTERNAL_ERROR` générique ; le message n'est pas renvoyé ; le journal contient la trace pour l'exploitant mais ni en-tête `Authorization`, ni jeton, ni cookie |
| Parcours de connexion (succès, échec, jeton invalide) et panne de base | aucun mot de passe (utilisateur, `mf_app`, `mf_owner`), secret JWT, jeton d'accès ni `Bearer` dans les journaux JSON |
| Connexion LISTEN coupée en cours de flux | événement `GPS notification listener indisponible` (sans URL), réveil de rattrapage des abonnés, LISTEN rétabli, notification suivante livrée |
| Liveness | `/health` n'appelle jamais le moteur de base |

## 4. Signaux et seuils proposés (à valider)

| Signal | Source | Seuil proposé (à valider) | Gravité |
| --- | --- | --- | --- |
| `/ready` non 200 | `probe-database.sh` / `alert-state.py` | 3 échecs consécutifs à 1 min (existant) | critique |
| `/health` non 200 depuis l'extérieur | `probe-health.sh` | 3 échecs consécutifs à 1 min (existant) | critique |
| Taux de réponses 5xx | journaux du proxy | > 1 % sur 5 min, ou > 20 en 5 min | majeure |
| `database_error` avec `sqlstate` `57014` ou `55P03` | journaux JSON de l'API | > 10 en 5 min | majeure (requêtes lentes, verrous) |
| `database_pool_exhausted` | journaux JSON de l'API | ≥ 1 | majeure (pool saturé) |
| `readiness_failed` (champ `error_type`) | journaux JSON de l'API | corréler avec `/ready` non 200 | selon la sonde |
| `GPS notification listener indisponible` | journaux JSON de l'API | > 3 en 10 min | mineure (SSE dégradé, relecture 15 s) |
| Connexions PostgreSQL | `SELECT count(*) FROM pg_stat_activity` | > 80 % de `max_connections` | majeure |
| Disque du volume PostgreSQL | supervision système | > 80 % alerte, > 90 % critique | majeure / critique |
| Âge de la dernière sauvegarde | `probe-backup-freshness.sh` | > 26 h (existant) | critique |
| Dérive d'horloge (NTP) | `timedatectl` / chrony | > 1 s | majeure (jetons, horodatages UTC) |
| Expiration TLS | supervision externe | < 14 jours | majeure |
| Latence p95 / p99 | à mesurer (Lot 19, séparé) | non fixé ici | — |

## 5. Procédures de diagnostic

Commandes en lecture seule, à exécuter sur l'hôte de déploiement avec les droits appropriés ; ne jamais copier
de mot de passe, d'URL contenant un secret ni de contenu métier dans un ticket.

1. **`/ready` KO, `/health` OK** : `docker compose ps db` et état du conteneur ; `pg_isready` dans le conteneur ;
   espace disque du volume ; journaux PostgreSQL (`FATAL`, `PANIC`, `could not write`). Au rétablissement,
   vérifier que `/ready` repasse à 200 sans action sur l'API.
2. **Rafale de `503 SERVICE_BUSY`** : requêtes longues et verrous :
   `SELECT pid, state, wait_event_type, now() - query_start AS duree, left(query, 60) FROM pg_stat_activity
   WHERE datname = 'minefleet' AND state <> 'idle' ORDER BY duree DESC;` puis `pg_locks` pour les attentes.
   Ne terminer une session qu'après analyse et avec l'accord du responsable d'exploitation.
3. **Requêtes qui attendent ~30 s puis 503** (`database_pool_exhausted`) : pool saturé. Compter les
   connexions `mf_app` par état ; rechercher des transactions `idle in transaction` ; vérifier le nombre de
   workers et `max_connections` (§2).
4. **Redémarrage ou bascule PostgreSQL** : aucune action sur l'API n'est nécessaire ; vérifier `/ready`, puis
   un parcours de connexion. Les flux SSE se reconnectent seuls (relecture complète à la reconnexion).
5. **Flux GPS figés** : rechercher `GPS notification listener indisponible` ; vérifier qu'une session `LISTEN`
   existe dans `pg_stat_activity` par worker. Sans listener, les écrans se rafraîchissent toutes les 15 s.
6. **Horloge** : l'application stocke en UTC (`SystemClock`) ; une dérive fausse l'expiration des jetons, les
   tolérances d'antidatage et les fenêtres de limitation. Vérifier la synchronisation NTP de l'hôte et du
   serveur PostgreSQL.
7. **Disque et sauvegardes** : `probe-backup-freshness.sh` ; une sauvegarde récente ne prouve pas sa
   restauration (voir `verify-restore.sh` et `PROTOCOLE_RESTAURATION_EXTERNE.md`).

## 6. Limites connues et propositions (fichiers hors périmètre de ce lot)

1. **Pool saturé et connexion impossible → 503** : *appliqué (décision déléguée D-DEL-09, 15 décembre 2026)*.
   `sqlalchemy.exc.TimeoutError` et un `OperationalError` levé à l'ouverture d'une connexion (refus, délai de
   connexion, base fermée au rôle) renvoient `503 SERVICE_BUSY` avec `Retry-After: 2`, même code et même corps
   que le délai de requête (`57014`). L'ouverture est reconnue par le chemin de SQLAlchemy qui l'enveloppe
   (`Connection._handle_dbapi_exception_noconnection`) et l'absence d'instruction : une erreur SQL ordinaire,
   ou une connexion perdue pendant une instruction ou un `COMMIT`, reste en 500 (issue d'écriture incertaine).
   Une base fermée par erreur de configuration (mot de passe, base absente) répond aussi 503 : le journal
   `database_error` (`error_type`) reste la source du diagnostic. Tests : `tests/test_ops_resilience.py`.
2. **Paramétrage** (`app/core/config.py`) : *appliqué en partie (D-DEL-09)*. `db_lock_timeout_ms` est borné
   (`> 0` et `≤ 30 000`, le délai d'exécution, conservé à 30 s ; valeur par défaut 5 000 inchangée) : une valeur
   hors bornes refuse le démarrage. Reste proposé : exposer `MF_DB_CONNECT_TIMEOUT_SECONDS`,
   `MF_DB_STATEMENT_TIMEOUT_MS`, la taille du pool et `pool_timeout` (constantes de `db.py`, non modifié).
   `rotation_min_cycle` n'est **pas** borné : la valeur 0 est un réglage permis et testé
   (`tests/test_cycle_statistics.py::test_zero_minimum_cycle_setting_never_yields_a_zero_usual_duration`).
3. **Journal de préparation** (`app/main.py`) : *appliqué (D-DEL-09)*. `/ready` en échec écrit l'événement
   `readiness_failed` avec le seul champ `error_type` (jamais le message, l'hôte, la base ni le rôle) ; la
   réponse reste `{"status":"unavailable"}`.
4. **Inventaire des routes publiques** (`authz_matrix.yaml`, test ST-01) : `/ready` est anonyme mais absent de
   `public_routes` ; le test ST-01 s'appuie sur OpenAPI et ne voit pas les routes `include_in_schema=False`.
   Proposition : déclarer `GET /ready` et inventorier `app.routes` plutôt que le schéma.
5. **Sonde de conteneur** (`infra/deploy/docker-compose.prod.yml`) : le service `api` n'a pas de `healthcheck`.
   Proposition : liveness `/api/v1/health` via `python -c` (l'image n'embarque pas forcément curl). Non modifié
   ici : changement de déploiement à valider sur l'environnement réel.
6. **`idle_in_transaction_session_timeout`** : non positionné. Décision du propriétaire (par exemple 60 s,
   à valider) : il borne une transaction oubliée, mais PostgreSQL ferme alors la session.
7. **Journaux de uvicorn** : le journal d'accès contient le chemin et la chaîne de requête ; aucune route de
   l'API ne reçoit aujourd'hui de jeton ou de mot de passe en paramètre de requête (vérifié par recherche dans
   le code), règle à conserver. Après une exception non gérée, Starlette la relance et uvicorn journalise la
   trace (`Exception in ASGI application`) : restreindre l'accès au stockage des journaux.

## 7. Ce qui reste à vérifier sur un environnement réel (non fait, faute d'autorisation)

- Scénario `OBS-01` (`docs/qa/INDUSTRIAL_ACCEPTANCE_TESTS.md`) : panne PostgreSQL réelle en recette isolée,
  alerte reçue et acquittée, délai de rétablissement chronométré.
- Redémarrage réel du conteneur PostgreSQL et bascule réseau (Docker, proxy, Caddy) ; ici simulés par
  coupure de connexions sur une base de test.
- Calibration de `statement_timeout` (30 s) contre les requêtes réelles les plus longues (rapports, exports,
  Tour de contrôle) avec des volumes de recette ; mesure de charge (Lot 19, séparé).
- `max_connections`, saturation du pool sous charge, latences p95/p99.
- Synchronisation NTP, saturation disque, rotation et confidentialité des journaux sur l'hôte.
- Comportement derrière le proxy partagé (`docker-compose.edge.yml`) et délais du proxy pour les flux SSE.

## 8. Partitions mensuelles du journal d'audit (P8-04 tranche 1, écart DB-03)

`audit_event` est partitionnée par mois (migration 0004) avec une partition par défaut `audit_event_default` qui
doit rester vide. La migration n'a créé que 12 mois d'avance ; sans entretien, l'audit tomberait ensuite dans la
partition par défaut, et la création ultérieure de la partition du mois serait refusée par PostgreSQL.

| Élément | Rôle |
| --- | --- |
| `minefleet audit ensure-partitions [--months-ahead 12]` | crée les partitions manquantes du mois courant à N mois (1 à 36) par `app.ensure_audit_partitions` (0004) : mêmes bornes, propriétaire `mf_owner`, RLS activée et forcée, aucun droit pour `PUBLIC`/`mf_app` ; index et triggers d'ajout seul clonés de la table mère. Idempotente, verrou consultatif, `lock_timeout` 5 s. N'altère ni ne supprime aucune partition, ne déplace aucune ligne. Exige le propriétaire du schéma (`MF_OWNER_PASSWORD`) ; refuse tout autre rôle, super-utilisateur compris. Codes : 0, 2 refus, 3 échec base (rien n'est créé). |
| `minefleet audit check-partitions [--min-months 3]` | lecture seule du catalogue, rôle `mf_app` : partition par défaut vide (taille physique nulle : la RLS forcée sans politique empêche tout rôle sans `BYPASSRLS` d'en compter les lignes) et couverture sans trou d'au moins M mois. Codes : 0 OK, 2 CRITIQUE, 3 indéterminé. |
| `infra/deploy/systemd/minefleet-audit-partitions.{service,timer}` | le 1er de chaque mois à 04:15 : création (service compose `migrate`, propriétaire) puis vérification (service `api`, rôle applicatif), via `run-scheduled-job.sh` et l'image de la release. **Non activé.** |

Installation (sur décision de l'exploitant, jamais pendant une recette en cours) :

1. Contrôle manuel depuis `infra/deploy`, reçu de release présent :
   `bash run-scheduled-job.sh audit-check-partitions` puis `bash run-scheduled-job.sh audit-ensure-partitions`.
   Le premier doit afficher deux lignes `OK` ; le second « aucune à créer » ou la liste des partitions créées.
2. `sudo cp infra/deploy/systemd/minefleet-audit-partitions.{service,timer} /etc/systemd/system/`, adapter
   `WorkingDirectory` et les chemins au déploiement réel, `sudo systemctl daemon-reload`.
3. Premier passage : `sudo systemctl start minefleet-audit-partitions.service`, puis
   `journalctl -u minefleet-audit-partitions.service` (aucun secret n'y est écrit).
4. `sudo systemctl enable --now minefleet-audit-partitions.timer`.
5. Alerte : ajouter `minefleet-audit-partitions:840` (35 jours, l'unité est mensuelle) à `MF_SCHEDULED_UNITS`
   dans `/etc/minefleet/monitor.env`. Un échec de création ou de vérification met l'unité en échec ;
   `probe-scheduled-jobs.sh`, donc `probe-all.sh` et `alert-state.py`, passent en CRITIQUE. La sonde de
   supervision n'est pas élargie : elle n'a ni accès Docker ni identifiant SQL et n'interroge pas la base.
   La vérification n'a donc lieu qu'au passage mensuel ; pour une détection plus rapide, lancer
   `run-scheduled-job.sh audit-check-partitions` plus souvent (timer distinct, à décider).

Retour arrière : `sudo systemctl disable --now minefleet-audit-partitions.timer` et supprimer les deux fichiers
de `/etc/systemd/system/`. Les partitions déjà créées sont vides ou contiennent l'audit de leur mois : ne pas les
supprimer.

**Partition par défaut non vide (CRITIQUE).** Ne pas relancer la création en boucle : PostgreSQL refuse de
créer la partition d'un mois dont des lignes sont dans la partition par défaut (`SQLSTATE 23514`, code 3, rien
n'est créé). La redistribution (détacher la partition par défaut, créer la partition du mois, recopier les
lignes, rattacher) exige de lever temporairement la RLS forcée et le trigger d'ajout seul de la partition par
défaut : c'est une opération sur le journal d'audit, **non outillée par cette tranche**, à écrire, tester sur une
copie restaurée et faire approuver avant usage. En attendant, l'audit continue d'être écrit (dans la partition
par défaut) : aucune perte, seule la répartition est dégradée.
