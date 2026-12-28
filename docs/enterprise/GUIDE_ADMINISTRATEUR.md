# Guide administrateur — MineFleet 360

Rédigé le 19 décembre 2026 (lot FINAL99 P12-20), sur la base `main@02f6dbc8`. Ce guide rassemble les tâches
d'administration et **renvoie aux procédures existantes** sans les recopier. Il ne vaut pas autorisation
d'intervenir : toute action sur un serveur (recette, démonstration, production) exige l'accord préalable du
propriétaire ([CLAUDE.md](../../CLAUDE.md), [ROTATION_SECRETS.md](../ops/ROTATION_SECRETS.md)).

Deux niveaux d'administration coexistent ([ROLE_PAGE_ACTION_MATRIX.md §1](../qa/ROLE_PAGE_ACTION_MATRIX.md)) :

| Niveau | Rôle | Périmètre |
|---|---|---|
| Plateforme (exploitant) | `PLATFORM_ADMIN` | sociétés clientes, plans, abonnements, facturation interne, vue support, état des services. **Aucun accès aux données métier** ([MATRICE_RBAC.md §1.1, point 8](../MATRICE_RBAC.md)) |
| Société (client) | `TENANT_ADMIN` | sites, utilisateurs, rôles, référentiels, traceurs, IoT, export de réversibilité |

## 1. Création d'une société cliente

1. **Premier compte plateforme** (une seule fois par installation) : `minefleet create-platform-admin`, avec un
   mot de passe saisi de façon interactive ([DEPLOIEMENT_OVH.md §4, étape 7](../DEPLOIEMENT_OVH.md)).
2. **Création de la société** : écran « Nouvelle société » (`/plateforme/nouvelle-societe`, permission
   `organization.tenant.create`). Champs : code unique (minuscules, chiffres et tirets, 3 à 32 caractères),
   raison sociale, nom affiché, fuseau horaire, e-mail et nom du premier administrateur
   (`frontend/src/pages/PlatformPages.tsx`). La même transaction auditée crée la société, invite le premier
   `TENANT_ADMIN` et copie les catégories de véhicules et de permis du référentiel
   ([MATRICE_RBAC.md §2.1, note 1](../MATRICE_RBAC.md)).
3. **Activation** : le premier administrateur reçoit un lien d'activation par e-mail. L'adresse
   `MF_PUBLIC_WEB_URL` et un envoi d'e-mails réel (SMTP) doivent être configurés ; la capture locale des e-mails
   est refusée en production ([DEPLOIEMENT_OVH.md §5](../DEPLOIEMENT_OVH.md)).
4. **Abonnement** : la plateforme active un essai ou un abonnement (`/plateforme/abonnements`). Les limites du
   plan (utilisateurs, sites, véhicules, traceurs) sont appliquées au provisionnement, y compris en cas de
   requêtes simultanées ([LIVRAISON_SAAS_PLANS.md](../LIVRAISON_SAAS_PLANS.md),
   [LIVRAISON_SAAS_QUOTAS.md](../LIVRAISON_SAAS_QUOTAS.md), [LIVRAISON_SAAS_ABONNEMENTS.md](../LIVRAISON_SAAS_ABONNEMENTS.md)).
   **Aucun tarif n'est approuvé** : les montants des plans sont des paramètres non validés
   ([GO_NO_GO.md](../qa/GO_NO_GO.md), conditions avant vente).
5. **Suivi du démarrage** : la société voit sa liste de démarrage (`/demarrage`). Les cinq étapes se cochent
   d'après l'état réel : abonnement actif, au moins deux utilisateurs, un site, un véhicule et un traceur lié
   (`onboarding_checklist` dans `backend/app/organization/service.py`).
6. **Suspension et réactivation** d'une société : `organization.tenant.suspend` (motif obligatoire). Une société
   suspendue ne peut plus se connecter (401).

## 2. Sites, comptes et rôles (`TENANT_ADMIN`)

