# Registre unique FINAL99 — Claude Code / Codex

Coordinateur unique de ce document : l'agent principal de la session en cours (Claude Code le 13 décembre 2026). Un seul agent le modifie à la fois. Il ne remplace ni `MINEFLEET360_PROGRESS.md` ni la grille officielle (`docs/audit/COMMERCIAL_READINESS_CURRENT.md`).

États autorisés : NON COMMENCÉ → EN ANALYSE → EN DÉVELOPPEMENT → EN TEST → PR OUVERTE → CI VALIDÉE → FUSIONNÉ → QUALIFIÉ EN RECETTE → QUALIFIÉ TERRAIN ; plus CI EN ERREUR et BLOQUÉ.

## Baseline vérifiée (13 décembre 2026)

| Élément | Valeur constatée | Comment |
|---|---|---|
| `main` | `7c8ebcff755a353445d734b35b1461c93433ae70` (#935) | clone + `git rev-parse` |
| PR ouvertes au démarrage | 0 | API GitHub |
| Workflows `main` | `ci`, `e2e-isolation`, `security-static` verts | runs 48939765531, 48939765592, 48939765511 |
| Tête Alembic | 0104 | `backend/alembic/versions` |
| Backend local | 7 321 tests sur `main` + 2 de P01-A = **7 323 passed, 69 subtests**, couverture 93,52 % | PostgreSQL 16.16 + PostGIS 3.4, Python 3.12, exécution série identique à la CI |
| Frontend local | `tsc --noEmit` OK, **Vitest 464/464** | sur `main` |
| E2E | non rejoué localement (118 annoncés, CI verte) | — |
| Score officiel | **86/100**, NO-GO commercial / GO conditionnel pilote fermé | `docs/qa/GO_NO_GO.md` |

Aucun point n'est ajouté au score par ce registre.

## Réconciliation des programmes antérieurs

Les identifiants historiques (A03, A14, B14, E12, F11, G13, H14…) restent ceux du dépôt. La correspondance ci-dessous oriente sans déclarer un lot clos :

| FINAL99 | Existant réutilisé | Référence |
|---|---|---|
| P01 | A03 décisions append-only | #935 |
| P02-C | F11 index d'historique de pression | #930 |
| P03-A | A14 lecture autorisée des anomalies capteur | #928, #933 |
| P04-A | G12/G13 contrat TPMS et transaction d'ingestion | #920, #926, #931 |
| P06-A | B13/B14 écart de pression sur historique persisté | #921, #923, #929 |
| P07-A | E12 respect de `Retry-After` | #925 |
| P01-D / P05-D | H14 provenance physique stricte | #924, #927, #932 |

## Sous-lots

Légende responsable : `Claude` = session Claude Code du 13/12 ; `—` = libre.

| Lot | Statut | Resp. | Branche | PR | Preuve / reste |
|---|---|---|---|---|---|
| P01-A Sécurité des affectations | CI VALIDÉE | Claude | `feature/final99-p01-a` | #936 | 2 défauts reproduits puis corrigés (affectataire non habilité, prise en compte usurpable). Suite locale 7 323 passed. CI 9/9 verte sur `0e5568d`. Reste : revue et fusion par le propriétaire |
| P01-B Workflow industriel | NON COMMENCÉ | — | — | — | justification structurée de clôture, notifications, escalades |
| P01-C Concurrence et historique | EN TEST (partiel) | Claude | `feature/final99-p01-a` | #936 | courses QUALIFIED conflictuelle `[200, 409]` et idempotente. Reste : pagination, rejeux sur ASSIGNED/RESOLVED |
| P01-D Qualification E2E | NON COMMENCÉ | — | — | — | parcours navigateur authentifié, refus inter-site/inter-tenant |
| P02-A Audit migration 0104 | FAIT (analyse) | Claude | — | — | 2 écarts : site de décision non lié à l'événement ; affectataire/acteur sans FK tenant vers `user_account`. RLS SELECT/INSERT et trigger append-only présents |
| P02-B Migrations additives | CI VALIDÉE | Claude | `feature/final99-p02-b` | #937 | 0105 additive, `NOT VALID` puis `VALIDATE`. Suite locale 7 324 passed. CI 9/9 verte sur `69db464`. **Réserve la tête Alembic** |
| P02-C Optimisation SQL | NON COMMENCÉ | — | — | — | uniquement sur mesures `EXPLAIN (ANALYZE, BUFFERS)` |
| P02-D Préservation des données | EN TEST (partiel) | Claude | `feature/final99-p02-b` | #937 | downgrade 0105→0104→0105 local : nombre et empreinte md5 des décisions identiques |
| P03-A à P03-D | NON COMMENCÉ | — | — | — | centre d'alertes unifié à bâtir sur A14/A03 |
| P04-A Ingestion complète | NON COMMENCÉ | — | — | — | réutiliser `TpmsRequest`, `adapt_tpms`, `ingest_and_review` |
| P04-B à P04-C | NON COMMENCÉ | — | — | — | — |
| P04-D Adaptateurs industriels | BLOQUÉ (partiel) | — | — | — | qualification physique sans équipement ni spécification constructeur |
| P05-A à P05-D | NON COMMENCÉ | — | — | — | — |
| P06-A Analyse statistique | NON COMMENCÉ | — | — | — | réutiliser `persisted_sensor_deviation` |
| P06-B Maintenance prédictive | BLOQUÉ | — | — | — | critères de sortie (jeu physique représentatif, labels approuvés) tous `NOT_RUN` dans `docs/ops/C1_PREDICTIVE_DATA_READINESS.md` |
| P06-C, P06-D | NON COMMENCÉ | — | — | — | aucune décision automatique de sécurité physique |
| P07-A à P07-C | NON COMMENCÉ | — | — | — | — |
| P07-D Résilience réseau | BLOQUÉ (partiel) | — | — | — | Android physique absent |
| P08-A à P08-D | NON COMMENCÉ | — | — | — | — |
| P09-A à P09-D | NON COMMENCÉ | — | — | — | galerie Playwright authentifiée à produire en artefact CI |
| P10-A Isolation RBAC/RLS | NON COMMENCÉ | — | — | — | — |
| P10-B Sécurité applicative | NON COMMENCÉ | — | — | — | — |
| P10-C Protection GitHub | BLOQUÉ (lecture partielle) | Claude | — | — | constats ci-dessous ; modification = décision du propriétaire |
| P10-D Confidentialité | BLOQUÉ (partiel) | — | — | — | revue juridique guinéenne absente |
| P11-A à P11-D | BLOQUÉ | — | — | — | accès et autorisation staging/OVH non fournis dans cette session |
| P12-A, P12-B | NON COMMENCÉ | — | — | — | tarifs non approuvés |
| P12-C, P12-D | BLOQUÉ | — | — | — | 8 conditions GO pilote non levées |

## P10-C — constats en lecture (13 décembre 2026)

Avec le jeton de la session (`gh api`) :

- dépôt **public** ;
- `allow_auto_merge` : activé ; `delete_branch_on_merge` : désactivé ;
- rulesets : aucun ;
- protection de `main` : non lisible (403 « Resource not accessible by integration ») ;
- alertes Dependabot : **désactivées** (403 explicite) ; mises à jour Dependabot configurées (`.github/dependabot.yml`) ;
- secret scanning / code scanning : non lisibles avec ce jeton ;
- un scan Gitleaks de l'historique tourne en CI (`Secret scanning (Git history)`, vert sur #936).

Décisions à prendre par le propriétaire : visibilité du dépôt, activation des alertes Dependabot, protection de `main` (checks requis, interdiction du force-push), révocation des identifiants signalés antérieurement. Aucun paramètre n'a été modifié.

## Fichiers réservés

| Fichier | Réservé par | Jusqu'à |
|---|---|---|
| `backend/app/iot/review_decision.py`, `backend/app/core/errors.py`, `backend/tests/test_iot_review_decision*.py` | P01 (#936) | fusion ou abandon de #936 |
| `backend/alembic/versions/0105_*` (tête Alembic) | P02-B | fusion ou abandon de #937 |
| `docs/roadmap/FINAL99_REGISTRY.md` | coordinateur | permanent |
