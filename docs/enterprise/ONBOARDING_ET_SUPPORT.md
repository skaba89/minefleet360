# Mise en service d'un client pilote et support — MineFleet 360

Rédigé le 19 décembre 2026 (lot FINAL99 P12-20), sur la base `main@02f6dbc8`.

> **Statut.** La mise en service décrite ici **n'a jamais été exécutée avec un client réel**. Aucun pilote ne
> peut démarrer tant que les conditions bloquantes de [GO_NO_GO.md](../qa/GO_NO_GO.md) ne sont pas levées avec
> des preuves datées. Le verdict en vigueur est : **NO-GO commercial, GO conditionnel pour préparer un pilote
> fermé** ([qualification P9-30](../audit/QUALIFICATION_FINAL99_P9-30_2026-12-18.md)). Les sections 4 et 5
> (niveaux de support, modèle de SLA) sont des **propositions** : elles n'engagent personne et ne fixent aucun
> tarif.

## 1. Conditions du pilote fermé (reprises sans modification)

Les conditions suivantes sont citées telles quelles depuis
[GO_NO_GO.md, « Conditions BLOQUANTES avant pilote avec données opérationnelles »](../qa/GO_NO_GO.md). Ce
document ne les modifie pas. Pour l'état à jour de chaque condition, voir GO_NO_GO.md (tableau et classement des
blocants) et la [qualification P9-30 §3 et §4](../audit/QUALIFICATION_FINAL99_P9-30_2026-12-18.md).

| Condition | Preuve à fournir avant décision GO (texte de GO_NO_GO.md) |
|---|---|
| Environnement staging isolé et déploiement reproductible | exécution des phases A/B du plan sur l'hôte réel (rapport daté), puis C/D avec approbation : checklist readiness, test migration/rollback daté sur staging réel |
| Sauvegarde et restore isolé | restaurer une sauvegarde staging chiffrée depuis le coffre retenu selon le protocole (14 contrôles), vérifier l'API, la récupération de clé et mesurer RPO/RTO |
| Isolation tenant/site dans la configuration de recette | suite croisée A/B avec rôles et tenant DB applicatif sur la recette réelle |
| Confidentialité GPS/salariés et consentement | notice, finalités, accès, rétention, suppression et validation professionnelle |
| Traceur physique ciblé | essai daté du modèle/firmware/protocole exact selon le protocole (banc L1–L9, terrain T1–T10) + rapport de qualification |
| Android physique / connectivité faible | matrice 2 appareils × 10 scénarios exécutée, arrière-plan, réseau faible puis terrain |
| SLO GPS et capacité | benchmark staging (relevé via `/gps/metrics`) et seuil métier signé |
| Supervision et réponse d'incident | injection d'incident, alerte reçue/acquittée, exercice documenté |

Le protocole de pilote fermé ([PROTOCOLE_PILOTE.md](../ops/PROTOCOLE_PILOTE.md)) précise le reste : scénarios
obligatoires, client et volumétrie à consigner, consentement des conducteurs, RACI, critères de succès, critères
d'arrêt immédiat et plan de suppression des données en fin de pilote.

## 2. Mise en service d'un client pilote : étapes

Cette procédure enchaîne des scripts et documents **existants** de `infra/deploy/` et `docs/ops/`. Elle ne crée
aucun outil nouveau. Chaque étape sur un serveur exige l'accord écrit du propriétaire.

