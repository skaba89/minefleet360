# Phase 13 — Index des preuves et plan de release de la recette (22-12-2026)

Une PR fusionnée prouve un changement vérifié par la CI (9 contrôles requis sur la tête exacte). Elle ne prouve ni
une recette, ni un déploiement, ni une qualification terrain. Score **89/100** et verdict **NO-GO commercial**
inchangés.

## 1. Index des preuves

### 1.1 Documents de la phase

| Preuve | Document |
|---|---|
| État de la phase lot par lot, défauts D1–D7, actions humaines | [AUDIT_P13_ETAT_2026-12-21.md](AUDIT_P13_ETAT_2026-12-21.md) |
| Revue de sécurité (oracle temporel, exports, stockage partagé, trois décisions) | [P13-13_REVUE_SECURITE_2026-12-21.md](P13-13_REVUE_SECURITE_2026-12-21.md) |
| Exploitation mesurée, démonstration `0c144291`, sauvegardes | [P13-14_EXPLOITATION_2026-12-21.md](P13-14_EXPLOITATION_2026-12-21.md) |
| Matrice écrans × rôles × formats (générée) et constat | [MATRICE_ECRANS_ROLES_FORMATS.md](../../qa/MATRICE_ECRANS_ROLES_FORMATS.md), [P13-12_MATRICE_ECRANS_2026-12-22.md](P13-12_MATRICE_ECRANS_2026-12-22.md) |
| IA DSIG et IoT, lecture seule | [P13-10_P13-11_IA_IOT_2026-12-22.md](P13-10_P13-11_IA_IOT_2026-12-22.md) |
| Dossier de livraison du pilote | [DOSSIER_LIVRAISON_PILOTE.md](../../enterprise/DOSSIER_LIVRAISON_PILOTE.md) |
| Registre | [FINAL99_REGISTRY.md](../../roadmap/FINAL99_REGISTRY.md), section phase 13 |

### 1.2 Mesures citées et leur source

| Mesure | Valeur | Source |
|---|---|---|
| Demande de réinitialisation, médiane avant → après | 31,7 → 15,9 ms (compte existant) ; 15,5 ms (absent) | #1117, banc ASGI décrit dans la PR |
| Restauration isolée de la recette | 23,2 s (16-12), 26 s (19-12) | P13-14 §3 |
| Remise en service chronométrée en CI | rapport `REMISE_EN_SERVICE_CONTROLEE`, 11 étapes | artefact `rapport-remise-en-service` du job `backup-restore` (#1115) |
| SBOM signé | attestation SPDX vérifiée à chaque publication | job `release-images.yml` (#1114) |
| Sonde d'isolation de la recette | 164 lectures croisées, 0 fuite (19-12) | [RELEASE_STAGING_2026-12-19_11fff2b4.md](../preuves/staging/RELEASE_STAGING_2026-12-19_11fff2b4.md) |
| Démonstration | `demo verify` 41/41 sur `0c144291` | P13-14 §2 |
| Contrôle téléphone et tablette | 16 groupes de rôles × 2 formats verts | job `tenant-isolation` de #1126 et #1128 |
| Tests frontend à horloge avancée | 951/951 à +0, +30, +365 jours | #1130 (exécution locale décrite) |
| Vitesse du modèle sur Contabo | 0,41 jeton/s (21-12) | P13-10 §1.3 |

Les artefacts de CI (captures de galerie, traces Playwright, rapport de remise en service) sont conservés 14 jours
par GitHub Actions ; ils ne sont pas copiés dans le dépôt.

### 1.3 NOT_RUN, avec responsable

Essai iPhone et 2 Android ; second hôte de reprise ; essai de charge GPS/SSE ; traceur GPS physique ; banc IoT ;
audit de sécurité externe ; avis juridique Guinée ; activation IA ; exercice d'alerte par incident injecté. Détail
et conditions de levée : [DOSSIER_LIVRAISON_PILOTE.md §2](../../enterprise/DOSSIER_LIVRAISON_PILOTE.md).

## 2. Plan de release de la recette (`11fff2b4` → `main`)

**Statut : PLAN, rien d'exécuté.** L'exécution demande l'accord explicite du propriétaire, après la démonstration
du 22-12. La démonstration (`0c144291`) n'est pas concernée et n'est pas touchée.

### 2.1 Écart à combler

| Élément | Recette | Cible |
|---|---|---|
| Code | `11fff2b4` | tête de `main` au moment du plan, 9/9 contrôles |
| Alembic | 0119 | 0121 |
| Images | sans SBOM signé | images de `release-images.yml` avec SBOM signé |

### 2.2 Migrations

| Migration | Contenu | Verrou | Compatible avec un retour arrière applicatif vers `11fff2b4` |
|---|---|---|---|
| 0120 | contraintes `CHECK` de `ingestion_journal` **élargies** (nouvelles cibles), index `mission_event`, fonctions remplacées à signature identique | `ACCESS EXCLUSIVE` bref sur `ingestion_journal` (revalidation des lignes) | oui : l'ancien code n'écrit que des valeurs déjà admises et appelle les mêmes signatures |
| 0121 | vue `mart_rotation` (`security_invoker`) | aucun verrou de table | oui : l'ancien code ignore la vue |

Le schéma reste à 0121 en cas de retour arrière (`application-only-forward-schema`) : aucun `alembic downgrade`.

### 2.3 Séquence (outil existant : `infra/deploy/staging-release.sh`)

1. `audit-staging-readonly.sh --live` : état avant, en lecture seule.
2. Choix des empreintes `api` et `web` publiées pour le commit cible ; `cosign verify` et
   `cosign verify-attestation --type spdxjson`.
3. `staging-release.sh plan` avec `MF_SIGNED_SBOM=require` : la vérification du SBOM s'exécute dès `plan`, qui doit
   refuser toute image cible sans SBOM signé (les images de retour arrière restent en `warn`).
4. Vérification d'une sauvegarde chiffrée de la nuit dans le coffre (`OFFSITE_UPLOAD_OK`).
5. **Accord du propriétaire sur le plan affiché.**
6. `staging-release.sh apply` : smoke métier, sauvegarde, migrations 0120 et 0121, remplacement de l'API et du web
   seuls, smoke.
7. Après : `audit-staging-readonly.sh --live`, sonde d'isolation du 19-12 (`isolation-probe.py` et `isolation-probe-p11.py`, GET seulement ; scripts conservés hors dépôt avec le reçu de la recette), contrôle du
   SHA en service, de la tête Alembic et des journaux.
8. Recette réelle R1–R6 du [dossier du pilote §3](../../enterprise/DOSSIER_LIVRAISON_PILOTE.md), sur accord.

### 2.4 Retour arrière

`staging-release.sh rollback` : API et web reviennent aux images de `11fff2b4`. Le contrôle du SBOM ne bloque jamais
un retour arrière (#1116). Les données ne sont restaurées que sur décision d'incident séparée, sur un environnement
isolé.

### 2.5 Critères d'arrêt

Arrêt et retour arrière si : smoke métier en échec, sonde d'isolation avec une seule fuite, tête Alembic différente
de 0121, ou erreur 5xx persistante dans les journaux de l'API après le remplacement.
