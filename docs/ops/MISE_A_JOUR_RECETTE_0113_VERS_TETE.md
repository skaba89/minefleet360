# Mise à jour de la recette : schéma 0113 vers la tête (préparation, NON exécutée)

Chantier FINAL99 P11-23. Document de préparation : **rien n'a été exécuté sur la recette**. La recette OVH
porte `3965c691` (images signées, tête Alembic **0113**) depuis le 18-12. La mise à jour vers la tête du dépôt
se fait uniquement avec l'accord écrit du propriétaire, par la procédure existante (§3).

La recette n'a pas été lue pour ce document : le script d'audit en lecture seule
(`audit-staging-readonly.sh`) exige le `.env.prod` de la recette, que ce lot ne possède pas. Les volumes de la
recette ci-dessous sont ceux **documentés** (remise à zéro du 25-11 et jeu `demo seed --profile small`), pas
une mesure du jour.

## 1. Migrations à appliquer

Tête au moment de la rédaction : **0118** (P11-23), rattachée à **0117** (P11-12, #1070, sur `main` depuis
`fe27b11a`). Une seule tête Alembic.

Toutes les migrations s'exécutent par le conteneur `migrate` sous `mf_owner`, **une transaction par
migration**, `lock_timeout = 10s` (`backend/alembic/env.py`) : une migration qui n'obtient pas un verrou en
10 s échoue et est annulée en entier, sans état intermédiaire ; les migrations déjà validées restent
appliquées.