| Tâche | Écran | Permission | Remarque |
|---|---|---|---|
| Créer, modifier, désactiver un site | `/administration/sites` | `organization.site.*` | désactivation réversible, jamais de suppression |
| Inviter un utilisateur, renvoyer l'invitation | `/administration/utilisateurs` | `identity.user.create` | l'utilisateur active son compte par `/activation` |
| Attribuer ou révoquer un rôle | même écran | `identity.role_assignment.*` | portée `TENANT` (toute la société) ou `SITE` (un site) ; un rôle site seul (`DISPATCHER`, `DRIVER`) exige un site |
| Désactiver un compte, réinitialiser ses identifiants, révoquer ses sessions | même écran | `identity.user.deactivate`, `identity.user.reset_credentials`, `identity.session.revoke_any` | effet dès la requête suivante |
| Lier un compte conducteur à sa fiche (pour le partage GPS) | fiche conducteur | `workforce.driver.link_account` | |
| Documents exigés par catégorie de véhicule | `/administration/documents-exiges` | `fleet.vehicle_category.manage` | |
| Lieux et matières | `/administration/lieux-matieres` | `dispatch.location.manage`, `dispatch.material.manage` | aussi `OPS_MANAGER` |
| Relire le journal d'audit | `/administration/journal` | `audit.event.read` | aussi `AUDITOR` |
| Export de réversibilité (JSON) | — | `organization.tenant.export` | `GET /tenant/export` ([LIVRAISON_SAAS_SUPPORT.md](../LIVRAISON_SAAS_SUPPORT.md)) |

Règles appliquées par le serveur ([MATRICE_RBAC.md §1.1](../MATRICE_RBAC.md)) : un administrateur ne peut pas
modifier ses propres rôles ; le dernier `TENANT_ADMIN` ne peut pas être retiré ; un retrait de rôle prend effet
à la requête suivante. Les conducteurs, permis et habilitations sont gérés par `HR`, pas par `TENANT_ADMIN`.
Ce parcours est rejoué en CI (`e2e/administration.spec.ts`,
[RECETTE_TERRAIN_LOTS_RECENTS.md, scénario 7](../qa/RECETTE_TERRAIN_LOTS_RECENTS.md)).

## 3. Double authentification (MFA)

- **Obligatoire** pour `PLATFORM_ADMIN`, `TENANT_ADMIN`, `DIRECTION`, `OPS_MANAGER`, `HR`, `FINANCE`
  (`mfa_required_roles`, `backend/app/core/config.py`). Mode par défaut `MF_MFA_ENFORCEMENT=enroll` : sans second
  facteur, ces comptes n'accèdent qu'à leur compte jusqu'à l'enrôlement.
- **Enrôlement** par l'utilisateur : « Mon compte · sécurité » (`/mon-compte/securite`), application TOTP,
  codes de récupération.
- **Perte du téléphone** : codes de récupération ; sinon retrait par le `TENANT_ADMIN`
  (`POST /users/{id}/reset-mfa`) ; pour un `PLATFORM_ADMIN`, commande `minefleet reset-platform-mfa --email …`
  sur le serveur ([DEPLOIEMENT_OVH.md §5](../DEPLOIEMENT_OVH.md)).
- **Seul administrateur de la société** qui a perdu téléphone et codes : l'API refuse l'auto-retrait. Après
  vérification de son identité par le support, l'exploitation lance
  `minefleet reset-tenant-admin-mfa --tenant <code> --email … --reference <demande>` (refusée s'il existe un autre
  administrateur actif ; audit dans la société). Recommandation : **deux administrateurs par société**.
- **Clé de chiffrement des seconds facteurs** (`MF_MFA_ENCRYPTION_KEY`) : à sauvegarder hors du serveur. Sa perte
  rend tous les seconds facteurs invérifiables. Rotation : [ROTATION_SECRETS.md](../ops/ROTATION_SECRETS.md).
- **Non qualifié** : l'enrôlement avec de vrais téléphones reste à valider en recette
  ([DEPLOIEMENT_OVH.md §5](../DEPLOIEMENT_OVH.md)).

## 4. Traceurs GPS et équipements IoT : statut de qualification réel

