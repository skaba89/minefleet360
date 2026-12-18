# Sondes d'observabilité du VPS (P9-28)

Chantier FINAL99 P9-28 « VPS et observabilité », côté code et documentation. **Rien n'est activé** : aucun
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
  l'identité de surveillance. Lit la base par `docker exec -i minefleet-db-1 psql -U postgres`, comme
  `database-fingerprint.sql` et `audit-staging-readonly.sh`. Ne lit ni `.env.prod` ni `/etc/minefleet`.
- Deux requêtes (`observability_sql.py`) : la première détecte les objets présents (journal 0113, curseurs
  0115, audit partitionné 0004) ; la seconde ne nomme que ceux-là. La recette, en retard de migration, ne
  provoque donc pas d'erreur.
- Transaction `REPEATABLE READ READ ONLY`, `statement_timeout` 20 s, `lock_timeout` 2 s, annulée en fin de
  lecture. Aucune écriture en base.
- Contenu : code de société, indicateurs démo et statut, horodatages UTC des dernières données, statut des
  derniers passages de normalisation, couverture des partitions d'audit. Jamais une position, un engin, une
  personne ni un message d'erreur. Fichier `/var/lib/minefleet-observability/snapshot.json`, mode 0640,
  répertoire `root:minefleet-monitor` 0750, remplacé de façon atomique.
- En cas d'échec (base injoignable, réponse mal formée), le relevé précédent est conservé : il vieillit et la
  sonde le signale (UNKNOWN au-delà de `MF_OBS_SNAPSHOT_MAX_AGE_MINUTES`).

**Risque à accepter par le propriétaire.** La lecture se fait en super-utilisateur, seule façon de voir toutes
les sociétés sous la RLS forcée sans migration. Elle est limitée par la transaction en lecture seule, la
liste fermée des requêtes et la sortie agrégée. L'alternative est un rôle dédié `BYPASSRLS` avec `SELECT` sur
cinq tables. Il faudrait alors modifier l'amorçage de la base et les droits, ce qui est hors de ce lot.

Coût : `max(received_at)` par société utilise l'index `ix_fgp_received` à partir de la migration 0115. Sur une
base plus ancienne (la recette est en 0113 au 18-12), la lecture peut parcourir la table des positions ; elle
reste bornée par le délai de 20 s.

## 4. Mise en service (à faire seulement avec l'accord du propriétaire)

1. Choisir les seuils (§2) : tous les seuils par défaut sont des **valeurs de travail**.
2. Choisir les sociétés surveillées (`MF_OBS_GPS_TENANTS`, `MF_OBS_INGESTION_TENANTS`). Les sociétés de
   démonstration alimentées par un flux simulé ne doivent pas y figurer, sinon chaque arrêt du flux déclenche
   une alerte.
3. Collecte : copier les deux unités `minefleet-observability-collect.*`, `systemctl daemon-reload`, lancer
   une fois `systemctl start minefleet-observability-collect.service`, vérifier le fichier, puis activer le
   timer.
4. Ajouter les variables `MF_OBS_*` voulues dans `/etc/minefleet/monitor.env` (modèle commenté dans
   `monitor.env.example`). Commencer par `MF_OBS_CHECKS="disk ai"`, qui ne dépend d'aucune collecte.
5. Exécuter une fois `probe-observability.py` à la main avec ces variables avant le prochain passage du
   timer de surveillance. Une sonde en échec déclenche un e-mail au troisième passage.

Retour arrière : vider `MF_OBS_CHECKS` (retour au comportement antérieur), puis désactiver le timer de
collecte. Le relevé ne contient aucune donnée à purger en urgence.

## 5. Tests

| Test | Ce qu'il couvre | Où il tourne |
|---|---|---|
| `tests/test_ops_observability_probe.py` | chaque sonde, ses seuils, « coupée », « non planifiée », « non configurée », relevé absent, périmé, futur ou lien, intégration dans `probe-all.sh` | CI `ops-monitoring` (unittest, sans réseau) |
| `tests/test_ops_observability_collect.py` | faux `docker` : script READ ONLY, aucune écriture SQL, table absente non nommée, fichier 0640 atomique, relevé précédent conservé en cas d'échec, noms validés | CI `ops-monitoring` |
| `tests/test_ops_scheduled_jobs.py` | unités facultatives : `NOT_SCHEDULED` sans alerte, contrôle normal une fois installées | CI `ops-monitoring` |
| `backend/tests/test_ops_observability_sql.py` | requêtes réelles sur le schéma courant : détection, âge GPS exact, **une seule société visible sous la RLS** (aucune fuite), aucune coordonnée, couverture identique à `check_partitions`, lecture seule | CI `backend` (PostgreSQL) |

## 6. Limites

- Aucune sonde n'a tourné sur la recette ni sur la démo. Le collecteur a été essayé une fois, en lecture, sur
  la base de test jetable du lot.
- Les seuils ne sont pas qualifiés. 60 min pour le GPS ne tient compte ni des zones sans réseau ni des
  arrêts de nuit : un engin à l'arrêt n'émet rien.
- La sonde GPS mesure l'arrivée des positions par société, pas par engin. La perte de signal par engin
  reste traitée par `minefleet sweep-gps-signal`.
- Le journal d'ingestion ne couvre que les canaux HTTP (traceurs, TPMS), pas la saisie à l'écran.
