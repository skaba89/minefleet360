# Sondes d'observabilité du VPS (P9-28)

Chantier FINAL99 P9-28 « VPS et observabilité », complété par P11-23 (rôle de supervision à privilèges
minimaux, §3.1), côté code et documentation. **Rien n'est activé** : aucun
timer installé, aucune variable ajoutée sur un serveur, aucun e-mail envoyé. Toute mise en service se fait
avec l'accord du propriétaire, en suivant le §4.

Inventaire du disque associé : [INVENTAIRE_DISQUE_VPS_2026-12-18.md](INVENTAIRE_DISQUE_VPS_2026-12-18.md).

## 1. Ce qui existait déjà (inchangé)

| Sonde | Fichier | Ce qu'elle prouve |
|---|---|---|
| API et base | `probe-health.sh`, `probe-database.sh` | `/api/v1/health` et `/api/v1/ready` répondent 200 en HTTPS (la base répond au rôle applicatif) |
| Sauvegarde | `probe-backup-freshness.sh` | âge de la dernière archive locale `minefleet-*.dump` (26 h par défaut, 25 h sur la recette) |
| Tâches planifiées | `probe-scheduled-jobs.sh` | échec, dernière réussite trop ancienne, jamais exécutée |
| Agrégation et alertes | `probe-all.sh`, `alert-state.py`, `run-alert-monitor.py` | 3 échecs consécutifs ⇒ ALERT, retour à la normale ⇒ RECOVERED, envoi SMTP repris |

L'identité de surveillance (`minefleet-monitor`) n'a ni accès Docker ni identifiants de base. C'est pour cela
que les nouvelles sondes « données » passent par un **relevé** produit à part (§3).

## 2. Ce qui est ajouté

