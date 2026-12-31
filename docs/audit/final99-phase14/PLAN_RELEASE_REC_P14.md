# Phase 14 — plan de mise à jour de la recette et verdicts (25-12-2026)

**Statut : APPLIQUÉ le 26-12 à 10:22 UTC sur `309de20a` (§ 5).** Les § 1 à 3 gardent l'état d'avant. Ce document complète le [plan P13](../final99-phase13/INDEX_PREUVES_ET_RELEASE_P13.md) (§ 2 :
séquence, migrations, retour arrière, critères d'arrêt).

## 1. Vérifié le 25-12, en lecture seule, sur la candidate `dbfab481`

| Contrôle | Résultat |
|---|---|
| Signature Cosign et provenance SLSA, API et web | vérifiées |
| SBOM SPDX signé, `MF_SIGNED_SBOM=require` | vérifié pour les deux images cibles ; absent des images de retour arrière (antérieures à #1114, attendu) |
| Images | api `sha256:e2215884…`, web `sha256:9ea3c9ca…` (run 51075586276) |
| Base de la recette | saine, Alembic 0119 ; cible 0121 |
| Sauvegarde | `minefleet-20261225T021701Z.dump.gpg`, envoi hors site confirmé |
| `staging-release.sh plan` | **PLAN OK non obtenu** : arrêt sur le chemin du fond de carte, car la commande a été lancée depuis un autre dossier que `/opt/minefleet` |

Le plan complet demande de placer `/opt/minefleet` sur le commit cible. Ce dossier sert aussi aux sauvegardes et aux
minuteries de la recette : ce changement attend l'accord.

**Rejoué le 26-12 à 07:10 UTC depuis `/opt/minefleet` placé sur `a6988b78` : `PLAN OK`, code 0.** Images du run 51913149183
(api `sha256:35e3ef5f…`, web `sha256:102983bb…`), signatures, SLSA et SBOM signés vérifiés. Rien n'a été appliqué : la
recette reste sur `11fff2b4`, Alembic 0119.

## 2. Candidate

`main` a avancé après ce contrôle (#1132 à #1137). La candidate est la tête de `main` après les fusions décidées, avec 9/9
contrôles et ses propres images signées. Aucune migration n'est ajoutée par les PR de la phase 14 : 0119 → 0121.

## 3. Conditions avant exécution

1. Accord écrit sur le commit et la fenêtre. **Pas avant la fin de la démonstration Gestion Scolaire du 26-12** : même hôte.
2. Charge inférieure à 8, au moins 1,5 Go de mémoire disponible et 10 Go de disque libre. Seuils de travail.
3. `plan` rejoué depuis `/opt/minefleet` : `PLAN OK`.
4. Sauvegarde de la nuit présente hors site.
5. Restauration isolée récente : la dernière prouvée date du 19-12 (26 s). À rejouer.

Ordre de grandeur relevé en décembre : l'application a duré quelques minutes ; l'API est indisponible pendant son
remplacement. Aucune durée n'est garantie.

## 4. Verdicts

| Environnement | Verdict | Motif |
|---|---|---|
| Développement (`main`) | GO si 9/9 sur la tête | contrôles requis |
| Recette | technique : GO ; métier : PARTIEL | version `8d76d78e` / 0124 en service depuis le 31-12 08h32 (règles D1–D6, D4-B réouverture, lectures analytiques 0122–0123), 11 contrôles automatiques OK (§ 5 à § 11) ; [R1–R6](../preuves/staging/RECETTE_R1R6_2026-12-26.md) : R3, R5 et R6 PASS, le reste partiel |
| Pilote fermé | préparation seulement (GO conditionnel) | essais physiques, avis juridique, recette R1–R6 incomplète |
| Commercial | **NO-GO** | audit externe, second hôte, tarifs, contrat et SLA absents |

Score officiel : **89/100**, inchangé. Aucun critère de 90, 95 ou 99 n'est rempli par cette phase.

## 5. Exécution du 26-12-2026

Accord du propriétaire : fusion de #1140, essai de restauration, puis mise à jour de la recette avec migration jusqu'à 0121.

| Heure (UTC) | Étape | Résultat |
|---|---|---|
| 09:46 | Fusion de #1140, `main` = `309de20a` | `ci`, `e2e-isolation`, `security-static` : success |
| 09:46 | `verify-restore.sh --api-image` | **FAIL** : plus aucune plage d'adresses Docker libre sur l'hôte ; rien créé |
| 10:01 | `verify-restore.sh` sans image API, sauvegarde du 26-12 à 02:17 | PASS : 0119, 144 tables, droits et RLS |
| 10:12 | Images signées, run 51932948513 | api `sha256:5a671283…`, web `sha256:77bd88e6…` |
| 10:14 | `staging-release.sh plan`, SBOM exigé | PLAN OK |
| 10:16 | Répétition sur copie isolée, 1er essai | **FAIL** : base jetable créée sans `mf_owner` comme propriétaire, contrairement à la recette |
| 10:17 | Répétition corrigée | PASS : 0119 → 0121 en 3 s, nombre de lignes identique, API nouvelle **et** ancienne saines sur 0121 |
| 10:20 | `apply`, 1er essai | **arrêt avant toute modification** : compte de contrôle `smoke.env` périmé (401) |
| 10:21–10:23 | `apply` avec le compte fictif à jour | RELEASE OK |

Après la mise à jour : révision 0121, conteneur PostgreSQL ni recréé ni redémarré, 11 contrôles métier en lecture OK, aucune
erreur dans le journal de l'API pendant 3 minutes, minuteries de 10:25 réussies. Sauvegarde d'avant migration :
`minefleet-20261226T102238Z.dump`, envoyée hors site. Démonstration non touchée.

**Retour arrière** : `staging-release.sh rollback` remet l'application `11fff2b4` ; le schéma reste en 0121. Revenir en 0119
impose de restaurer la sauvegarde ci-dessus.

**À traiter** : la variante `--api-image` de la vérification de restauration est inutilisable sur cet hôte tant que des
réseaux Docker inutilisés d'autres projets occupent les plages ; le fichier `smoke.env` périmé est à retirer.

## 6. Exécution du 28-12-2026

Accord du propriétaire : installer `main` sur la recette puis débloquer l'administrateur minier (écart E4). Candidate
`28ba741c` (#1151), `ci`, `e2e-isolation` et `security-static` verts ; aucune migration depuis `309de20a` (0121).

| Heure (UTC) | Étape | Résultat |
|---|---|---|
| 08:38–08:41 | Images signées, run 52258335349 | api `sha256:b8d8af41…`, web `sha256:d30fe1f6…` |
| 08:41 | `/opt/minefleet` placé sur `28ba741c` ; `plan` | PLAN OK (signatures, SLSA, SBOM, 0121) |
| 08:42–08:44 | `apply`, trois arrêts avant toute modification | accord `MF_STAGING_CHANGE_APPROVAL` puis `MINEFLEET_STAGING_URL` absents ; puis lancé sous `sudo` : sauvegarde locale faite, envoi hors site refusé (configuration rclone de root), **rien remplacé** |
| 08:46–08:48 | `apply` sous le compte d'exploitation, compte de contrôle `smoke-dispatcher` | RELEASE OK : sauvegarde `minefleet-20261228T084720Z.dump.gpg` hors site, api et web remplacés, PostgreSQL non touché, 11 contrôles avant et après |
| 08:48 | `reset-tenant-admin-mfa` (E4) | voir la preuve R1 |

Après : 0 réponse 5xx de l'API depuis le redémarrage (journal lu à 08:52). La sauvegarde locale du lancement sous `sudo`
(`minefleet-20261228T084542Z.dump`) est conservée et rendue au compte d'exploitation. **À retenir** : `staging-release.sh`
se lance sans `sudo`.

**Retour arrière** : `staging-release.sh rollback` remet `309de20a` ; même schéma 0121.

## 7. Exécution du 29-12-2026

Accord du propriétaire : installer `main` (`726a3461` : #1155 et #1156, avertissement de portée E5) puis vérifier
l'avertissement à l'écran. `ci`, `e2e-isolation` et `security-static` verts sur `726a3461` ; aucune migration depuis
`28ba741c`.

| Heure (UTC) | Étape | Résultat |
|---|---|---|
| 07:44–07:46 | Images signées, run 52475359665 | api `sha256:4aea2b66…`, web `sha256:20e5fbc9…` |
| 07:56 | `/opt/minefleet` placé sur `726a3461` ; `plan` | PLAN OK |
| 07:57–07:59 | `apply` (sans `sudo`) | RELEASE OK : sauvegarde hors site, api et web remplacés, PostgreSQL non touché, 0121, 11 contrôles avant et après |
| 08:01 | Avertissement de portée à l'écran | 6/6 (preuve R1–R6, E5) |

Après : 0 réponse 5xx de l'API depuis le redémarrage. **Retour arrière** : `staging-release.sh rollback` remet `28ba741c` ;
même schéma 0121.


## 8. Exécution du 29-12-2026 (soir) : règles D1 à D6

Accord du propriétaire : installer `main` une fois les décisions D1–D6 fusionnées (#1160 à #1165, voir
[fiches](FICHES_DECISION_P14.md)). `ci`, `e2e-isolation` et `security-static` verts sur `74dab9b1` ; aucune migration
depuis `726a3461` (0121).

| Heure (UTC) | Étape | Résultat |
|---|---|---|
| 21:36–21:39 | Images signées, run 52619276828 | api `sha256:c3359185…`, web `sha256:8bf037ca…` |
| 22:08 | `/opt/minefleet` placé sur `74dab9b1` ; `plan` | PLAN OK (signatures, SBOM, PostgreSQL non touché) |
| 22:08–22:10 | `apply` (sans `sudo`) | RELEASE OK : sauvegarde, api et web remplacés, 0121, 11 contrôles avant et après |

Après : 0 réponse 5xx de l'API, `/api/v1/health` 200. **Retour arrière** : `staging-release.sh rollback` remet
`726a3461` ; même schéma 0121. D1 change la version de règle GPS (`gps-norm-2`) : aucune tâche de normalisation
n'est planifiée sur la recette, la reprise depuis le début se fera au prochain passage manuel.

Non vérifié à l'écran ce soir : D3 (traceur réel), D4-A (téléphone avec étape refusée), D2 (traceur réel) demandent du
matériel de terrain ; ils sont prouvés par les tests de la CI. D2 reste à confirmer par le responsable HSE du pilote.

## 9. Exécution du 31-12-2026 : migration 0122 (vue maintenance en une passe)

Accord du propriétaire le 31-12. `main` = `1ebd4834` : #1169 (migration 0122, `CREATE OR REPLACE VIEW` de
`mart_vehicle_maintenance_day`, mêmes colonnes et lignes, test d'équivalence contre 0116) et docs #1170 ; 9/9
contrôles verts sur chaque PR.

| Heure (UTC) | Étape | Résultat |
|---|---|---|
| 04:53–04:55 | Images signées, run 52904582840 | api `sha256:7bf76f69…`, web `sha256:93531b84…` |
| 04:56 | `/opt/minefleet` placé sur `1ebd4834` ; `plan` | PLAN OK (signatures, SBOM, base en 0121, PostgreSQL non touché) |
| 04:57–04:59 | `apply` (sans `sudo`) | RELEASE OK : sauvegarde fraîche, 0121 → 0122, api et web remplacés, 11 contrôles avant et après |

Après : api sur `7bf76f69…`, 0 réponse 5xx, `/api/v1/health` 200, vue en place (définition en une passe).
**Retour arrière** : `staging-release.sh rollback` remet l'application `74dab9b1` ; le schéma reste en 0122, que ce
code lit à l'identique (mêmes colonnes). Aucune donnée touchée par la migration.

## 10. Exécution du 31-12-2026 (matin) : migration 0123 (disponibilité filtrée par engin)

Accord du propriétaire le 31-12 (« oui installe maintenant »). `main` = `10eeb33b` : #1172 (migration 0123, forme
`(date, date, uuid)` de `app.mart_vehicle_availability_day`, la forme `(date, date)` conservée et déléguée) ;
contrôles verts sur la PR.

| Heure (UTC) | Étape | Résultat |
|---|---|---|
| 05:58–05:59 | Images signées, run 52912164440 | api `sha256:2d9dfea4…`, web `sha256:83f9b09e…` |
| 05:59 | `/opt/minefleet` placé sur `10eeb33b` ; `plan` | PLAN OK (signatures, SBOM, base en 0122, PostgreSQL non touché) |
| 05:59–06:01 | `apply` (sans `sudo`) | RELEASE OK : sauvegarde fraîche, 0122 → 0123, api et web remplacés, 11 contrôles avant et après |

Après : api sur `2d9dfea4…`, 0 réponse 5xx, `/api/v1/health` 200, les deux formes de la fonction présentes.
**Retour arrière** : `staging-release.sh rollback` remet l'application `1ebd4834`, qui appelle la forme à deux
paramètres ; le schéma reste en 0123. Aucune donnée touchée.

## 11. Exécution du 31-12-2026 (matin) : D4-B, migration 0124 ; démo mise à jour

Accord du propriétaire le 31-12 (« oui installe sur la recette puis la démo »). `main` = `8d76d78e` : #1176
(réouverture d'une mission terminée, règles F1–F3, migration 0124 qui élargit `ck_me_type`) ; 13 contrôles verts.

| Heure (UTC) | Étape | Résultat |
|---|---|---|
| 08:27–08:29 | Images signées, run 52931337914 | api `sha256:b9bced6b…`, web `sha256:13b19e5e…` |
| 08:30 | Recette : `/opt/minefleet` sur `8d76d78e` ; `plan` | PLAN OK (base en 0123, PostgreSQL non touché) |
| 08:30–08:32 | Recette : `apply` (sans `sudo`) | RELEASE OK : sauvegarde fraîche, 0123 → 0124, 11 contrôles avant et après |
| 08:33–08:35 | Démo : sauvegarde (144 tables), migration seule, API et web remplacés | 0124, `demo verify` 41/41, IA de la démo toujours branchée ; données et comptes de 07h07 conservés |

Après : 0 réponse 5xx sur les deux, `/api/v1/health` 200, contrainte `ck_me_type` avec `REOPENED`. **Retour arrière**
recette : `staging-release.sh rollback` remet l'application `10eeb33b` ; schéma laissé en 0124. Démo : sauvegarde
`~/minefleet-demo/sauvegarde-20261231-avant-8d76d78e`.

**Essai D4-B sur la démo (31-12, 09:16 UTC, accord du propriétaire)**, par l'API avec un compte régulateur fictif
(`demo-bauxite`, mot de passe jamais affiché) :

| Étape | Résultat |
|---|---|
| Mission DEMO-CAM-003 (engin pris par une autre mission en cours) | réouverture refusée en 409, mission restée terminée |
| Mission DEMO-CAM-005, terminée le 30-12 08:43, réouverture sans motif | 422 `STATUS_REASON_REQUIRED` |
| Réouverture, motif « Erreur de saisie » | 200, mission en `EN_ROUTE_EMPTY` ; fin retenue (F1) : aucune |
| Nouvelle fin | 200, `COMPLETED` ; fin retenue (F2) : 31-12 09:16, la nouvelle |
| Journal d'audit | `mission.reopened` (motif ENTRY_ERROR, COMPLETED → EN_ROUTE_EMPTY) puis `mission.completed` |

0 réponse 5xx. Effet laissé sur la démo : DEMO-CAM-005 terminée de nouveau, fin au 31-12 09:16, réouverture dans sa
chronologie. Non fait : essai à l'écran et avec un téléphone réel ; le code exact du refus de DEMO-CAM-003 n'a pas été
affiché (409, engin occupé d'après la liste des missions en cours).

