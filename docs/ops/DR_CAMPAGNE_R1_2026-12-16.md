# Campagne R1 de reprise après sinistre — 16 décembre 2026

Rapport rempli selon le modèle `docs/ops/DISASTER_RECOVERY_EVIDENCE.md`, pour le protocole
`docs/ops/PROTOCOLE_RESTAURATION_EXTERNE.md`. Seules des mesures réelles y figurent ; une ligne non mesurée le dit.

## 0. Cibles figées

| Cible | Valeur | Statut |
|---|---|---|
| **RPO** (perte de données maximale) | **24 h** | figée par le propriétaire le 16 décembre 2026 |
| **RTO** (durée de remise en service) | **4 h** | figée par le propriétaire le 16 décembre 2026 |
| Profondeur de reprise | 30 jours au coffre (`MF_OFFSITE_RETENTION_DAYS=30`), 7 points en local (`backup.sh`) | constatée, non signée |

## 1. Pré-campagne

| Prérequis | Constat (16 décembre 2026, UTC) |
|---|---|
| P1 — coffre configuré hors dépôt | `offsite.env` régulier, mode 600, hors dépôt ; distant Backblaze B2, compartiment dédié MineFleet, préfixe `minefleet/staging` |
| P2 — clé récupérable hors hôte, testée sur un autre poste | **prouvé le 16 décembre 2026 (complément).** Chiffrement symétrique (phrase secrète). Le propriétaire a rangé la phrase dans son gestionnaire de mots de passe, hors du VPS. Il a déchiffré sur son propre ordinateur une copie de `minefleet-20261216T094521Z.dump.gpg` tirée du coffre (empreinte du coffre vérifiée avant copie) : empreinte SHA-256 du dump en clair **identique** à l'attendue `9194b56d1006d94a6053a72c3c6c1f151b0fdcced5d77ecdbeb537f954a15014`, qui est aussi celle du dump d'origine sur l'hôte. La phrase n'a jamais transité par la session de l'opérateur |
| P3 — approbation | propriétaire, 16 décembre 2026 : « RPO 24 h et RTO 4 h, lance la campagne » ; périmètre : recette (sociétés fictives), restauration sur instance jetable uniquement |
| P4 — image API du SHA audité | `ghcr.io/skaba89/minefleet360/api@sha256:6d8d6fc178cff28fdff666c10d589c51dab2cce97659f4f5c63d54f32fd8da55` (`0c144291`, tête 0112, signature vérifiée), présente localement |
| P5 — espace disque | 11 Go libres sur 96 Go (89 % occupés) ; archive de 0,9 Mo : suffisant. Occupation élevée du disque partagé à surveiller |

## 2. Identification