| # | Étape | Comment | Référence |
|---|---|---|---|
| 0 | Approbation | protocole de pilote signé (client, site, volumétrie, durée, RACI) ; conditions du §1 levées | [PROTOCOLE_PILOTE.md §2, §4 et §6](../ops/PROTOCOLE_PILOTE.md) |
| 1 | Machine et accès | Ubuntu 24.04, accès SSH par clé, nom de domaine, adresse ACME. Dimensionnement minimal de la recette (2 vCPU, 4 Go) **non mesuré** ; une machine de production distincte de la recette est recommandée | [DEPLOIEMENT_OVH.md §1 à §3](../DEPLOIEMENT_OVH.md) |
| 2 | Durcissement et installation | pare-feu (22, 80, 443), Docker, code au commit voulu, `.env.prod` créé sur le serveur (mode 600) | [DEPLOIEMENT_OVH.md §4, étapes 1 à 6](../DEPLOIEMENT_OVH.md) |
| 3 | Contrôles avant mise en service | `check-preproduction.sh` (lecture seule), puis `audit-staging-readonly.sh --plan` et `--live` | `infra/deploy/check-preproduction.sh`, `infra/deploy/audit-staging-readonly.sh`, [RECETTE_STAGING_VALIDATION.md](../ops/RECETTE_STAGING_VALIDATION.md) |
| 4 | Déploiement par images signées | `staging-release.sh plan` puis `apply` (manifeste par empreinte, smoke métier `business-smoke.py`) | [STAGING_RELEASE_ROLLBACK.md](../STAGING_RELEASE_ROLLBACK.md) |
| 5 | Compte plateforme et société | `minefleet create-platform-admin`, puis création de la société pilote et invitation de son administrateur | [GUIDE_ADMINISTRATEUR.md §1](GUIDE_ADMINISTRATEUR.md) |
| 6 | Sauvegarde et coffre | `backup.sh` quotidien, copie chiffrée hors serveur, puis une vérification `verify-offsite-backup.sh` sur instance isolée avant J0 | [DEPLOIEMENT_OVH.md §8](../DEPLOIEMENT_OVH.md), [PROTOCOLE_RESTAURATION_EXTERNE.md](../ops/PROTOCOLE_RESTAURATION_EXTERNE.md) |
| 7 | Supervision | sondes et moniteur systemd, SMTP et destinataires fournis, incident simulé puis `ALERT` et `RECOVERED` reçus | [STAGING_MONITOR_SYSTEMD.md](../STAGING_MONITOR_SYSTEMD.md), [MONITORING_HEALTH.md](../MONITORING_HEALTH.md) |
| 8 | Isolation | sonde d'isolation croisée (2 sociétés fictives et la société pilote), 0 fuite attendue | [PROTOCOLE_PILOTE.md §2, point 3](../ops/PROTOCOLE_PILOTE.md), exemple : [RELEASE_STAGING_2026-12-19_11fff2b4.md](../audit/preuves/staging/RELEASE_STAGING_2026-12-19_11fff2b4.md) (étapes F et G) |
| 9 | Paramétrage par la société | sites, utilisateurs et rôles, véhicules, conducteurs (par `HR`), traceurs ; liste `/demarrage` à 100 % | [GUIDE_ADMINISTRATEUR.md §2](GUIDE_ADMINISTRATEUR.md), [GUIDE_UTILISATEUR.md](GUIDE_UTILISATEUR.md) |
| 10 | Formation | parcours par rôle et limites à annoncer | [GUIDE_UTILISATEUR.md](GUIDE_UTILISATEUR.md) |
| 11 | Suivi | journal du pilote, jalons J0, J+7, J+15, J+30, J+45, export de réversibilité hebdomadaire | [PROTOCOLE_PILOTE.md §4, §9 et §10](../ops/PROTOCOLE_PILOTE.md) |

**Limite importante** : `staging-release.sh` et `staging-reset.sh` refusent tout environnement autre que
`staging` ([STAGING_RELEASE_ROLLBACK.md](../STAGING_RELEASE_ROLLBACK.md)). Le dépôt ne contient **pas** de
procédure outillée de mise à jour de production. Un pilote avec données opérationnelles demande donc soit de
l'outiller, soit une décision explicite du propriétaire sur l'environnement utilisé. Les seules données admises
en recette sont fictives ([DEPLOIEMENT_OVH.md §1](../DEPLOIEMENT_OVH.md)) : aucune donnée simulée ne doit être
mélangée aux données terrain ([PROTOCOLE_PILOTE.md §5](../ops/PROTOCOLE_PILOTE.md)).

## 3. Outils de support existants

