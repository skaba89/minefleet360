# Supervision HTTP — MineFleet 360

## Contrôle passif de l'application

Un endpoint `GET /api/v1/health` existe déjà. Le script `infra/deploy/probe-health.sh` effectue un contrôle HTTPS en lecture seule. Il exige HTTP 200, ne suit pas les redirections, et n'enregistre ni corps de réponse ni jeton. Un résultat non nul doit être traité comme une alerte par le système de supervision.

```bash
MINEFLEET_BASE_URL=https://minefleet.example.org bash infra/deploy/probe-health.sh
```

Codes de sortie : `0` = OK ; `2` = critique ou configuration invalide ; `3` = prérequis absent. Prévoir un contrôle à la minute depuis **un hôte externe** et configurer au minimum une alerte après trois échecs consécutifs, puis une notification de rétablissement. Le système de notification et ses destinataires restent à configurer par l'exploitant. Éviter d'alerter sur un seul échec réseau isolé.

## Limites et prochaines vérifications

La réponse HTTP de `/health` est une sonde de vivacité **de l'API** (elle ne sollicite jamais la base), pas une preuve que PostgreSQL fonctionne, que les migrations sont courantes ou que le service respecte un SLO. La sonde de préparation `GET /api/v1/ready` vérifie la base avec le rôle non privilégié `mf_app` (voir ci-dessous et `docs/ops/RUNBOOK_RESILIENCE.md`). Superviser en plus les sauvegardes, la réplication externe, la saturation disque, l'expiration TLS, les erreurs 5xx et les délais p95/p99. Aucun mot de passe ou URL contenant un token ne doit figurer dans les logs de monitoring. Un essai de panne simulée et de notification est requis avant le pilote.

## Contrôle PostgreSQL par la sonde de préparation

```bash
MINEFLEET_BASE_URL=https://minefleet.example.org bash infra/deploy/probe-database.sh
```

La sonde interroge en HTTPS `GET /api/v1/ready`, qui exécute `SELECT 1` avec le rôle applicatif restreint
`mf_app` : elle n'utilise ni le socket Docker ni identifiant SQL, et n'affiche aucun secret. Codes de sortie :
`0` préparation OK (HTTP 200), `2` base indisponible ou sonde injoignable (HTTP 503, autre code, échec de
transport), `3` URL HTTPS absente ou invalide, ou `curl` manquant. La réponse de `/ready` ne contient que
`{"status": "ok"}` ou `{"status": "unavailable"}`. Depuis le Lot 20, l'établissement de connexion de l'API est
borné à 5 s : `/ready` répond 503 avant la limite de 12 s de la sonde même quand PostgreSQL ne répond plus.
Chaque échec de `/ready` écrit dans les journaux JSON de l'API l'événement `readiness_failed`, avec le seul
type d'erreur (`error_type`) pour corréler la sonde et la cause sans exposer hôte, base ni rôle. Une requête
métier qui ne peut pas obtenir de connexion (pool saturé, base injoignable) répond `503 SERVICE_BUSY` avec
`Retry-After: 2` (décision D-DEL-09).

Cette sonde ne vérifie pas la fraîcheur de la sauvegarde, les migrations, ni la performance sous charge. Pour
l'alerte de disponibilité, corréler avec la sonde externe `/health` : `/health` OK + `/ready` KO doit être traité
comme un incident critique de base, tandis que `/health` KO oriente vers le réseau, le proxy ou le processus API.
Comportements en dépendance dégradée, délais bornés, seuils proposés et diagnostic :
`docs/ops/RUNBOOK_RESILIENCE.md`.

## Fraîcheur des sauvegardes locales PostgreSQL

```bash
MF_BACKUP_MAX_AGE_HOURS=26 bash infra/deploy/probe-backup-freshness.sh
```

La sonde est en lecture seule : elle recherche les fichiers locaux non vides `backups/minefleet-*.dump` et contrôle l'horodatage de modification du plus récent. Valeur par défaut : 26 heures pour des sauvegardes quotidiennes, à adapter à l'ordonnancement. Codes de sortie : `0` fraîcheur conforme, `2` aucune archive valide ou archive trop ancienne, `3` erreur de configuration ou d'horloge.

**Limites :** un fichier récent peut être corrompu. La fraîcheur locale ne prouve ni copie hors site, ni déchiffrement, ni restauration. Exécuter périodiquement `verify-restore.sh` sur une machine de confiance et ajouter la supervision du transfert distant ; créer une alerte si la sonde retourne un code non nul. Ne jamais consigner le contenu des archives.