| Champ | Valeur |
|---|---|
| Date, opérateur, approbateur | 16 décembre 2026, 09:45 → 09:48 UTC ; opérateur : Claude Code (session FINAL99 phase 7) ; approbateur : le propriétaire |
| Environnement source | recette du VPS OVH partagé (`MF_ENV=staging`, sociétés fictives `fictif-minier` et `fictif-transport`), version `0c144291`, schéma 0112 |
| Objet restauré | `minefleet-20261216T094521Z.dump.gpg` (sauvegarde de l'étape 1) |
| Empreinte SHA-256 | `1321ee9d8e9b6a22459f14b1c5bd241e3d2e1d08080125a3eef790ae572b9692` : identique à l'envoi, dans le fichier publié au coffre et après re-téléchargement |
| Début d'exercice (T0) | 2026-12-16 09:45:21 UTC |

## 3. Exercice nominal — les 14 contrôles

| # | Contrôle | Horodatage / durée (UTC) | Code | Preuve |
|---|---|---|---|---|
| 1 | Sauvegarde (`time backup.sh`) | 09:45:21 → 09:45:25, 3,7 s | 0 | dump de 897 487 octets ; `01-backup.log` |
| 2 | Chiffrement | 09:45:3x | 0 | paquets OpenPGP : clé symétrique S2K itérée-salée (SHA-512), AES-256, contrôle d'intégrité MDC ; `02-04-integrite-chiffrement.log` |
| 3 | Transfert externe | dans l'étape 1 | 0 | `OFFSITE_UPLOAD_OK object=minefleet-20261216T094521Z.dump.gpg` |
| 4 | Intégrité | 09:45:3x | 0 | empreinte annoncée = empreinte publiée au coffre = empreinte recalculée après re-téléchargement |
| 5 | Conservation | 09:45:47 | 0 | 20 objets chiffrés du 30 novembre au 16 décembre ; suppression au-delà de 30 jours par la sauvegarde quotidienne. Règle de cycle de vie du compartiment **non lisible** avec la clé du VPS ; `05-retention.log` |
| 6 | Téléchargement depuis le coffre | 09:46:05.794 → | 0 | `verify-offsite-backup.sh` ; `06-11-restauration.log` |
| 7 | Décryptage | (dans 6 → 11) | 0 | effectué par le script après contrôle de l'empreinte |
| 8 | Restauration isolée | (dans 6 → 11) | 0 | instance PostGIS jetable, réseau isolé, sans volume persistant ; 137 tables |
| 9 | Schéma | 09:46:48 | 0 | `alembic_version` de l'objet du coffre = **0112** = tête attendue de l'image API ; `09-schema.log`. Le script ne contrôle que la présence de la table (écart E3) |
| 10 | RLS | (dans 6 → 11) | 0 | gates de `verify-restore.sh` : propriétaires, droits et RLS par société validés |
| 11 | Démarrage API | → 09:46:28.980 | 0 | API restaurée avec `mf_app`, `/health` et `/ready` en 200 |
| 12 | RPO / RTO | — | — | voir §6 |
| 13 | Alertes | 09:47:15 → 09:47:26 | 0 | sonde de fraîcheur (seuil 1 h) OK ; incident simulé (dossier de sauvegarde vide, seuil 1, état du moniteur à part) : `ALERT` puis `RECOVERED` acceptés par le serveur SMTP et reçus par le propriétaire ; `13-alertes.log` |
| 14 | Procédure de reprise | — | — | §5 |

## 4. Incidents simulés

| Incident | Comportement constaté | Code | Détection |
|---|---|---|---|
| Archive absente du coffre (`minefleet-20991231T000000Z.dump.gpg`) | échec, aucune instance démarrée ; message **brut** (`… .sha256: No such file or directory`) au lieu d'un message clair (écart E4) | 1 | script |
| Archive corrompue (un octet modifié au milieu d'une copie) | empreinte différente (`1541afe1…` au lieu de `1321ee9d…`) : le script refuse avant tout déchiffrement. Déchiffrée hors script, `gpg` signale « message manipulé » et sort en erreur | gpg 2 | contrôle d'empreinte, puis MDC |
| Clé absente (phrase secrète erronée) | `decryption failed: Bad session key`, aucune restauration | 2 | script |

Aucun conteneur ni réseau jetable restant après la campagne (contrôlé).

## 5. Procédure de reprise (réflexe d'incident)

1. **Déclenchement** : alerte `ALERT` du moniteur (`minefleet-monitor`, toutes les 5 min, après 3 échecs), ou
   constat d'un opérateur. L'exploitant décide de restaurer ; aucune restauration automatique.
2. **Choix du point** : dernier objet `minefleet-*.dump.gpg` du coffre
   (`rclone lsf "$MF_OFFSITE_REMOTE" --files-only --include 'minefleet-*.dump.gpg' | sort | tail -1`). Si son empreinte
   est refusée, prendre l'objet précédent.
3. **Essai isolé d'abord** (23 s mesurées) :
   `bash verify-offsite-backup.sh <objet> --api-image <image API de la version en service>`.
   Contrôler la tête Alembic de l'objet (commande de `09-schema.log`) contre celle de l'image.
4. **Remise en service** : sur l'hôte cible, restaurer le dump déchiffré dans une base neuve, puis déployer les
   images signées de la version dont la tête correspond (`staging-release.sh`). **Non exercée ici** : la campagne
   ne remplace jamais la base active.
   Outil et procédure depuis le 18 décembre : `dr-rebuild-host.sh`, `docs/ops/DR_NOUVEL_HOTE.md` (complément ci-dessous).
5. **Responsabilités** : l'opérateur exécute, le propriétaire approuve toute remise en service, et prévient les
   utilisateurs de la perte de données entre la sauvegarde et l'incident.
6. **Après l'incident** : cause, recalage des cibles si besoin, nouvelle campagne.

## 6. Mesures et décision

| Champ | Valeur |
|---|---|
| **RPO mesuré / cible** | 0 s pour l'objet de la campagne (sauvegarde prise à T0, comme le prévoit l'étape 1). **Pire cas structurel : environ 24 h** (sauvegarde quotidienne à 02:17 UTC, plus les sauvegardes de mise à jour) / cible 24 h : **tenu, sans marge**. Exercice préliminaire du matin : objet de 5 h 07 |
| **RTO mesuré / cible** | **23,2 s** (téléchargement → API prête, étapes 6 → 11) / cible 4 h : **tenu** pour la restauration sur instance isolée. La remise en service sur un nouvel hôte (étape 4 du §5) n'est pas mesurée |
| Gates RLS et schéma | RLS : OK. Schéma : 0112 = tête attendue (contrôle manuel, écart E3) |
| Alertes | `ALERT` et `RECOVERED` de l'incident simulé acceptés par le serveur SMTP **et reçus par le propriétaire** (confirmé le 16 décembre 2026) : chaîne surveillance → SMTP → destinataire prouvée sur incident simulé |
| **Écarts** | **E1 (levé le 16 décembre)** : P2 prouvé, voir §1. **E2 (corrigé le 16 décembre, 10:39 UTC, accord du propriétaire)** : seuil de fraîcheur du moniteur de la recette abaissé de 26 h à 25 h (`MF_BACKUP_MAX_AGE_HOURS=25` dans `/etc/minefleet/monitor.env`, copie de l'ancien fichier conservée) ; passage suivant du moniteur sain. Avec le seuil de 3 échecs à 5 min d'intervalle, une sauvegarde quotidienne manquée est signalée environ 25 h 10 après la précédente. **E3 (corrigé le 17 décembre)** : `verify-restore.sh` compare la tête Alembic restaurée à la tête attendue (`MF_RESTORE_EXPECTED_ALEMBIC_HEAD`, sinon le label `com.minefleet.alembic-head` de l'image API passée en `--api-image`) et refuse un écart ou plusieurs têtes. **E4 (corrigé le 17 décembre)** : `verify-offsite-backup.sh` cherche l'objet et son empreinte dans le coffre avant tout téléchargement et donne un message clair (code 1) s'ils sont absents ou si le coffre ne peut pas être listé. **E5** : règle de cycle de vie du compartiment non lisible avec la clé du VPS |
| **Décision** | **Preuve R1 acquise le 16 décembre 2026**, après la levée de E1. Périmètre exact : recette (sociétés fictives) du VPS partagé, coffre Backblaze B2, restauration sur instance isolée jetable ; RTO mesuré 23,2 s et RPO structurel d'environ 24 h, pour des cibles de 4 h et 24 h. **Hors périmètre** : la remise en service sur un nouvel hôte (§5, étape 4), la production et les données réelles d'un client. Écarts restants : E3, E4 et E5 |

## Journaux

Conservés hors dépôt sur l'hôte, `~/minefleet-release/preuves/campagne-r1-20261216/`, sans secret (contrôlé) :

| Fichier | SHA-256 |
|---|---|
| `01-backup.log` | `d07f2c1838ad4482d3eb6f0ec44c852b8076523b5576f2801371c263cdef17c2` |
| `02-04-integrite-chiffrement.log` | `5b65126f1fb758b97cd6286dbb7afd7a22d26d3934cbe62b5926563c9403c0a9` |
| `05-retention.log` | `af9a16071f0a2c8043c27dcd56142b8f0e2a1d1fb74afadeb2c234c7d1a7df0a` |
| `06-11-restauration.log` | `26e81382de34d3fedbb4e1f722bb8f4a5c99f88797a796c1a12bf63ceba6ae02` |
| `09-schema.log` | `2177a8efa112392045dd99c019fe0130628a0a472c5e9f68776166ea94e80253` |
| `13-alertes.log` | `888d4258c137d01916e01a21874be7dae3ce3a059717f42dde5249797bd05909` |
| `incidents.log` | `263fa39b26dcc32c2d843c08f493de05cfca26d8aaf36d0f1290539741a647e6` |

## Complément du 17 décembre 2026 — écarts E3 et E4 corrigés

Exécuté sur l'hôte réel, scripts de la branche `feature/final99-p8-22-restore-checks`, configuration du coffre de la recette :

| Heure UTC | Cas | Résultat |
|---|---|---|
| 07:10:51 | objet absent du vrai coffre B2 | `FAIL: backup object … was not found in the off-site vault`, code 1, aucune restauration |
| 07:10:52 | objet du 16 décembre + image `0c144291` (label 0112) | `PASS: restored Alembic head 0112 matches the expected head`, RLS validée, API prête ; 26 s |
| 07:11:18 | dump local du 16 décembre, tête attendue forcée à `0000` | `FAIL: restored Alembic head 0112 does not match the expected head 0000`, code 1 |

Aucun conteneur jetable restant. Journal hors dépôt : `~/minefleet-release/preuves/p8-22-e3-e4-*/journal.log` (SHA-256 `66644e99f6415697…`).
La CI rejoue désormais les deux refus (tête inattendue, objet absent) à chaque PR, et l'image de contrôle porte la tête de la révision.
Les scripts déployés sur la recette restent ceux de `0c144291` jusqu'à la prochaine mise à jour autorisée. **E5** (cycle de vie du
compartiment) reste ouvert : il demande une clé B2 autorisée à lire la configuration du compartiment, donc une décision du propriétaire.

## Complément du 18 décembre 2026 — étape 4 (remise en service sur hôte neuf) outillée et exercée en CI (P9-27)

- **Outil** : `infra/deploy/dr-rebuild-host.sh` (procédure : `docs/ops/DR_NOUVEL_HOTE.md`). À partir du dépôt au SHA,
  d'un objet du coffre et de son `.sha256`, de la phrase de déchiffrement et des images API/web, il monte une instance
  complète sous un projet Compose neuf `mfdr-…` (PostGIS neuf, restauration, contrôles RLS et schéma partagés avec
  `verify-restore.sh`, tête Alembic comparée à l'image, API, web, ports `127.0.0.1` seulement), contrôle `/health`,
  `/ready`, la page web et une lecture métier authentifiée, et écrit un rapport chronométré sans secret.
- **Exercice** : job CI `backup-restore`, à chaque PR, sur l'exécuteur GitHub (machine vierge distincte du VPS), avec
  une source **fictive** générée dans le job, un coffre **local** rclone et les images construites à la révision.
  Refus rejoués : projet existant, port pris, empreinte altérée, tête Alembic différente.
- **Durées mesurées en CI** (PR #1067, exécution 50308101244 du 18 décembre 2026, 14:05 → 14:07 UTC, tête 0116) :

  | Étape de `dr-rebuild-host.sh` | Durée |
  |---|---|
  | préconditions (projet, volumes, ports, empreinte) | 0,15 s |
  | images (présence, révision, tête attendue) | 0,10 s |
  | déchiffrement | 0,11 s |
  | configuration (secrets neufs) | 0,10 s |
  | base PostGIS neuve | 3,16 s |
  | restauration `pg_restore` (dump fictif de 0,95 Mo) | 1,68 s |
  | contrôles tables, tête Alembic, RLS, empreinte de contenu (142 tables) | 0,50 s |
  | démarrage API et web | 5,30 s |
  | `/health` et `/ready` | 4,09 s |
  | page web et script versionné | 0,07 s |
  | lecture métier authentifiée (`/me`, `/sites`, `/vehicles`) | 0,36 s |
  | **total de la remise en service** | **15,6 s** |

  Autour : source fictive 11 s, chiffrement et coffre local < 1 s, image web 24 s. Job `backup-restore` complet :
  2 min 11 s (environ 1 min 20 avant ce lot) pour un délai de 15 min. Images construites dans le job, déjà présentes :
  aucun téléchargement compté. Un essai jetable sur le VPS (projets `mfdr-essai-p927*`, source fictive, images
  locales de `3965c691`, tête 0113, supprimés ensuite) a donné 27 s et les mêmes quatre refus.
- **Non exercé** : aucune exécution sur le VPS contre la recette, la démo ou le coffre B2 réel ; aucune donnée de
  la recette restaurée ; pas de second hôte physique ; DNS, TLS, proxy et bascule du trafic restent manuels.
  La décision R1 (§6) est inchangée : la remise en service sur un hôte réel du propriétaire reste **à mesurer**.