| Outil | Usage | Référence |
|---|---|---|
| Vue support plateforme (`/plateforme/support`, `GET /platform/tenants/{id}/overview`) | état d'une société : abonnement, statut effectif, usage par rapport aux limites. Réservée à `PLATFORM_ADMIN`, sans donnée métier | [LIVRAISON_SAAS_SUPPORT.md](../LIVRAISON_SAAS_SUPPORT.md) |
| Liste de démarrage (`/demarrage`) | progression de la mise en service vue par la société | [GUIDE_ADMINISTRATEUR.md §1](GUIDE_ADMINISTRATEUR.md) |
| Journal d'audit (`/administration/journal`) | qui a fait quoi, côté société | [ROLE_PAGE_ACTION_MATRIX.md](../qa/ROLE_PAGE_ACTION_MATRIX.md) |
| « Mes saisies », bloc « Diagnostic de synchronisation » | état de la file hors ligne d'un appareil, sans contenu personnel | [OFFLINE_FIELD_ACCEPTANCE.md, P9-02](../OFFLINE_FIELD_ACCEPTANCE.md) |
| État des services (`/plateforme/etat`) | sondes `/health` et `/ready` | [GUIDE_ADMINISTRATEUR.md §6](GUIDE_ADMINISTRATEUR.md) |
| Export de réversibilité (`GET /tenant/export`) | restitution des données à la société | [LIVRAISON_SAAS_SUPPORT.md](../LIVRAISON_SAAS_SUPPORT.md) |

Tout accès de l'équipe plateforme aux données de la société pilote passe par la vue support et est consigné dans
le journal du pilote ([PROTOCOLE_PILOTE.md §5](../ops/PROTOCOLE_PILOTE.md)).

## 4. Canaux et niveaux de support — PROPOSITION

> **PROPOSITION À VALIDER — aucun engagement.** Aucun canal, horaire, délai ni contact n'est approuvé
> ([D_COMMERCIAL_GATES.md](../ops/D_COMMERCIAL_GATES.md), [ENTERPRISE_COMMERCIAL_ACCEPTANCE.md](../ops/ENTERPRISE_COMMERCIAL_ACCEPTANCE.md),
> [COMMERCIAL_LAUNCH_PLAN.md](../roadmap/COMMERCIAL_LAUNCH_PLAN.md)). Les personnes, horaires et délais restent
> à fixer par DSIG Consulting.

**Niveaux proposés**

| Niveau | Qui (rôle proposé) | Traite | Outils |
|---|---|---|---|
| N1 — support de la société | `TENANT_ADMIN` du client (« support société » du RACI) | comptes, rôles, mots de passe, enrôlement MFA, questions d'usage | écrans d'administration, guides |
| N2 — exploitant de la plateforme | `PLATFORM_ADMIN` (« exploitant plateforme » du RACI) | abonnement, limites du plan, incidents d'accès, sauvegardes, supervision | vue support, sondes, journaux d'exploitation |
| N3 — équipe produit | développeurs | défauts logiciels ; correctif par PR testée et déploiement versionné, jamais d'intervention manuelle en base | dépôt, CI, procédures de release |

Rôles repris du RACI de [PROTOCOLE_PILOTE.md §6](../ops/PROTOCOLE_PILOTE.md).

**Canaux proposés** (à choisir) : un canal écrit traçable (messagerie ou outil de tickets) pour toutes les
demandes, et un canal téléphonique réservé aux incidents bloquants. Aucune adresse ni aucun numéro n'est fixé ici.

**Qualification des incidents** : bloquant, majeur ou mineur, consignée dans le journal au plus tard le jour
ouvré. Un incident bloquant (perte de données, fuite entre sociétés, GPS muet plus de 24 h, impossibilité de saisir
une pesée) arrête le pilote ([PROTOCOLE_PILOTE.md §6 et §8](../ops/PROTOCOLE_PILOTE.md)).

## 5. Modèle de SLA — PROPOSITION À VALIDER, aucun engagement

> **PROPOSITION À VALIDER — aucun engagement.** Ce modèle n'est ni un contrat, ni une promesse de disponibilité,
> ni une certification. Aucune promesse de disponibilité ne doit être publiée sans preuve correspondante
> ([ENTERPRISE_COMMERCIAL_ACCEPTANCE.md](../ops/ENTERPRISE_COMMERCIAL_ACCEPTANCE.md)). Le pilote exclut tout SLA
> contractuel ([PROTOCOLE_PILOTE.md §1](../ops/PROTOCOLE_PILOTE.md)). Les termes doivent être validés par la
> direction de DSIG Consulting et par un juriste avant toute signature.

### 5.1 Objectifs de continuité déjà adoptés

| Objectif | Valeur | Décision | Source |
|---|---|---|---|
| RPO (perte de données maximale) | **24 h** | fixé par le propriétaire le 16 décembre 2026 | [DR_CAMPAGNE_R1_2026-12-16.md](../ops/DR_CAMPAGNE_R1_2026-12-16.md) |
| RTO (délai de remise en service) | **4 h** | fixé par le propriétaire le 16 décembre 2026 | [DR_CAMPAGNE_R1_2026-12-16.md](../ops/DR_CAMPAGNE_R1_2026-12-16.md) |