| Élément | Ce qui existe | Statut de qualification | Source |
|---|---|---|---|
| Traceur GPS | Clé d'appareil propre à chaque traceur, révocable (`/vehicles/{id}/gps/tracker`, `fleet.gps.manage`) ; entrée `POST /api/v1/gps/telemetry`, format `minefleet-json-v1` avec protection contre le rejeu | **Aucun modèle certifié.** Teltonika, Queclink et les autres fabricants ne sont ni intégrés ni annoncés compatibles. Aucun décodeur n'est écrit sans la spécification écrite du fournisseur | [GPS_FOURNISSEUR_CAHIER.md](../GPS_FOURNISSEUR_CAHIER.md), [GPS_INGESTION_BOUNDARY.md](../GPS_INGESTION_BOUNDARY.md) |
| Essai physique GPS et capteurs de pneus (TPMS) | protocole publié | **NOT_RUN** | [P09_DEVICE_ACCEPTANCE.md](../ops/P09_DEVICE_ACCEPTANCE.md), [PROTOCOLE_ESSAI_GPS_PHYSIQUE.md](../qa/PROTOCOLE_ESSAI_GPS_PHYSIQUE.md) |
| Passerelles et capteurs IoT (pneus) | registre (`/iot`) : fabricants, passerelles, capteurs, associations aux roues, identifiants de passerelle ; activation par société via `minefleet iot-entitlement --tenant-id … --enable --reason … [--apply]` (`backend/app/cli.py`) | ingestion HTTP **désactivée par défaut, testée uniquement avec des équipements fictifs**, sans qualification matérielle | [IOT_HTTP_INGESTION.md](../ops/IOT_HTTP_INGESTION.md), [INDUSTRIAL_IOT_WHEEL_SAFETY_ADR.md](../INDUSTRIAL_IOT_WHEEL_SAFETY_ADR.md) |
| Partage GPS par téléphone | partage volontaire depuis le navigateur (`/mon-suivi`) | pas de suivi en arrière-plan ; Android physique non qualifié | [GPS_ANDROID_PHYSICAL_QUALIFICATION.md](../qa/GPS_ANDROID_PHYSICAL_QUALIFICATION.md) |
| Conservation des positions | `minefleet purge-gps` : simulation par défaut ; purge réelle seulement avec `--days` et `--approval`, auditée | 180 jours = **valeur de travail de simulation**, durée à faire valider par un juriste | [LIVRAISON_GPS_AVANCE.md](../LIVRAISON_GPS_AVANCE.md) |

Ne présentez jamais le simulateur GPS de la démonstration comme un traceur réel.

## 5. Sauvegardes et restauration

Procédures de référence (ne pas les dupliquer) :

| Sujet | Procédure | Outil |
|---|---|---|
| Sauvegarde quotidienne et copie chiffrée hors serveur | [DEPLOIEMENT_OVH.md §8](../DEPLOIEMENT_OVH.md) | `infra/deploy/backup.sh`, `upload-offsite-backup.sh` |
| Vérification d'une sauvegarde du coffre sur une instance isolée | [PROTOCOLE_RESTAURATION_EXTERNE.md](../ops/PROTOCOLE_RESTAURATION_EXTERNE.md), [RESTORE_VERIFICATION.md](../RESTORE_VERIFICATION.md) | `verify-offsite-backup.sh`, `verify-restore.sh` (jamais contre la base active) |
| Remise en service sur un hôte neuf | [DR_NOUVEL_HOTE.md](../ops/DR_NOUVEL_HOTE.md) | `infra/deploy/dr-rebuild-host.sh` |
| Campagne de reprise et objectifs | [DR_CAMPAGNE_R1_2026-12-16.md](../ops/DR_CAMPAGNE_R1_2026-12-16.md), [DISASTER_RECOVERY_EVIDENCE.md](../ops/DISASTER_RECOVERY_EVIDENCE.md) | — |

Objectifs adoptés par le propriétaire le 16 décembre 2026 : **RPO 24 h, RTO 4 h**
([DR_CAMPAGNE_R1_2026-12-16.md](../ops/DR_CAMPAGNE_R1_2026-12-16.md)). Mesures disponibles et leurs limites :
[ONBOARDING_ET_SUPPORT.md §5](ONBOARDING_ET_SUPPORT.md). La phrase de chiffrement du coffre doit être conservée
hors du serveur : sans elle, les copies sont illisibles ([DEPLOIEMENT_OVH.md §8](../DEPLOIEMENT_OVH.md)).

## 6. Supervision

- **Sondes** : `/api/v1/health` (processus API) et `/api/v1/ready` (base, avec le rôle restreint `mf_app`) ;
  scripts `probe-health.sh`, `probe-database.sh`, `probe-backup-freshness.sh`, `probe-scheduled-jobs.sh`,
  `probe-all.sh` ([MONITORING_HEALTH.md](../MONITORING_HEALTH.md), [RUNBOOK_RESILIENCE.md](../ops/RUNBOOK_RESILIENCE.md)).
- **Alertes** : 3 échecs consécutifs déclenchent `ALERT`, le retour à la normale `RECOVERED`, notification SMTP
  (`run-alert-monitor.py`, unités systemd modèles : [STAGING_MONITOR_SYSTEMD.md](../STAGING_MONITOR_SYSTEMD.md)).
  Alertes reçues par le propriétaire sur un incident simulé en recette le 16 décembre 2026
  ([qualification P9-30 §2](../audit/QUALIFICATION_FINAL99_P9-30_2026-12-18.md)).
- **Sondes d'observabilité** (disque, données GPS, ingestion, partitions d'audit) : code livré, **rien n'est
  activé** ([OBSERVABILITE_SONDES.md](../ops/OBSERVABILITE_SONDES.md)).