## Tâches planifiées (digest HSE, échéances préventives)

```bash
MF_SCHEDULED_UNITS="minefleet-hse-digest minefleet-preventive-evaluate minefleet-gps-signal-sweep:1" \
  MF_SCHEDULED_MAX_AGE_HOURS=26 \
  bash infra/deploy/probe-scheduled-jobs.sh
```

Lecture seule, via `systemctl show` et `systemctl is-failed` : pour chaque service lancé par un timer, `2` (critique)
si le service est en échec, si sa dernière exécution n'a pas réussi ou si elle date de plus de
`MF_SCHEDULED_MAX_AGE_HOURS` (ou du délai propre à l'unité, `unité:heures`, par exemple 1 h pour le balayage GPS) ; `3` (indéterminé) s'il n'est pas installé ou n'a jamais tourné. Sans cette sonde, un
échec nocturne passait inaperçu. Lister dans `MF_SCHEDULED_UNITS` seulement les timers réellement activés sur le
serveur (`monitor.env`).

## Vue consolidée des contrôles P0

Depuis l'hôte de déploiement, lancer :

```bash
MINEFLEET_BASE_URL=https://minefleet.example.org bash infra/deploy/probe-all.sh
```

Le script `probe-all.sh` exécute quatre contrôles **en lecture seule** : PostgreSQL (via `/ready`), fraîcheur des sauvegardes locales, tâches planifiées et disponibilité HTTPS externe. Il fournit une ligne de statut par contrôle sans relayer les détails internes ou les secrets. Retour `0` si tous les contrôles sont verts, `2` si au moins un est critique, et `3` en cas de configuration manquante ou contrôle indéterminé. L'absence d'URL HTTPS est volontairement classée UNKNOWN, pas OK.

Cette consolidation ne configure ni planification ni notifications. Pour une exploitation pilote, intégrer le script au système de supervision (exécution avec identité technique à privilèges restreints), déclencher une alerte après plusieurs échecs consécutifs, et tester le canal d'escalade. L'accès au socket Docker reste hautement privilégié ; ne pas exposer ce script par une API web.

## Détection des incidents récurrents

`infra/deploy/alert-state.py` exécute la sonde consolidée, conserve un compteur dans un fichier local (mode 0600) et produit les transitions `PENDING`, `ALERT`, `ALERT_ACTIVE`, `RECOVERED`, `OK`. Trois échecs consécutifs sont nécessaires par défaut avant une nouvelle alerte ; une réussite confirme le rétablissement. Une exécution concurrente est sérialisée par verrou de fichier.

```bash
MINEFLEET_BASE_URL=https://minefleet.example.org \
python3 infra/deploy/alert-state.py \
  --state-file /var/lib/minefleet-monitor/health-state.json --threshold 3
```

**Ce programme n'envoie aucune notification** : l'intégrer à un superviseur qui relève les événements `ALERT` et `RECOVERED` (sans afficher de secrets). L'exploitant doit installer le cron/systemd timer, configurer un canal d'alerte et tester un incident fictif. Ne pas placer le fichier d'état dans un répertoire accessible publiquement. Une instance dédiée de supervision est préférable pour éviter une panne commune avec l'application.

## Envoi d'une notification SMTP (adaptateur)

Le programme `infra/deploy/notify-alert-smtp.py` envoie un événement explicite `ALERT` ou `RECOVERED` avec SMTP STARTTLS. Il exige les variables `MF_ALERT_SMTP_HOST`, `MF_ALERT_SMTP_USERNAME`, `MF_ALERT_SMTP_PASSWORD`, `MF_ALERT_EMAIL_FROM`, `MF_ALERT_EMAIL_TO`, `MF_ALERT_INSTANCE` (et éventuellement `MF_ALERT_SMTP_PORT`, 587 par défaut). Conserver les identifiants hors du dépôt dans un gestionnaire de secrets ; privilégier une identité technique dédiée.

```bash
python3 infra/deploy/notify-alert-smtp.py ALERT
python3 infra/deploy/notify-alert-smtp.py RECOVERED
```

L'adaptateur ne transmet que des messages génériques et n'insère pas les diagnostics des sondes. Il ne fournit **ni ordonnanceur, ni couplage automatique avec alert-state.py, ni file de livraison persistante**. Une connexion SMTP acceptée ne garantit pas la réception. Avant tout pilote, installer un superviseur qui invoque l'adaptateur uniquement sur transition, gère les tentatives de livraison échouées sans perdre les alertes, et teste les destinataires et le rétablissement. Les variables d'environnement ne doivent pas être enregistrées dans les logs.

## Exécution intégrée avec reprise des notifications

`run-alert-monitor.py` relie `alert-state.py` à l'adaptateur SMTP et conserve les événements à envoyer dans une file JSON, sous verrou exclusif. Une panne SMTP conserve l'événement pour une prochaine exécution, et les événements sont délivrés dans l'ordre. Exemple pour une exécution périodique par systemd timer :

```bash
MINEFLEET_BASE_URL=https://minefleet.example.org \
python3 infra/deploy/run-alert-monitor.py \
  --state-dir /var/lib/minefleet-monitor --threshold 3
```

Les variables `MF_ALERT_SMTP_*` et `MF_ALERT_EMAIL_*` sont nécessaires pour envoyer des emails. Le répertoire d'état doit être réservé au compte technique de supervision (droits `0700`) ; les fichiers sont créés avec les droits `0600`. **Ne jamais exécuter deux ordonnanceurs différents sur le même état**. Tester une panne simulée et la reprise SMTP en staging avant d'activer les notifications opérationnelles.

La livraison est *au moins une fois* : une interruption après acceptation SMTP et avant la suppression de la file peut provoquer un doublon. Une interruption entre l'enregistrement d'une transition et sa mise en file peut aussi nécessiter une réconciliation manuelle des événements. Il n'y a pas encore de supervision externe, de preuves de réception effective des emails, ni de mécanisme automatique de résorption des erreurs persistantes.

## Journal d'alertes atomique (PR suivante à #207)

Une transition `ALERT` ou `RECOVERED` est désormais enregistrée **dans le même fichier d'état que la liste `pending_notifications`**, sous un même verrou et avant d'afficher l'événement. L'orchestrateur utilise directement cette liste pour l'envoi et n'a plus besoin d'un second enregistrement du message : une interruption entre les deux opérations ne peut donc plus faire disparaître l'alerte.

**Migration :** avant d'activer cette version sur un serveur où `pending-notifications.json` existe, arrêter le service de monitoring, sauvegarder les deux fichiers d'état et examiner les notifications encore présentes dans l'ancienne file. Les transférer ou les traiter manuellement avant de démarrer le nouveau script. Ne pas supprimer automatiquement une file contenant des messages non traités.

Le risque de doublon après acceptation SMTP demeure. L'écriture d'un fichier JSON en place reste vulnérable à une coupure système au milieu d'une écriture ; des tests de résistance sur la durabilité et une stratégie de récupération de fichier corrompu restent nécessaires.

## Écritures atomiques de l'état du monitoring

Le stockage des transitions d'alerte et de leur file SMTP utilise désormais une écriture dans un fichier temporaire du même répertoire, suivie de `fsync`, `os.replace` et `fsync` du répertoire. Les verrous sont placés dans un fichier `health-state.json.lock` stable et partagé par le producteur et le consommateur. Une corruption existante entraîne un échec explicite plutôt qu'une remise à zéro silencieuse de l'historique.

Le répertoire de monitoring doit être local, privé et accessible uniquement au compte technique. NFS et autres systèmes de fichiers dont les garanties de verrouillage et de synchronisation sont incertaines ne sont pas recommandés. Le risque de notifications en double après une acceptation SMTP suivie d'une interruption demeure.


## Validation automatique du mécanisme d'alerte

Le job CI `ops-monitoring` exécute sans réseau ni secret les tests `tests/test_ops_*.py`. Il vérifie notamment le seuil de trois échecs, l'unicité des transitions `ALERT`/`RECOVERED`, la persistance atomique de la file, le refus des états corrompus et des liens symboliques, STARTTLS avant authentification, puis la conservation et le rejeu ordonné d'une notification après une panne SMTP simulée.

Cette preuve est strictement logicielle. Elle ne prouve ni l'installation du timer sur un VPS, ni l'indisponibilité réelle de PostgreSQL, ni la réception d'un message par les destinataires, ni l'acquittement et l'escalade par une personne d'astreinte. Le scénario `OBS-01` reste à exécuter et chronométrer sur staging isolé.

## Sondes d'observabilité P9-28 (coupées par défaut)

Disque, passerelle IA, âge des dernières positions GPS et du journal d'ingestion par société, normalisation
P9-06 (« non planifiée » sans alerte), partitions d'audit et état de la base. Le détail, les seuils de travail
et la mise en service, à faire avec l'accord du propriétaire, sont dans
[ops/OBSERVABILITE_SONDES.md](ops/OBSERVABILITE_SONDES.md). Sans `MF_OBS_CHECKS`, `probe-all.sh` se comporte
exactement comme avant.
