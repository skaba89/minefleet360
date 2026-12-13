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
| P01-B Workflow industriel | FUSIONNÉ (lot partiel) | Claude | `feature/final99-p01-b`, `-p01-c-completion` | #941, #945 | réaffectation, clôture justifiée, migration 0106, réaffectation à autrui depuis l'interface. Reste : échéances et escalade (délais à arbitrer), notifications (aucun canal) |
| P01-C Concurrence et historique | FUSIONNÉ | Claude (agent) | `feature/final99-p01-c-completion` | #945 | état courant calculé sur tout l'historique, troncature annoncée, rejeu après révocation corrigé. Fusionné `0244a6e6` par le propriétaire. Reste : une anomalie ouverte depuis plus longtemps que la période affichée sort de l'écran IoT |
| P01-D Qualification E2E | NON COMMENCÉ | — | — | — | parcours navigateur complet ; dépend de #946 |
| P02-A Audit migration 0104 | FAIT (analyse) | Claude | — | — | 2 écarts : site de décision non lié à l'événement ; affectataire/acteur sans FK tenant vers `user_account`. RLS SELECT/INSERT et trigger append-only présents |
| P02-B Migrations additives | FUSIONNÉ | Claude | `feature/final99-p02-b` | #937 | 0105 fusionnée `87a66fd` ; 0106 dans #941 |
| P02-C Optimisation SQL | CI VALIDÉE | Claude | `feature/final99-p02-c-iot-sql` | #950 | plan générique figé après une dizaine d'appels : observations 31 j de 497 à 27 ms (p50, 1,07 M de mesures synthétiques). Réglage global à toute l'API. Reste : mesures sous concurrence, autres modules, tour de contrôle à grand volume |
| P02-D Préservation des données | EN TEST (partiel) | Claude | `-p02-b`, `-p01-b`, `-p11-b-restore-integrity` | #937, #941, #951 | allers-retours 0105 et 0106 ; contenu comparé après restauration dans #951. Pas encore exercé sur staging |
| P03-A Centre d'alertes unifié | CI VALIDÉE | Claude (agent) | `feature/final99-p03-a-control-tower` | #948 | 7 sources en lecture seule, droits du module d'origine. Reste : échéances préventives, pneus, documents, actions HSE, quarantaine GPS ; 1,2 à 1,7 s pour 23 007 signaux fictifs |
| P03-B à P03-D | NON COMMENCÉ | — | — | — | à bâtir sur #948 |
| P04-A Ingestion complète | CI VALIDÉE | Claude | `feature/final99-p04-a-http-ingestion` | #946 | `POST /iot/telemetry/tpms`, désactivée par défaut, seuils obligatoires à l'activation. Reste : TPMS seulement ; aucun matériel physique |
| P04-B Associations temporelles | NON COMMENCÉ | — | — | — | — |
| P04-C Sécurité machine | FUSIONNÉ (#943) puis CI VALIDÉE | Claude | `feature/final99-p04-c`, `-p04-a-http-ingestion` | #943, #946 | #946 ajoute la route et l'émission, la rotation et la révocation des identifiants. Reste : écran d'administration, arbitrage HSE sur les sociétés suspendues |
| P04-D Adaptateurs industriels | BLOQUÉ (partiel) | — | — | — | qualification physique sans équipement ni spécification constructeur |
| P05-B Qualité des données | PR OUVERTE | Claude | `feature/final99-p05-b-data-quality` | #952 | 6 contrôles en lecture seule, sans score. Partiel : pas d'écran, d'historique ni de seuils par client |
| P05-A, P05-C, P05-D | NON COMMENCÉ | — | — | — | — |
| P06-A Analyse statistique | NON COMMENCÉ | — | — | — | réutiliser `persisted_sensor_deviation` |
| P06-B Maintenance prédictive | BLOQUÉ | — | — | — | critères de sortie (jeu physique représentatif, labels approuvés) tous `NOT_RUN` dans `docs/ops/C1_PREDICTIVE_DATA_READINESS.md` |
| P06-C, P06-D | NON COMMENCÉ | — | — | — | aucune décision automatique de sécurité physique |
| P07-A à P07-C | NON COMMENCÉ | — | — | — | — |
| P07-D Résilience réseau | BLOQUÉ (partiel) | — | — | — | Android physique absent |
| P08-A à P08-D | NON COMMENCÉ | — | — | — | — |
| P09-A, P09-B Audit et design system | CI VALIDÉE | Claude (agent) | `feature/final99-p09-b-premium-ui` | #947 | onglets entiers à 390/768/1440 px, états vides et d'erreur homogènes |
| P09-C | NON COMMENCÉ | — | — | — | — |
| P09-D Responsive et galerie | FUSIONNÉ, extension CI VALIDÉE | Claude (agent) | `feature/final99-p09-d`, `-p09-b-premium-ui` | #940, #947 | 16 écrans en CI, 24 avec #947. Panneau de revue des roues vide : aucune mesure physique fictive n'est créée |
| P10-A Isolation RBAC/RLS | FUSIONNÉ (#942), restes CI VALIDÉE | Claude | `feature/final99-p10-a`, `-p10-a-residuals` | #942, #949 | #949 : 404 hors portée dans le module minier, fuite d'existence d'un engin corrigée, audit de 15 écritures |
| P10-B Sécurité applicative | NON COMMENCÉ | — | — | — | — |
| P10-C Protection GitHub | BLOQUÉ (lecture partielle) | Claude | — | — | constats ci-dessous ; modification = décision du propriétaire |
| P10-D Confidentialité | BLOQUÉ (partiel) | — | — | — | revue juridique guinéenne absente |
| P11-B Restauration | CI VALIDÉE (partie locale) | Claude | `feature/final99-p11-b-restore-integrity` | #951 | contenu restauré comparé à la source ; altération d'une seule ligne détectée. Reste : coffre distant réel, second serveur, RPO/RTO |
| P11-A, P11-C, P11-D | BLOQUÉ | — | — | — | accès et autorisation staging/OVH non fournis |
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

Les réservations de #941 et #943 sont levées : les deux PR sont fusionnées.

| Fichier | Réservé par | Jusqu'à |
|---|---|---|
| `backend/app/iot/` (routes et identifiants), `backend/app/core/config.py` | #946 | fusion ou abandon |
| `backend/app/control_tower/`, `frontend/src/components/Layout.tsx` | #948 | fusion ou abandon |
| `frontend/src/styles.css`, composants partagés | #947, #948 | fusion ou abandon |
| `backend/app/core/db.py` | #950 | fusion ou abandon |
| `infra/deploy/verify-restore.sh`, `.github/workflows/ci.yml` | #951 | fusion ou abandon |
| Migration 0107 | personne : numéro libre, révise 0106 | — |
| `docs/roadmap/FINAL99_REGISTRY.md` | coordinateur | permanent |

## Phase 3 — transmission (13 décembre 2026)

Base : `main` = `0244a6e6` (#945). Tête Alembic 0106 ; aucune PR ouverte n'ajoute de migration.

Les sept PR #946 à #952 ont été assemblées sur `0244a6e6` dans un arbre jetable : 125 tests backend ciblés, Vitest 486/486, ruff, mypy et tsc réussis. La suite backend complète et les parcours navigateur n'ont pas été lancés sur cet assemblage, seulement sur chaque PR.

Conflits attendus : uniquement les fichiers générés (`ROLE_PAGE_ACTION_MATRIX.md`, `permissions.generated.ts`). Ordre conseillé : #949, #950, #951, #947, #946, #948, #952.

**Après chaque fusion**, sur les branches restantes : intégrer `main` par fusion (jamais de force-push), puis régénérer depuis `backend/` :

```bash
python ../scripts/gen_permissions.py
python ../scripts/generate_role_route_matrix.py
python ../scripts/export_openapi.py --output /tmp/openapi.json
(cd ../frontend && npx openapi-typescript /tmp/openapi.json -o src/api/schema.d.ts)
```

**Piège des tests** : réinitialiser la base `*_test` avant une suite. Une révision minière `APPROVED` restante fait refuser le downgrade de la fixture et produit des centaines d'erreurs sans rapport avec le code.

**Décisions du propriétaire**
1. Fusion des PR #946 à #952, toutes en brouillon sauf #946.
2. Réception des mesures IoT quand une société est suspendue (avis HSE).
3. Seuils de roue approuvés, nécessaires pour activer la route IoT.
4. Délais d'échéance et d'escalade des anomalies.
5. Réglages GitHub du chapitre P10-C.

**Prochaine action** : fusionner #946 et #948, puis écrire le parcours navigateur P01-D.

Score officiel inchangé : **86/100**. Verdict inchangé : **NO-GO commercial**, les 8 conditions terrain n'étant pas exécutées.