Le RPO de 24 h découle d'une sauvegarde quotidienne : il est tenu « sans marge »
([DR_CAMPAGNE_R1_2026-12-16.md](../ops/DR_CAMPAGNE_R1_2026-12-16.md), décision R1).

### 5.2 Mesures réelles disponibles (ce ne sont pas des certifications)

| Mesure | Valeur | Contexte exact | Ce qu'elle ne prouve pas | Source |
|---|---|---|---|---|
| Restauration d'une sauvegarde du coffre, en recette | **26 s** (`OFFSITE_RESTORE_OK`) | 19 décembre 2026, `verify-offsite-backup.sh` sur l'objet `minefleet-20261219T021701Z.dump.gpg`, instance isolée, données fictives | ni production, ni données réelles, ni bascule du trafic | [RELEASE_STAGING_2026-12-19_11fff2b4.md](../audit/preuves/staging/RELEASE_STAGING_2026-12-19_11fff2b4.md), étape C |
| Campagne de reprise R1 | RTO mesuré **23,2 s** ; RPO structurel d'environ 24 h | 16 décembre 2026, coffre Backblaze B2 réel, instance isolée, 14 contrôles | remise en service sur un nouvel hôte réel hors périmètre | [DR_CAMPAGNE_R1_2026-12-16.md](../ops/DR_CAMPAGNE_R1_2026-12-16.md) |
| Reconstruction complète sur un hôte neuf (DR) | **15,6 s** | 18 décembre 2026, CI (job `backup-restore`, PR #1067), source fictive de 0,95 Mo, coffre local | aucun second hôte physique, ni coffre B2, ni DNS, TLS ou bascule | [DR_CAMPAGNE_R1_2026-12-16.md, complément du 18 décembre](../ops/DR_CAMPAGNE_R1_2026-12-16.md), [DR_NOUVEL_HOTE.md](../ops/DR_NOUVEL_HOTE.md) |

Ces durées portent sur de petits volumes fictifs. Elles ne valent ni engagement, ni certification, ni RTO
contractuel : une durée mesurée ne devient un RTO contractuel qu'après approbation
([V14_RESTORE_MEASUREMENT_RECORD.md](../ops/V14_RESTORE_MEASUREMENT_RECORD.md)).

### 5.3 Rubriques du modèle (à compléter, aucune valeur fixée)

| Rubrique | Proposition de contenu | Valeur |
|---|---|---|
| Périmètre du service | application web, API, sauvegardes ; hors périmètre : réseau du client, traceurs, téléphones, SIM | à définir |
| Disponibilité mensuelle | à mesurer d'abord : aucun historique opérationnel ne permet aujourd'hui d'annoncer un taux ([COMMERCIAL_LAUNCH_PLAN.md](../roadmap/COMMERCIAL_LAUNCH_PLAN.md) : « ne pas promettre SLA sans historique opérationnel ») | **non fixée** |
| RPO / RTO | reprendre les objectifs du §5.1 | 24 h / 4 h (objectifs, pas engagement) |
| Délais de prise en charge par niveau d'incident | bloquant, majeur, mineur | **non fixés** |
| Horaires du support | — | **non fixés** |
| Maintenance planifiée | fenêtre annoncée, sauvegarde préalable vérifiée | à définir |
| Exclusions | force majeure, matériel tiers, usage hors droits | à définir avec un juriste |
| Réversibilité | export JSON (`GET /tenant/export`) et exports CSV | procédure existante, délais à définir |
| Pénalités ou crédits de service | — | **aucun**, décision commerciale et juridique |

## 6. Ce qui manque avant un engagement de service

Repris de [GO_NO_GO.md, « Conditions bloquantes avant vente et promesse de service »](../qa/GO_NO_GO.md) et de
la [qualification P9-30 §4](../audit/QUALIFICATION_FINAL99_P9-30_2026-12-18.md) : tarifs, contrat et SLA
approuvés ; revue juridique ; audit de sécurité indépendant ; charge mesurée sur la recette avec seuils signés ;
second hôte réel et exercice de reprise de bout en bout ; pilote fermé exécuté avec un client.