| Sonde (`MF_OBS_CHECKS`) | Source | Règle | Seuil par défaut (valeur de travail) | Sans configuration |
|---|---|---|---|---|
| `disk` | `shutil.disk_usage` sur `MF_DISK_PATHS` (`/`) | même calcul que `Use%` de `df` | avertissement 75 % (objectif de l'inventaire, aucune alerte), critique 90 % | — |
| `ai` | `GET <MF_OBS_AI_GATEWAY_URL>/healthz` | 200 attendu si la passerelle est déclarée active | délai 5 s | **coupée = état normal, OK, aucune alerte** |
| `database` | relevé | relevé récent (la base a répondu à une lecture) ; base primaire (`pg_is_in_recovery()` faux) | relevé de moins de 20 min | — |
| `gps` | relevé | âge de la dernière position **reçue** (horloge serveur) par société listée | 60 min, ou `CODE:minutes` par société | `NOT_CONFIGURED`, aucune alerte |
| `ingestion` | relevé | âge de la dernière entrée du journal d'ingestion P9-05, tout statut | 60 min, ou `CODE:minutes` | `NOT_CONFIGURED`, aucune alerte |
| `normalization` | relevé | dernier passage P9-06 en échec, jamais terminé ou trop ancien, par société et flux | `MF_OBS_NORMALIZATION_MAX_AGE_HOURS` | **`NOT_SCHEDULED`, aucune alerte** (rien n'est planifié par le dépôt) |
| `audit-partitions` | relevé | partition par défaut présente et vide ; au moins N mois couverts après le mois courant | 3 mois (comme `minefleet audit check-partitions --min-months 3`) | — |

Tâches planifiées : `MF_SCHEDULED_OPTIONAL_UNITS` liste les unités dont la planification n'est pas décidée.
Tant qu'une telle unité n'est pas installée, `probe-scheduled-jobs.sh` écrit `NOT_SCHEDULED` au lieu d'une
alerte « UNKNOWN ». Une fois installée, elle est contrôlée comme les autres. Exemple pour les partitions
d'audit (#1040, timer mensuel) : `MF_SCHEDULED_UNITS="… minefleet-audit-partitions:768"` (32 jours) et
`MF_SCHEDULED_OPTIONAL_UNITS="minefleet-audit-partitions"`. Le timer étant mensuel, il faut lancer l'unité une
première fois à la main après installation, sinon elle est signalée « jamais exécutée ».

Âge de la dernière sauvegarde : déjà couvert par `probe-backup-freshness.sh`. Réplication : aucune réplique
n'est déployée, donc rien à mesurer ; une base trouvée en mode restauration est signalée CRITICAL.

Codes de sortie de `probe-observability.py` : 0 OK (avertissements compris), 2 CRITICAL, 3 UNKNOWN
(configuration invalide, relevé absent, périmé, daté dans le futur ou mal formé). Une sortie CRITICAL l'emporte
sur UNKNOWN. `probe-all.sh` n'appelle la sonde que si `MF_OBS_CHECKS` n'est pas vide : **sans cette variable,
le comportement de la surveillance est identique à celui d'avant**.

## 3. Le relevé (`collect-observability.py`)

- Exécuté par root (unité `minefleet-observability-collect.service`, toutes les 5 min), jamais par
  l'identité de surveillance. Depuis P11-23, il lit la base sous le rôle **`mf_monitor`**, et non plus en
  super-utilisateur : `docker exec -i -e PGPASSWORD minefleet-db-1 psql -h minefleet-db -U mf_monitor`, puis
  une seule instruction, `SELECT monitor.snapshot()`.
- Transaction `REPEATABLE READ READ ONLY`, `statement_timeout` 20 s, `lock_timeout` 2 s, annulée en fin de
  lecture. Aucune écriture en base. Le rôle a en plus `default_transaction_read_only = on`.
- Contenu (inchangé, schéma 1) : code de société, indicateurs démo et statut, horodatages UTC des dernières
  données, statut des derniers passages de normalisation, couverture des partitions d'audit. Jamais une
  position, un engin, une personne, un identifiant de ligne ni un message d'erreur. Fichier
  `/var/lib/minefleet-observability/snapshot.json`, mode 0640, répertoire `root:minefleet-monitor` 0750,
  remplacé de façon atomique.
- En cas d'échec (base injoignable, rôle non activé, réponse mal formée), le relevé précédent est conservé :
  il vieillit et la sonde le signale (UNKNOWN au-delà de `MF_OBS_SNAPSHOT_MAX_AGE_MINUTES`).
- Mot de passe : fichier hors dépôt `/etc/minefleet/observability-db.secret` (root, 0600), transmis à l'unité
  par `LoadCredential` (copie privée 0400), puis à psql par l'environnement (`-e PGPASSWORD` sans valeur :
  jamais dans une ligne de commande visible). Le collecteur refuse un lien symbolique, un fichier lisible par
  le groupe ou les autres, un fichier vide ou de plusieurs lignes (code 2, aucune connexion tentée).
- Connexion par l'alias réseau `minefleet-db` et non par `127.0.0.1` : dans l'image officielle, les
  connexions locales du conteneur sont en `trust` (le mot de passe n'y serait pas vérifié) ; par l'alias, la
  règle `host all all all scram-sha-256` s'applique. Root, qui a accès à Docker, peut de toute façon devenir
  super-utilisateur : le mot de passe protège surtout contre une connexion depuis un autre conteneur, et la
  vraie barrière est l'étendue des droits du rôle.
- La base doit être en **0118 ou plus**. Plus ancienne (recette en 0113 au 18-12), `monitor.snapshot()`
  n'existe pas : la collecte échoue (code 3) et la sonde signale un relevé absent. Il n'y a plus de lecture
  en super-utilisateur de secours.

### 3.1 Rôle `mf_monitor` et fonction `monitor.snapshot()` (P11-23, migration 0118)

| Élément | Valeur |
|---|---|
| Rôle | `mf_monitor` : `LOGIN` seulement après activation, `NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION NOINHERIT`, `CONNECTION LIMIT 2`, lecture seule par défaut, `statement_timeout` 20 s |
| Droits | `CONNECT` sur la base, `USAGE` sur le schéma `monitor`, `EXECUTE` sur `monitor.snapshot()`. **Aucun** droit sur une table, une vue, une séquence ; aucune politique RLS ; aucun `CREATE` |
| Fonction | `monitor.snapshot()` : `SECURITY DEFINER` (propriétaire `mf_owner`), `search_path = pg_catalog, pg_temp`, `TimeZone = UTC`, aucune écriture ; `EXECUTE` révoqué à PUBLIC, donc refusé à `mf_app` |
| Visibilité | `mf_owner` reste soumis à la RLS forcée. La fonction pose elle-même le contexte : un marqueur de transaction `app.monitor_snapshot`, posé puis retiré, pour lister les sociétés (politique `tenant.monitor_owner_tenant_list`, pour `mf_owner` seul ; le contexte plateforme seul ne suffit pas, pour ne rien élargir des autres lectures du propriétaire), puis une société à la fois (politiques `monitor_owner_read`, `tenant_id = app.current_tenant_id()`, sur `fleet_gps_position`, `ingestion_journal`, `normalization_watermark`). Le contexte de l'appelant est rétabli en sortie |
| Création du rôle | hors Alembic (objet de l'instance) : `00_bootstrap.sh` le crée `NOLOGIN` sur toute nouvelle instance ; `verify-restore.sh` le recrée `NOLOGIN` pour la restauration isolée ; `dr-rebuild-host.sh` lui donne `CONNECT` ; `infra/db/monitor-role.sql` l'active. La migration 0118 accorde `USAGE`/`EXECUTE` seulement si le rôle existe déjà, et n'échoue pas sinon |
| Dev/CI | `mf_owner` est membre `SET` sans héritage de `mf_monitor` (bootstrap avec `MF_CREATE_TEST_DB=true` seulement), pour que les tests exécutent la fonction sous l'identité réelle |

**Choix retenu et alternative écartée.**

| Critère | Fonction `SECURITY DEFINER` étroite (retenu) | Rôle `BYPASSRLS` + `SELECT` sur colonnes |
|---|---|---|
| Ce que le rôle peut lire | le seul relevé agrégé, rien d'autre | toutes les lignes des colonnes accordées, de toutes les sociétés (ex. chaque `received_at` de chaque position : le rythme d'activité de chaque engin) |
| Attribut sensible | aucun | `BYPASSRLS` : contourne la RLS sur toute table où un droit serait ajouté plus tard par erreur |
| Création | migration (fonction, politiques) + rôle sans attribut | super-utilisateur obligatoire pour `BYPASSRLS` (hors Alembic, hors CI) |
| Évolution | modifier le relevé exige une migration relue | modifier les requêtes du collecteur suffit, sans revue SQL côté base |
| Contrôle | `test_security_p10a.py` : `mf_monitor` n'exécute que `monitor.snapshot`, ne lit ni n'écrit aucune relation ; `mf_app` garde son allowlist exacte | il faudrait lister colonne par colonne et surveiller l'attribut |
| Coût | 4 politiques pour `mf_owner` (propriétaire, qui peut déjà lever la RLS de ses tables) dont une déclarée en exception dans `POLICY_EXCEPTIONS` | aucun changement de schéma |

Le contournement par `ALTER TABLE … NO FORCE ROW LEVEL SECURITY` (comme `app.purge_gps_positions`) est
écarté : verrou `ACCESS EXCLUSIVE` toutes les 5 min et impossible dans une transaction en lecture seule.

Coût : `max(received_at)` par société utilise l'index `ix_fgp_received` (0115). Une société à la fois :
autant de requêtes indexées que de sociétés.

## 4. Mise en service (à faire seulement avec l'accord du propriétaire)

Prérequis : base en 0118 ou plus (pour la recette, voir
[MISE_A_JOUR_RECETTE_0113_VERS_TETE.md](MISE_A_JOUR_RECETTE_0113_VERS_TETE.md)).

1. Choisir les seuils (§2) : tous les seuils par défaut sont des **valeurs de travail**.
2. Choisir les sociétés surveillées (`MF_OBS_GPS_TENANTS`, `MF_OBS_INGESTION_TENANTS`). Les sociétés de
   démonstration alimentées par un flux simulé ne doivent pas y figurer, sinon chaque arrêt du flux déclenche
   une alerte.
3. **Mot de passe du rôle, créé par le propriétaire** (jamais dans le dépôt, un ticket ou une conversation) :

   ```bash
   sudo install -m 600 -o root -g root /dev/null /etc/minefleet/observability-db.secret
   sudo sh -c 'openssl rand -hex 32 > /etc/minefleet/observability-db.secret'
   ```

4. **Activation du rôle** (super-utilisateur, base applicative ; le mot de passe passe par l'entrée standard,
   et `log_statement` est coupé pour la transaction) :

   ```bash
   cd /opt/minefleet
   { printf '\\set monitor_pw %s\n' "$(sudo cat /etc/minefleet/observability-db.secret)"; \
     cat infra/db/monitor-role.sql; } | docker exec -i minefleet-db-1 psql -XqAt -U postgres -d minefleet
   ```

   Résultat attendu : une ligne `OK : mf_monitor activé`. Le script est idempotent (rotation : changer le
   fichier, relancer). Il crée le rôle s'il manque (instance antérieure à P11-23), lui donne `LOGIN`, le
   mot de passe, `CONNECT`, `USAGE` sur `monitor` et `EXECUTE` sur `monitor.snapshot()`, puis vérifie qu'il
   n'a aucun droit d'écriture.
5. Collecte : copier les deux unités `minefleet-observability-collect.*`, `systemctl daemon-reload`, lancer
   une fois `systemctl start minefleet-observability-collect.service`, vérifier le fichier
   (`OK : relevé écrit (N société(s))` dans le journal de l'unité), puis activer le timer.
6. Ajouter les variables `MF_OBS_*` voulues dans `/etc/minefleet/monitor.env` (modèle commenté dans
   `monitor.env.example`). Commencer par `MF_OBS_CHECKS="disk ai"`, qui ne dépend d'aucune collecte.
7. Exécuter une fois `probe-observability.py` à la main avec ces variables avant le prochain passage du
   timer de surveillance. Une sonde en échec déclenche un e-mail au troisième passage.

Retour arrière : vider `MF_OBS_CHECKS` (retour au comportement antérieur), désactiver le timer de collecte,
puis couper le rôle : `docker exec minefleet-db-1 psql -U postgres -c "ALTER ROLE mf_monitor NOLOGIN PASSWORD
NULL"` et supprimer le fichier secret. Le relevé ne contient aucune donnée à purger en urgence.

## 5. Tests

| Test | Ce qu'il couvre | Où il tourne |
|---|---|---|
| `tests/test_ops_observability_probe.py` | chaque sonde, ses seuils, « coupée », « non planifiée », « non configurée », relevé absent, périmé, futur ou lien, intégration dans `probe-all.sh` | CI `ops-monitoring` (unittest, sans réseau) |
| `tests/test_ops_observability_collect.py` | faux `docker` : rôle `mf_monitor` (jamais `postgres`), mot de passe par l'environnement et jamais en argument ni en sortie, fichier de mot de passe refusé (droits, lien, vide, plusieurs lignes) avant toute connexion, script READ ONLY limité à `SELECT monitor.snapshot()`, fichier 0640 atomique, relevé précédent conservé en cas d'échec, noms validés, unité par `LoadCredential` | CI `ops-monitoring` |
| `tests/test_ops_scheduled_jobs.py` | unités facultatives : `NOT_SCHEDULED` sans alerte, contrôle normal une fois installées | CI `ops-monitoring` |
| `backend/tests/test_ops_observability_sql.py` | `monitor.snapshot()` sous `mf_monitor` : attributs du rôle, **agrégats de toutes les sociétés** (âge GPS exact pour deux sociétés), aucune coordonnée ni identifiant, contexte de l'appelant rétabli, couverture identique à `check_partitions`, aucune lecture de table métier ni écriture (droits refusés), `mf_app` refusé, aller-retour 0118 ↔ 0117 | CI `backend` (PostgreSQL) |
| `backend/tests/test_security_p10a.py` | `mf_monitor` n'exécute que `monitor.snapshot` parmi les fonctions `SECURITY DEFINER`, ne lit ni n'écrit aucune relation hors catalogues PostGIS, aucune politique ; allowlist de `mf_app` inchangée ; exception `monitor_owner_tenant_list` déclarée | CI `backend` |

## 6. Limites

- Aucune sonde n'a tourné sur la recette ni sur la démo ; le rôle `mf_monitor` n'existe ni sur la recette ni
  sur la démo (rien n'est activé). Le collecteur a été essayé en lecture sur la base de test jetable du lot.
- Le relevé reste au schéma 1 : pas de comptes du journal d'ingestion par statut (seulement l'heure de la
  dernière entrée). Les ajouter exige une migration relue.
- Les seuils ne sont pas qualifiés. 60 min pour le GPS ne tient compte ni des zones sans réseau ni des
  arrêts de nuit : un engin à l'arrêt n'émet rien.
- La sonde GPS mesure l'arrivée des positions par société, pas par engin. La perte de signal par engin
  reste traitée par `minefleet sweep-gps-signal`.
- Le journal d'ingestion ne couvre que les canaux HTTP (traceurs, TPMS), pas la saisie à l'écran.