- **Écran plateforme** « État des services » (`/plateforme/etat`) : reprend `/health` et `/ready` toutes les
  30 s. Il ne remplace ni les alertes ni les mesures de performance.
- **Non mesuré** : aucun seuil de latence GPS (p95/p99) signé, aucun test de charge sur la recette
  ([GO_NO_GO.md](../qa/GO_NO_GO.md), [qualification P9-30 §3](../audit/QUALIFICATION_FINAL99_P9-30_2026-12-18.md)).

## 7. Mises à jour

- **Chemin outillé : recette uniquement.** `infra/deploy/staging-release.sh plan | apply | rollback` n'accepte que
  des images signées (Cosign et provenance SLSA) désignées par leur empreinte. Le script refuse tout manifeste
  qui n'est pas `staging` ([STAGING_RELEASE_ROLLBACK.md](../STAGING_RELEASE_ROLLBACK.md)).
- **Séquence** suivie lors de la dernière mise à jour de la recette (19 décembre 2026, `3965c691` → `11fff2b4`) :
  audit en lecture seule, `plan`, vérification d'une sauvegarde du coffre, `apply` (smoke métier, sauvegarde,
  migrations, remplacement de l'API et du web seuls, smoke), nouvel audit, sondes d'isolation
  ([RELEASE_STAGING_2026-12-19_11fff2b4.md](../audit/preuves/staging/RELEASE_STAGING_2026-12-19_11fff2b4.md),
  [MISE_A_JOUR_RECETTE_0113_VERS_TETE.md](../ops/MISE_A_JOUR_RECETTE_0113_VERS_TETE.md)).
- **Migrations** : à revoir avant chaque mise à jour (verrous, durée, compatibilité avec l'image de retour
  arrière), comme dans [MISE_A_JOUR_RECETTE_0113_VERS_TETE.md §1](../ops/MISE_A_JOUR_RECETTE_0113_VERS_TETE.md).
- **Appareils hors ligne** : ne jamais livrer une version dont la base locale IndexedDB est plus ancienne que celle
  déjà ouverte sur les appareils ([OFFLINE_FIELD_ACCEPTANCE.md, lot 15](../OFFLINE_FIELD_ACCEPTANCE.md)).
- **SBOM signé (phase 13)** : chaque image publiée depuis `main` porte une attestation SBOM SPDX signée sans clé
  et vérifiée à la publication ([#1114](https://github.com/skaba89/minefleet360/pull/1114)). Le script de mise à
  jour la contrôle : `MF_SIGNED_SBOM=warn` (défaut) la signale si elle manque, `MF_SIGNED_SBOM=require` refuse la
  mise à jour avant toute modification ; le retour arrière ne bloque jamais sur ce point
  ([#1116](https://github.com/skaba89/minefleet360/pull/1116)). Passer la recette en `require` une fois installée
  une image postérieure au 21-12-2026 (la recette `11fff2b4` n'en a pas).
- **Production** : aucun script de mise à jour de production n'existe à ce jour. C'est un point à outiller et à
  faire approuver avant tout client réel.

## 8. Retour arrière

- **Applicatif** : `staging-release.sh rollback` remet l'API et le web sur les images précédentes. Le schéma reste
  à la révision migrée (`application-only-forward-schema`) : aucun `alembic downgrade` n'est exécuté
  ([STAGING_RELEASE_ROLLBACK.md](../STAGING_RELEASE_ROLLBACK.md), [DEPLOIEMENT_OVH.md §6](../DEPLOIEMENT_OVH.md)).
  Le retour arrière n'a pas été exercé lors de la mise à jour du 19 décembre, faute de besoin
  ([RELEASE_STAGING_2026-12-19_11fff2b4.md](../audit/preuves/staging/RELEASE_STAGING_2026-12-19_11fff2b4.md)).
- **Secours** : images locales exactes, non signées, avec un manifeste distinct et une approbation dédiée
  ([STAGING_RELEASE_ROLLBACK.md](../STAGING_RELEASE_ROLLBACK.md)).
- **Données** : une restauration de sauvegarde est une décision d'incident séparée, sur un environnement isolé,
  jamais un automatisme contre la base active ([DEPLOIEMENT_OVH.md §6](../DEPLOIEMENT_OVH.md)).

## 9. Secrets

Inventaire, fréquence et procédure de rotation : [ROTATION_SECRETS.md](../ops/ROTATION_SECRETS.md). Ne jamais
afficher `.env.prod`, ni coller un secret dans un ticket, un chat ou un journal.