| Rév. | Lot | Ce qu'elle fait | Verrous pris sur des tables existantes | Durée mesurée (§2) | Downgrade | Risque |
|---|---|---|---|---|---|---|
| 0114 | P9-08 qualité | `data_quality_result` : contrainte de domaine élargie (`FUEL`), colonne `parameters jsonb` nullable + contrainte ; 3 tables nouvelles (seuils, anomalies, événements) sous RLS forcée, ajout seul | `ACCESS EXCLUSIVE` sur `data_quality_result` (ajout de contraintes CHECK : parcours de la table pour validation ; colonne sans défaut : catalogue seul) | voir §2 | **destructif** (`guard_destructive`) : supprime seuils, anomalies, historique et les résultats des contrôles ajoutés ; **refusé en recette** (`MF_ENV=staging`) | faible : table de résultats petite ; blocage des écritures de contrôles qualité pendant la migration |
| 0115 | P9-06 normalisation | 3 tables nouvelles (`normalization_watermark`, `gps_position_normalized`, `weighing_ticket_normalized`), fonction `app.normalization_reconciliation` ; **index** `ix_fgp_received` sur `fleet_gps_position`, `ix_wt_recorded` sur `weighing_ticket`, `ix_wtd_decided` sur `weighing_ticket_decision` (sans `CONCURRENTLY`) | `SHARE` sur `fleet_gps_position`, `weighing_ticket`, `weighing_ticket_decision` pendant la construction des index (lectures permises, **insertions GPS et pesées bloquées**) ; `SHARE ROW EXCLUSIVE` sur `fleet_gps_position` pour la clé étrangère de la table normalisée (vide) | voir §2 | **destructif** (données dérivées, recalculables) : **refusé en recette** | **le plus élevé** : la durée de blocage des insertions GPS croît avec le volume de positions ; un traceur qui envoie pendant la construction reçoit une erreur ou attend (`lock_timeout` côté API) et doit renvoyer |
| 0116 | P9-07 data marts | 6 vues `security_invoker` et une fonction `SECURITY INVOKER` ; aucune table, aucune donnée copiée | `ACCESS SHARE` seulement (dépendances des vues) | voir §2 | **non destructif**, permis en recette (aucune donnée) | très faible |
| 0117 | P11-12 conservation | purges de conservation GPS tracées et approuvées : `app.purge_gps_positions` remplacée (audit `gps.retention.purge`, référence d'approbation exigée pour une exécution réelle, exceptions alertes et incidents ouverts), nouvelle `app.purge_gps_quarantined_positions`, `app.retention_approval_ref()` ; 3 politiques `TO mf_owner` (`gps_alert`, `hse_incident` en lecture, `audit_event` en insertion bornée). Aucune donnée modifiée par la migration | `ACCESS EXCLUSIVE` bref (création de politique, catalogue seul) sur `gps_alert`, `hse_incident`, `audit_event` (table partitionnée) | voir §2 | `guard_destructive` : **refusé en recette** (bien qu'aucune donnée ne soit supprimée, il rétablit l'ancienne purge sans trace) | faible pour la migration. **Compatibilité** : l'image de retour `3965c691` appelle la même signature `app.purge_gps_positions(timestamptz, boolean)` ; après 0117, une purge **réelle** lancée par l'ancienne commande `minefleet purge-gps` est refusée (MF003, référence d'approbation absente). Aucune purge n'est planifiée par le dépôt ; une simulation (`p_dry_run`) reste permise |
| 0118 | P11-23 supervision | schéma `monitor`, fonction `monitor.snapshot()` (`SECURITY DEFINER`, lecture seule), 4 politiques `SELECT` réservées à `mf_owner` ; `EXECUTE` accordé à `mf_monitor` **seulement si le rôle existe** (il n'existe pas sur la recette : rien n'est accordé, la migration n'échoue pas) | `ACCESS EXCLUSIVE` bref (création de politique, catalogue seul) sur `tenant`, `fleet_gps_position`, `ingestion_journal`, `normalization_watermark` | voir §2 | **non destructif**, permis en recette | faible : verrous de catalogue ; une longue requête en cours sur ces tables fait attendre la migration (au plus 10 s, puis échec propre) |

**Compatibilité avec l'image de retour arrière** (`3965c691`, tête 0113) : toutes ces migrations sont
**additives** pour l'application 0113 : tables, index, vues, fonctions et politiques nouveaux ; la seule
modification d'une table existante (0114) élargit une contrainte et ajoute une colonne nullable que
l'application 0113 n'écrit pas. Seule réserve : 0117 durcit `app.purge_gps_positions` (purge réelle refusée
sans référence d'approbation), ce qui touche la commande `purge-gps` de l'image de retour, non planifiée. Une API `3965c691` sur un schéma 0118 fonctionne donc comme avant (revue de
code ; **non exercé** : à prouver par le retour arrière de la phase D si le propriétaire le demande). C'est la
stratégie `application-only-forward-schema` de `staging-release.sh` : le schéma n'est jamais rétrogradé par
le script.

## 2. Durées mesurées sur une base jetable

Mesuré le 18-12 sur la base jetable du lot (conteneur PostgreSQL 16.4 / PostGIS de développement, VPS
partagé chargé), schéma amené en 0113 puis données fictives : une société de démonstration partielle
(`demo seed --profile small` interrompu : 6 engins, 54 pesées) et des positions GPS recopiées par décalage de
15 jours. La génération complète du profil `small` était trop lente sur le VPS chargé pour ce lot.

Volumes de référence de la recette (documentés, non relus) : **22 348 positions GPS**, 580 pesées, environ
43 000 lignes au total après la remise à zéro du 25-11 (`docs/audit/preuves/staging/RESET_LAB_2026-11-25.md`) ;
sauvegardes locales de 6,4 Mo au 18-12 (`INVENTAIRE_DISQUE_VPS_2026-12-18.md`). Les ajouts depuis (données
fictives du 18-12) sont de quelques lignes.

Temps de bout en bout de `alembic upgrade <rév>` (démarrage de Python et d'Alembic compris, environ 1 s
incompressible) :

| Étape | Volume comparable à la recette : 24 388 positions (13 Mo), base 42 Mo | Volume ×11 : 275 772 positions (143 Mo), base 172 Mo |
|---|---|---|
| upgrade 0113 → 0114 | 1,16 s | 1,17 s |
| upgrade 0114 → 0115 (index GPS) | 1,20 s | 1,61 s |
| upgrade 0115 → 0116 | 1,11 s | 1,15 s |
| upgrade 0116 → 0118 (avant l'arrivée de 0117 ; 0117 mesurée à part, ci-dessous) | 1,15 s | 1,23 s |
| **upgrade 0113 → tête en une passe** | **1,41 s** | **1,79 s** |
| downgrade 0118 → 0116 (même remarque) | 1,22 s | 1,22 s |
| downgrade 0116 → 0115 / 0115 → 0114 / 0114 → 0113 | 1,28 / 1,22 / 1,30 s | 1,30 / 1,35 / 1,21 s |

Lecture : le seul coût qui croît avec le volume est la construction de `ix_fgp_received` (0115), environ
0,4 s pour 250 000 positions supplémentaires sur cette machine. Au volume de la recette, le blocage des
insertions GPS est de l'ordre d'une fraction de seconde ; la durée totale de la migration est dominée par le
démarrage du conteneur `migrate`. Les downgrades ont été exercés **en base de test** seulement (en recette,
0114 et 0115 sont refusés, §3).

0117 (arrivée sur `main` après ces mesures), mesurée sur la base de test du lot (sans le volume GPS, sans
effet ici : la migration ne crée que des politiques et des fonctions) : upgrade 0116 → 0117 **1,11 s**, puis
0117 → 0118 **1,07 s** ; downgrade 0118 → 0117 1,31 s, 0117 → 0116 1,08 s (base de test seulement).

Relevé de supervision (`monitor.snapshot()`, 0118) sur le volume ×11 : 3,5 ms (24 ms au premier appel).

Limites : une seule société, peu de pesées (index 0115 sur `weighing_ticket` non significatif), aucune
charge concurrente simulée pendant la migration, machine différente de la recette (même VPS, autre
conteneur). Valeurs indicatives, **non mesurées sur la recette**.

## 3. Procédure (existante, rien de nouveau)

Prérequis : accord écrit du propriétaire (qui, quand, périmètre) ; images signées de la tête publiées par
`release-images.yml` ; manifeste `release.json` (schéma 2) avec `migration_head` = tête, `rollback.api` et
`rollback.web` = images `3965c691` (tête 0113), `database_strategy = application-only-forward-schema`,
`schema_compatibility_review` = référence à la revue §1 de ce document. La démonstration du 22-12
(`~/minefleet-demo`, candidat `0c144291`) est une instance séparée : **n'y rien toucher**.

1. **Audit avant** (lecture seule) : `bash audit-staging-readonly.sh --live` → 0 échec attendu.
2. **Plan** : `python3 release_manifest.py validate /abs/release.json` puis
   `bash staging-release.sh plan /abs/release.json` → `PLAN OK` (signatures Cosign et SLSA, base saine en
   0113, montages, réseaux, ports et fonds PMTiles).
3. **Sauvegarde hors machine vérifiée** : `bash verify-offsite-backup.sh <objet B2 de la nuit>.dump.gpg
   --api-image <image API 3965c691>` → `OFFSITE_RESTORE_OK` (restauration isolée réussie de la sauvegarde de
   la nuit, preuve que le retour par restauration est possible).
4. **Fenêtre** : de préférence hors émission des traceurs (0115 bloque les insertions GPS pendant la
   construction d'index, §2). Vérifier qu'aucune longue requête ne tourne (`pg_stat_activity`, en lecture).
5. **Application** :
   `MF_STAGING_CHANGE_APPROVAL=apply:<sha de la tête> MINEFLEET_STAGING_URL=https://… \`
   `MF_SMOKE_CREDENTIALS_FILE=/abs/smoke.creds bash staging-release.sh apply /abs/release.json`.
   Le script : contrôle de fumée avant, **sauvegarde** (`backup.sh` puis fraîcheur < 1 h ; envoi au coffre
   B2 par `upload-offsite-backup.sh` quand il est configuré, comme le 16-12), récupération et vérification
   des images de la tête **et** de celles du retour arrière, `migrate` (0114 → tête), contrôle de révision
   (`check_schema_revision` : base = toutes les têtes du code), remplacement de `api` et `web` seuls
   (`--no-deps`, PostgreSQL jamais redémarré), attente de `/ready`, contrôles HTTPS et métier
   (`business-smoke.py`), comparaison de l'exécution (volumes, réseaux, ports, fonds de carte). En cas
   d'échec après migration : **retour arrière applicatif automatique** vers les images `3965c691`, schéma
   laissé à la tête.
6. **Contrôles métier après** : `bash audit-staging-readonly.sh --live` (0 échec, tables sous RLS forcée) ;
   sonde d'isolation croisée (GET seulement, comptes `AUDITOR` fictifs des deux sociétés) → 0 fuite ;
   parcours manuels du propriétaire sur les sociétés fictives (GPS, pesées, qualité des données).
7. **Reçu** : `release-state/current.json` ; consigner horodatages, révisions avant/après, objet B2, sorties
   (sans secret) dans `docs/audit/preuves/staging/RELEASE_STAGING_<date>_<sha>.md`.

### Retour arrière

| Situation | Action |
|---|---|
| Contrôles après application en échec | automatique dans `apply` : images `3965c691`, schéma à la tête (compatible, §1) |
| Problème constaté plus tard | `MF_STAGING_CHANGE_APPROVAL=rollback:<sha de la tête> bash staging-release.sh rollback /abs/release.json` : nouvelle sauvegarde, puis images `3965c691` ; schéma **non** rétrogradé |
| Une migration échoue en cours d'`apply` | la migration fautive est annulée (transaction) ; les précédentes restent ; les images ne sont pas remplacées ; l'API 0113 continue sur un schéma partiellement avancé (additif, compatible) ; corriger puis relancer |
| Le schéma doit revenir à 0113 | **pas de downgrade en recette** : 0114, 0115 et 0117 sont gardées (`guard_destructive`) et refusées hors
local/test/ci. Seule voie : **restauration** de la sauvegarde prise par `apply` (ou de l'objet B2 vérifié à l'étape 3) par la procédure de restauration existante (`docs/ops/RUNBOOK_RESILIENCE.md`, `DR_NOUVEL_HOTE.md`), avec accord ; perte des écritures postérieures à la sauvegarde |

## 4. Après la mise à jour (hors de cette procédure)

- La supervision P11-23 n'est **pas** activée par la mise à jour : le rôle `mf_monitor` n'existe pas sur la
  recette. Son activation suit `OBSERVABILITE_SONDES.md` §4, sur décision séparée.
- La normalisation (0115) et les data marts (0116) restent sans planification ni route : la mise à jour
  n'ajoute aucune tâche planifiée.
