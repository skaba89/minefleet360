# Transmission Cursor — 11 décembre 2026

Document de reprise pour Codex, Claude Code ou Cursor. Il ne remplace pas `MINEFLEET360_PROGRESS.md` ni la grille officielle.

## État vérifié au démarrage

- Dépôt : `skaba89/minefleet360`.
- `main` : `72b6b71634e7ec2a9a9e1fa21646d77209134afa` — `perf(F11): index physical sensor pressure history extraction (#930)`.
- PR ouvertes au démarrage : uniquement #933 (brouillon), tête alors `fc81c9956eba33fae8e1e149562a3e5d21df2bbf`.
- #930, #931 et #932 sont dans `main`.
- Workflows `ci`, `e2e-isolation` et `security-static` verts sur ce SHA de `main` (runs 48822919452, 48822919505, 48822919674).
- Aucun worktree ni branche locale d’un autre agent au clone. Aucune seconde PR ouverte. La responsabilité de `feature/a14-authorized-sensor-reviews` était libre : aucun commit après `fc81c99`.

## Score

- Score officiel consigné : **86/100** (17 novembre 2026, PR #471), verdict NO-GO commercial / GO conditionnel pilote fermé (`docs/qa/GO_NO_GO.md`).
- Cette session ne réattribue pas la grille. La CI du SHA `a4844a8` est verte, mais le commit n’est pas fusionné et les prérequis terrain restent non exécutés. Aucun point nouveau n’est donc ajouté au 86.
- Score potentiel non chiffré : la lecture des observations capteur est atteignable par l’API et l’écran IoT une fois #933 fusionnée par le propriétaire.

## Chantier réalisé

| Lot | Branche | SHA | Réservé | État |
|---|---|---|---|---|
| A14 / lecture du registre d’anomalies | `feature/a14-authorized-sensor-reviews` | `a4844a80aaedfc0b30a8b457747e9f677cad5b2f` | `backend/app/iot/review_access.py`, `backend/app/iot/router.py`, `backend/app/authz/authz_matrix.yaml`, `backend/tests/test_iot_review_storage.py`, `backend/tests/test_iot_review_http.py`, `backend/tests/test_authz_matrix.py`, `frontend/src/pages/IoTRegistryPage.tsx`, `frontend/src/api/schema.d.ts`, `docs/qa/ROLE_PAGE_ACTION_MATRIX.md` | Poussé sur la PR #933, non fusionné |

Cause du rouge initial : `ruff format --check` sur l’assertion de `authorized_sensor_reviews` (run `48798440801`, job `150029700380`). `ruff check` était déjà vert. Correction de format, puis route `GET /api/v1/iot/sensors/{sensor_id}/reviews` et affichage dans la page équipements IoT.

Preuves locales (PostgreSQL 16.16 + PostGIS 3.4, base `minefleet_test`, pas l’image CI) : Ruff, mypy `app`, pytest du stockage, du contrat HTTP et des deux tests ST-01, `tsc --noEmit`, Vitest du panneau.

CI GitHub sur `a4844a80aaedfc0b30a8b457747e9f677cad5b2f`, démarrée le 11 décembre 2026 à 23:05 (heure de Paris) :

| Workflow | Résultat | Run |
|---|---|---|
| `security-static` | succès, 23:08 heure de Paris | https://github.com/skaba89/minefleet360/actions/runs/48885642573 |
| `e2e-isolation` | succès, 23:16 heure de Paris | https://github.com/skaba89/minefleet360/actions/runs/48885642745 |
| `ci` | succès, 23:23 heure de Paris | https://github.com/skaba89/minefleet360/actions/runs/48885642384 |

La suite locale complète et un essai de charge n’ont pas été rejoués en dehors de ces workflows.

## Fichiers à ne pas reprendre en parallèle tant que #933 est ouverte

Les fichiers de la colonne « Réservé » ci-dessus. Une migration Alembic n’est pas en cours. Ne pas ouvrir une seconde PR qui réécrit `authorized_sensor_reviews`.

## Lots historiques A–H

Les identifiants A14, B14, E12, F11, G13, H14 du dépôt sont antérieurs au programme A01–H04 proposé le 11 décembre. Ne pas les renommer. Correspondance utile, sans prétendre que le lot est clos :

- A01 centre d’alertes : lecture physique autorisée livrée dans #933 ; qualification, affectation, acquittement et alarmes certifiées absents de ce chantier (A03).
- B01 écart de pression : `persisted_sensor_deviation` est déjà sur `main` (#923, #929). Pas repris ici.
- C01 ingestion : contrat TPMS et transaction d’ingestion déjà sur `main` (#926, #931). Pas repris ici.
- D01 retry : respect de `Retry-After` déjà sur `main` (#925). Pas repris ici.

## Prochaine action

1. #933 est verte sur `a4844a8` (`ci`, `e2e-isolation`, `security-static`). Ne pas fusionner sans le propriétaire. La PR reste un brouillon.
2. Ne pas rebasser #933 par force-push. La CI `pull_request` se construit déjà sur `main` actuel.
3. Laisser A03 (workflow d’alerte) à un chantier qui ne modifie pas les fichiers réservés tant que #933 n’est pas fusionnée, ou l’enchaîner après fusion.
4. Ne pas déployer, ne pas utiliser de données de production, ne pas lancer de démonstration publique.
