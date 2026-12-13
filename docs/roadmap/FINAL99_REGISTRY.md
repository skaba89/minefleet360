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
| P01-A Sécurité des affectations | FUSIONNÉ | Claude | `feature/final99-p01-a` | #936 | affectataire habilité sur le site ; prise en compte par l'affectataire seul. Fusionné `b2c44e5` |
| P01-B Workflow industriel | CI VALIDÉE | Claude (agent) | `feature/final99-p01-b` | #941 | réaffectation chaînée `REASSIGNED` (409 `VERSION_CONFLICT` si remplacée), clôture avec `resolution_code` fermé et prise en compte de l'affectation en cours, migration **0106**. Suite locale 7 338 passed, Vitest 467/467. CI verte sur `56e390a` (backup-restore en attente). Reste : échéance/escalade (route de lecture à ajouter à la matrice), notifications (aucun canal), réaffectation à autrui depuis l'UI |
| P01-C Concurrence et historique | EN TEST (partiel) | Claude | `feature/final99-p01-a`, `-p01-b` | #936, #941 | courses QUALIFIED fusionnées ; 3 courses de réaffectation/clôture dans #941. Reste : pagination |
| P01-D Qualification E2E | NON COMMENCÉ | — | — | — | parcours navigateur authentifié, refus inter-site/inter-tenant |
| P02-A Audit migration 0104 | FAIT (analyse) | Claude | — | — | 2 écarts : site de décision non lié à l'événement ; affectataire/acteur sans FK tenant vers `user_account`. RLS SELECT/INSERT et trigger append-only présents |
| P02-B Migrations additives | FUSIONNÉ | Claude | `feature/final99-p02-b` | #937 | 0105 fusionnée `87a66fd` ; 0106 dans #941 |
| P02-C Optimisation SQL | NON COMMENCÉ | — | — | — | uniquement sur mesures `EXPLAIN (ANALYZE, BUFFERS)` |
| P02-D Préservation des données | EN TEST (partiel) | Claude | `-p02-b`, `-p01-b` | #937, #941 | aller-retour 0105 et 0106 locaux : empreintes md5 identiques ; downgrade 0106 refusé hors local/test/ci dès qu'une décision 0106 existe. Pas encore exercé sur staging |
| P03-A à P03-D | NON COMMENCÉ | — | — | — | centre d'alertes unifié à bâtir sur A14/A03 |
| P04-A Ingestion complète | NON COMMENCÉ | — | — | — | réutiliser `TpmsRequest`, `adapt_tpms`, `ingest_and_review` |
| P04-B Associations temporelles | NON COMMENCÉ | — | — | — | — |
| P04-C Sécurité machine | PR OUVERTE | Claude (agent) | `feature/final99-p04-c` | #943 | limitation de débit IoT ajoutée (60/min/identifiant, 429 + `Retry-After`), refus tenant suspendu / site désactivé, types stricts, décodeur borné 4 Kio. Suite locale 7 418 passed. Reste : aucune route HTTP d'ingestion IoT ni route de cycle de vie des identifiants ; arbitrage HSE sur la suspension |
| P04-D Adaptateurs industriels | BLOQUÉ (partiel) | — | — | — | qualification physique sans équipement ni spécification constructeur |
| P05-A à P05-D | NON COMMENCÉ | — | — | — | — |
| P06-A Analyse statistique | NON COMMENCÉ | — | — | — | réutiliser `persisted_sensor_deviation` |
| P06-B Maintenance prédictive | BLOQUÉ | — | — | — | critères de sortie (jeu physique représentatif, labels approuvés) tous `NOT_RUN` dans `docs/ops/C1_PREDICTIVE_DATA_READINESS.md` |
| P06-C, P06-D | NON COMMENCÉ | — | — | — | aucune décision automatique de sécurité physique |
| P07-A à P07-C | NON COMMENCÉ | — | — | — | — |
| P07-D Résilience réseau | BLOQUÉ (partiel) | — | — | — | Android physique absent |
| P08-A à P08-D | NON COMMENCÉ | — | — | — | — |
| P09-A à P09-C | NON COMMENCÉ | — | — | — | onglets Administration tronqués à 768 px (constat P09-D) |
| P09-D Responsive et galerie | FUSIONNÉ | Claude (agent) | `feature/final99-p09-d` | #940 | 16 écrans × 390/768/1440 en CI, axe WCAG 2.2 A/AA, masquage, artefact `ui-gallery-captures` 14 j. Panneau Smart Wheel non capturé (aucun capteur dans `seed-fictif`) |
| P10-A Isolation RBAC/RLS | FUSIONNÉ | Claude (agent) | `feature/final99-p10-a` | #942 | balayage généré par la matrice (inter-site, inter-tenant, listes, identifiants en corps, escalade), RLS forcée vérifiée sur 121 tables. Défaut élevé corrigé : quarantaine GPS lisible depuis un autre site. Restes : mining 403 au lieu de 404, audit absent à la création de contrats |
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
| `backend/app/iot/review_decision.py`, `backend/tests/test_iot_review_decision*.py`, `frontend/src/pages/IoTRegistryPage.tsx`, panneau de revue | P01-B (#941) | fusion ou abandon de #941 |
| `backend/alembic/versions/0106_*` (tête Alembic) | P01-B (#941) | fusion ou abandon de #941 |
| `backend/app/iot/machine_auth.py`, `wheel_ingestion_service.py`, `measurements.py`, `tpms_request.py` | P04-C (#943) | fusion ou abandon de #943 |
| `docs/roadmap/FINAL99_REGISTRY.md` | coordinateur | permanent |
