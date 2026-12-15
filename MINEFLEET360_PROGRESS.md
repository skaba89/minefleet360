# MINEFLEET360_PROGRESS.md

**Mise à jour du 27 novembre 2026.** Prévalidation technique du réseau minier.
Branche principale examinée à `f2009230` après les fusions #592, #591 et #593.

> Document de continuité : réutiliser en début de chaque session pour éviter doublons et pertes de contexte. Méthode : chaque affirmation est classée **Vérifié** (exécuté/constaté ici), **Présent non validé** (dans main mais non exécuté ici), **Partiel**, **Absent** — complété par un cinquième état **Bloqué** (prêt, en attente d'une autorisation humaine) ; classification complète dans `docs/audit/AUDIT_PHASE_ZERO_2026-11-26.md`.

> **15 décembre 2026** : FINAL99 phase 7 sur `main` `cedd11c7` (#1002). #1003 à #1010 fusionnées (`main` `6a7969ed`, Alembic 0111, 9/9), #1011 et #1012 en brouillon, rien de déployé. État par lot dans `docs/roadmap/FINAL99_REGISTRY.md`, ordre de fusion et décisions 13 à 22 dans `docs/audit/TRANSMISSION_CLAUDE_2026-12-15.md` (score 86/100 et verdict inchangés).

> **14 décembre 2026** : FINAL99 phase 6, `main` à `2a5d5ace`. #936 à #990 et #992 à #996 fusionnées, rien de déployé. État par lot dans `docs/roadmap/FINAL99_REGISTRY.md`, décisions attendues dans `docs/audit/TRANSMISSION_CLAUDE_2026-12-14.md` (score 86/100 et verdict inchangés).

> **1er décembre 2026** : réconciliation sur `19b3cd21` et matrice d'audit dans `docs/audit/RECONCILIATION_2026-12-01.md` (score et verdict inchangés).

---

## 1. Dernier commit analysé

Historique de la passe précédente à `c2ed25d3` — merge #592 (référentiel versionné des profils techniques miniers), 27 nov 2026. Clone local neuf à jour (sandbox recyclée : re-clonage + venv refaits, aucun artefact produit perdu — le dépôt et `download/` sont les seules sources de vérité). Journées 26-27 nov analysées : #545→#547 (benchmark GPS, harnais contractuel, SSE sous trafic), #562 (phase 2 GPS close + simulateur §1.3), #572 (dispatch, flake diagnostiqué), #575 (drapeaux qualité GPS), #578→#592 (dispatch minier : traçabilité tronçons, restrictions de circulation et dimensionnelles, gabarits, pentes directionnelles, prévisualisations, profils techniques versionnés).

## 2. État des PR et CI

- **Fusions constatées**. #592 à `c2ed25d3`, #591 à `388f348`, puis #593 à `f2009230`.
- **main `c2ed25d3` : 9/9 verte** (backend, tenant-isolation, demo-journeys, ops-monitoring, frontend, browser-smoke, SAST, secret scanning, backup-restore) — vérifié par API GitHub le 27 nov.
- **Incident « PR en erreur » du 27 nov** : job `tenant-isolation` rouge sur #572 — test e2e `hse-inspection-offline.spec.ts:154` (chromium) en timeout 30 s sur un bouton après `reload()` hors ligne. Croisement : même job déjà rouge sur `main@5daf68f0` sur un AUTRE test (`hse-offline.spec.ts:138`), repassé sans correctif entre-jeu → **flake e2e hors-ligne chromium**, code dispatch non impliqué. Le job a été repris (rerun 403 « already running » : déjà en reprise) et est **revenu success** : #572 9/9 puis fusionnée. Journal complet téléchargé via `curl -L` (le contournement de la redirection Azure du 26 nov a fonctionné). Diagnostic consigné sur la PR ([commentaire](https://github.com/skaba89/minefleet360/pull/572#issuecomment-7216377067)) avec suggestion de stabilisation (attendre l'élément avec `expect(...).toBeVisible()` tolérant après reload au lieu d'un `click()` strict à 30 s).
- Bilan flake cumulé : **4 occurrences en 2 jours** (26 nov Android ×2, 27 nov chromium ×2) — seuil de récurrence défini en §9 du 26 nov **atteint** : le remède outillé (retry ciblé + diagnostic d'étape persisté) est en backlog au flux propriétaire.

## 3. Inventaire mesuré (extraction réelle du code, 27 nov, sur `c2ed25d3`)

| Périmètre | Valeur mesurée (méthode) |
|---|---|
| Modules backend (`app/`) | **23** (ls) — 19 au 26 nov : +dispatch étendu, fleet profils techniques, iot |
| Routes (@router décorateurs) | **222** (grep) — méthode ≠ OpenAPI (216 le 26 nov) ; extensions dispatch d'hier+aujourd'hui |
| Tests backend | **165 fichiers / 648 fonctions `test_`** (find/grep) — 152/602 au 26 nov |
| Specs Playwright | `frontend/e2e/*.spec.ts` : 28 au 26 nov (non re-mesuré) ; `e2e-field/` : **5 specs = 28 tests terrain** (comptés dans les logs CI) |
| Migrations Alembic | tête **`0088`** (mining_vehicle_profile) — 0077 au 26 nov ; 0084 = drapeaux qualité GPS |
| Rôles / RBAC | 14 rôles / 22 scopes au 26 nov (non re-mesuré) |
| Tables / RLS / triggers | 110 / 92 / 153 au 26 nov (non re-mesuré) |
| Workflows CI | 5 + dependabot 5 écosystèmes (au 26 nov, inchangé à connaissance) |
| Docker Compose prod | 6 services (au 26 nov, inchangé à connaissance) |
| Offline champ | outbox + Idempotency-Key : HSE incidents+inspections, relevés, pannes/OT, missions, carburant, pesée (inchangé ; suites offline e2e-field vertes en CI) |

Suite backend complète en local : **non exécutée le 27 nov** (pas de PostgreSQL dans le sandbox recyclé ; la validation DB est la charge de la CI, verte).

## 4. Modules — état par domaine

Classification complète (20 périmètres, 5 états) : **`docs/audit/AUDIT_PHASE_ZERO_2026-11-26.md`** (réévaluer à la prochaine passe de grille). Changements depuis le 26 nov :

- **Vérifié (nouveau)** : **drapeaux de qualité GPS §1.3** `late`/`clock_skew_suspect` évalués à l'ingestion, seuils configurables, 4 scénarios par vraie API avec attente réelle (#575, 0084) ; **simulateur service-level §1.3** 5 scénarios (#562) ; **harnais contractuel d'adaptateurs** 13 tests (#546).
- **Présent non validé (nouveau, terrain)** : **dispatch minier réseau** — fermetures de pistes, restrictions directionnelles/dimensionnelles, gabarits, pentes, prévisualisation d'itinéraires, profils techniques versionnés (#569→#592) : en CI verte, aucune validation terrain.
- **Écarts GPS restants (§1.5)** : conservation brute `telematics_raw_event` (rétention : avis juriste requis). Les deux autres écarts §1.3 sont clos : recalcul des états après tardif (politique « la mesure la plus récente fait foi », transitions chronologiques, cycle SIGNAL_LOST au temps mesuré — contrat matérialisé par `test_gps_late_state_contract.py`, #622) ; quarantaine de l'horodatage futur tracée hors rétention (#621, 0094).

### Matrice de reprise du 27 novembre

| Module | Fonctionnalité | État | Preuve | Écart | Priorité | Action |
|---|---|---|---|---|---|---|
| Dispatch | Lecture cohérente et prévalidation du brouillon | COMPLET ET VÉRIFIÉ (DEV) | Lot fusionné ; 70 tests ciblés dont deux parcours PostGIS | Recette terrain | P1 | Recette terrain sur staging (cahier #628, scénario 1) |
| Dispatch | Rapport persistant, revues technique et HSE | COMPLET ET VÉRIFIÉ (DEV) | 30 tests miniers verts (29 nov) : record avec preuve d'état → revues TECHNICAL/HSE 4 yeux, chaque étape une fois, sources verrouillées dans la transaction → publication + gel du graphe | Recette terrain | P1 | Recette terrain du cycle complet sur staging (cahier #628, scénario 6) |
| Flotte | Profils techniques versionnés | COMPLET ET VÉRIFIÉ (DEV) | #592 et #620 : approbation 4 yeux avec justification et échéance, profil expiré rejeté, résolveur avec repli (5 tests dédiés, 29 nov) | Recette terrain | P1 | Recette terrain du cycle d'approbation (cahier #628, scénario 3) |
| GPS | Gestion des événements tardifs et futurs | COMPLET ET VÉRIFIÉ (DEV) | #575, #621 (0094) et #622 (contrat d'états) ; dossier de décision juriste prêt (#627 : loi L/2016/037/AN identifiée avec sources, Q1-Q7, DDL candidat documenté non déployé) | Conservation brute §1.5 | P1 | Avis juriste sur `docs/audit/LEDGER_BRUT_RETENTION_OPTIONS.md` ; recette GPS (cahier #628, scénarios 4-5) |
| Exploitation | Restauration depuis un coffre externe réel | BLOQUÉ | Protocole de restauration et dossier GO/NO-GO ; modèle de rapport publié (#626 : `docs/ops/DISASTER_RECOVERY_EVIDENCE.md`, cibles RPO/RTO proposées à figer par l'exploitant) | Exercice sur coffre réel et RPO/RTO à mesurer | P0 | Exécuter le protocole (14 contrôles) et remplir le rapport R1 |
| Mobile et GPS | Qualification terrain | BLOQUÉ | Protocoles Android et traceur du dossier QA ; cahier de recette GPS prêt (#628, scénarios 4-5) pour les essais dès qualification | Appareils, modèle et firmware à qualifier | P0 | Essais sur équipements identifiés |

## 5. Preuves exécutées (27 et 29 nov)

1. **Sync double** (matin + après-midi) : main 9/9 ×2, aucune PR en erreur à l'instant vérifié.
2. **Diagnostic flake #572 complet** : logs job récupérés (curl -L), croisement avec l'échec main@5daf68f0, reprise auto confirmée, retour 9/9, commentaire de diagnostic posté sur la PR — code dispatch innocenté.
3. **#575 drapeaux qualité** (fusionnée le 27 nov) : réglages `gps_late_threshold_seconds`/`gps_clock_skew_tolerance_seconds` bornés, colonnes 0084, calcul dans la transaction d'ingestion, 4 scénarios API attente réelle, CI 9/9 ; distinction documentée avec `negative_skew_count` de `/gps/metrics`.
4. **Inventaire re-mesuré** (§3) et **document de continuité mis à jour** (ce fichier, via PR).
5. **29 nov — écart GPS §1.3 clos** : #621 quarantaine de l'horodatage futur tracée hors rétention (migration 0094), puis #622 contrat du recalcul des états après tardive (`test_gps_late_state_contract.py` : la mesure la plus récente fait foi, transitions au temps mesuré, cycle SIGNAL_LOST au `max(opened_at, recorded_at)`, balayage désormais testé) ; suite complète locale **7 116 passés / 0 échec** ; CI 9/9 sur les deux fusions.
6. **29 nov — matrice réconciliée par preuve** : la ligne « Rapport persistant, revues technique et HSE » (marquée ABSENT depuis le 27 nov) était **clos par le code mais pas par la preuve** — chaîne vérifiée bout en bout par **35 tests miniers verts** : enregistrement du rapport avec preuve d'état et tolérance qualifiée, revues TECHNICAL (OPS_MANAGER) et HSE (rôle assorti, chaque étape une fois, sources verrouillées dans la transaction, rejet documenté et audité), publication et gel du graphe ; approbation du profil 4 yeux avec justification et échéance. Lignes 50-52 corrigées en conséquence : tous les items restants de la matrice (coffre réel, qualification terrain, avis juriste §1.5) sont bornés par une autorisation ou un input humain.
7. **29 nov — artefact documenté** : le fixture `database` dégrade la base de test à `base` avant chaque module ; sur une base **peuplée** par une suite précédente, le downgrade viole `mining_route_revision_status_check` (statuts introduits par les migrations récentes). Réinitialiser la base entre suites indépendantes (`scripts/reset-test-db.sh`) — usage, pas un défaut produit.
8. **29 nov — exécution parallèle de trois lots sans régression ni conflit** : trois branches disjointes (fichiers non chevauchants) poussées depuis la même tête main — #626 modèle de rapport R1 (`docs/ops/DISASTER_RECOVERY_EVIDENCE.md`, cibles RPO/RTO proposées à figer), #627 dossier de décision rétention §1.5 pour l'avis juriste (`docs/audit/LEDGER_BRUT_RETENTION_OPTIONS.md`, loi L/2016/037/AN identifiée avec sources réelles, DDL candidat **non déployé**), #628 cahier de recette terrain des lots clos (`docs/qa/RECETTE_TERRAIN_LOTS_RECENTS.md`, 6 scénarios mappés sur les preuves CI) — **CI 9/9 sur chacune, fusions séquentielles sans un seul conflit** ; les PRs Dependabot #624/#625 (httpx 0.29.0, groupe npm) sont signalées mais **non fusionnées** : changement de dépendances = revue séparée.
9. **30 nov — second tour parallèle : cinq lots, zéro conflit, deux découvertes par preuve** — #630 positionnement AFTECH (concurrent réel identifié, 8 auto-descriptions datées, accès direct anti-bot consigné), #631 dossier d'arbitrage réceptions/inventaires hors ligne (option C « événement » recommandée, rien d'implémenté), #632 brouillon de notice de confidentialité GPS pour le juriste (Q6), #633 câblage CI des specs hors §6 ; Dependabot #624/#625 fusionnées sur preuve (suite complète 7 116/0 sur la tête exacte httpx 0.29). **La CI a révélé une dérive silencieuse** : `mfa.spec.ts` (hors CI depuis longtemps) était cassé par deux évolutions d'interface successives — corrigé partiellement (`exact: true`) puis laissé hors CI avec les deux défauts documentés ; l'audit « 28 specs hors CI » a fait son travail.
10. **30 nov — troisième tour parallèle : trois lots, zéro conflit, une règle de discipline tenue** — #635 réparation de `mfa.spec.ts` : la cause racine du 2ᵉ défaut identifiée dans le source (le chargeur générique « Chargement… » de `SectionState` porte aussi `role=status`), correctif `p[role="status"].success` unique par construction — puis la **CI de la réparation a révélé un 3ᵉ défaut** (après connexion en deux étapes, le lien « Sécurité » n'est pas trouvé : shell complet non garanti tant que la page de connexion affiche elle-même le succès) ; le recâblage a été **retiré conformément à la règle pré-commitée**, les deux correctifs réels restent livrés ; #636 vérification datée du marché mine et guinéen (marché FMS établi confirmé ; nuance — Geotab publie une offre mine dédiée ; marché guinéen actif, « pas de concurrent en Guinée » reste interdit) ; #637 cahier de recette étendu (scénarios 7-8-9, dont le MFA en usage réel).
11. **30 nov — quatrième tour : le 3ᵉ défaut résolu par exécution locale réelle, mfa recâblé — 27/28 specs en CI (#639)** — pile e2e locale reconstruite à l'identique du job CI (PostgreSQL+PostGIS local :5433, API éphémère :8000, `seed-fictif`, vite :5173, Chromium) : le snapshot Playwright à l'échec montre **le shell connecté avec le lien « Sécurité » présent** — le vrai coupable était la ligne 43, un heading « **Bonjour** » que **plus aucun composant ne rend** (la CI cadrait le clic suivant, ligne 46) ; correctif : remplacer l'assertion par le marqueur réel du shell connecté (« Mon espace », bloc utilisateur du Layout, unique) ; **preuve locale : run complet vert en 36 s sur base fraîche** (activation → deux étapes → codes erronés refusés → désactivation, état restauré) ; recâblage restauré et **CI 9/9 avec la spec en CI** — les trois sélecteurs sont uniques par construction (`exact:true`, `p[role="status"].success`, « Mon espace »), aucun masquage.

## 6. Tests — réussis / échoués / non exécutés

- **Réussis** : CI 9/9 sur main `c2ed25d3` et #591 ; suites offline e2e-field 28/28 (dans CI #575) ; ruff 0 erreur (5 fichiers #575) ; harnais contractuel 13/13 ; réglages Settings vérifiés par lecture (10 s/2 s en test). **29 nov** : 35 tests miniers verts (rapport/revues/publication/verrous/permissions/preview PostGIS/approbation profil) ; suite backend complète locale **7 116 passés / 0 échec** (PostgreSQL local) ; ruff et mypy 0 erreur.
- **Échoués (puis résolus)** : flake e2e chromium hors-ligne sur #572 (job repris, 9/9) — cf. §2.
- **Non exécutés** : **30 nov — 27/28 specs Playwright en CI** (24 + administration, saisie (#633) et **mfa réparée et recâblée (#639, preuve CI 9/9)** ; `ui-gallery` reste manuel **par conception** — captures d'écrans, dossier local). Historique de la réparation mfa : trois défauts de dérive révélés par la CI puis l'exécution locale — navigation ambiguë (`exact: true`), doublon `role=status` (`p[role="status"].success`, cause racine : le chargeur `SectionState` porte aussi ce rôle), heading « Bonjour » disparu de l'interface (« Mon espace » à la place) — **tout est corrigé et la spec est de retour en CI** (`docs/qa/SPECS_HORS_CI_AUDIT.md`) ; tests de charge GPS/SSE (instruments prêts : `scripts/gps/benchmark_*.py` — bornés staging autorisé) ; restauration sur coffre externe (R1).

## 7. Score de maturité et verdict (repris, non réinventé)

- **Score officiel : 86/100** (grille imposée, réévaluation du 17 nov, PR #471). Grilles annexes datées : 75,5/100 maturité métier interne (`docs/MATURITY_SCORECARD.md`, 13 nov) ; 84/100 préparation commerciale (`docs/audit/COMMERCIAL_READINESS_CURRENT.md`, 13 nov). Pas de nouvelle passe de grille depuis — ne pas citer ces chiffres sans leur date.
- **Verdict officiel** (`docs/qa/GO_NO_GO.md`) : **NO-GO commercialisation industrialisée ; GO conditionnel pilote fermé** — les 8 prérequis terrain restent **aucun exécuté**.
- Effet de l'itération 27 nov : traçabilité de fraîchette GPS renforcée (drapeaux requêtables), dispatch minier enrichi en CI, flake outillé en diagnostic — ne lève aucun prérequis terrain → **score maintenu à 86, verdict maintenu**.

## 8. Comparaison avec le marché (qualitative, sans invention)

- Inchangé vs le 26 nov, **vérifié daté le 30 nov** (`docs/audit/MARCHE_MINE_VERIFICATION_2026-11-30.md`, #636) : pas de moteur d'optimisation ni d'intégration OEM face à Komatsu/Cat/Wenco/Hexagon/Pitram (marché FMS établi et documenté) ; pas de télématique multi-constructeurs industrialisée face à Samsara/Geotab/Powerfleet — **nuance : Geotab publie une offre mine dédiée** ; le marché guinéen est actif (Simandou) — présumer des concurrents locaux potentiels.
- Différenciateur renforcé : la fraîchette réelle des positions devient requêtable (`late IS NOT TRUE`) avec horodatages jamais corrigés — argument terrain pour la connectivité intermittente des mines (souterrain, zones blanches), démontré par tests à attente réelle.
- AFTECH : **dossier daté publié le 30 nov** (`docs/audit/AFTECH_POSITIONNEMENT_2026-11-30.md`, #630) — concurrent réel : télématique flotte + carburant + caméras IA embarquées + jaugeage automatique, sept pays africains depuis 2009 (faits = auto-descriptions du site indexées, accès direct bloqué) ; restent interdits d'affirmation : comparaison chiffrée et « absent de Guinée » (vérification terrain requise).

## 9. Risques et blocages

1. **Flake e2e hors-ligne : remède vérifié EN PLACE (30 nov, par audit)** — `playwright.field.config.ts` porte `retries: process.env.CI ? 2 : 0` (l'étape flaky Android+chromium est couverte) et le diagnostic d'étape est persisté (#619). La config principale garde `retries: 0` par politique anti-masquage. Récurrence à surveiller ; aucune nouvelle régence du 27 nov au 30 nov constatée en CI.
2. **Cutover staging réel** : prêt, verrouillé sur approbation (`docs/ops/PLAN_CUTOVER_VPS.md`) ; **le VPS `~/minefleet360` n'est pas un dépôt git** — plan d'alignement en 4 étapes prêt, étape ④ verrouillée.
3. R1 (copie hors machine) toujours absente — prérequis GO pilote.
4. A3 cosign sauté sur VPS ; ST-07 non installées ; A6 manuelle restante.
5. Aucun des 8 prérequis terrain GO pilote exécuté.
6. **Jeton GitHub transmis par chat : à révoquer après la session** (principe ROTATION_SECRETS.md).
7. **Rétention du futur ledger brut §1.5 : avis juriste requis** avant implémentation (chantier suivant du §1.3) — le dossier de décision est prêt (#627) : répondre aux Q1-Q7 et fixer la durée.
8. **PRs Dependabot #624/#625 : fusionnées le 30 nov par preuve** — #624 (httpx 0.28.1 → 0.29.0, dev) : CI 9/9 sur sa tête **+ suite backend complète exécutée localement sur la tête exacte avec le bump : 7 116 passés / 0 échec** ; #625 (groupe npm minor-patch) : CI 9/9 sur son bump exact. La règle « bump mineur ≠ sans risque » est respectée : la fusion a suivi la preuve d'exécution.

## 10. État DEV / REC / PROD

- **DEV** : clone neuf `c2ed25d3` + venv refaits (27 nov) ; reconstruisible en ~10 min après recyclage (scripts persistés).
- **REC (staging OVH)** : rc.6 en service ; **staging opérationnel** (état rapporté par la session de déploiement du 27 nov) : `https://minefleet.51-75-248-4.sslip.io` health 200 via Caddy, admin plateforme créé, seed démo validé (26 contrôles, données 100 % virtuelles, seed 42), `staging-reset.sh` sur main, validation sur base candidate isolée (#532). **Suivre main : construire la rc suivante (étape ④ du plan, verrouillée)**.
- **PROD** : **inexistante** — conforme au verdict.

## 11. Prochaine action prioritaire

1. **Recette terrain (humain)** des lots clos en CI : cycle dispatch rapport → revues 4 yeux → publication, et cycle d'approbation du profil technique ; puis revue et recette des items marqués COMPLET ET VÉRIFIÉ (DEV).
2. **Approbation humaine** des étapes ①-④ du plan VPS (`docs/ops/PLAN_CUTOVER_VPS.md`) ; aligner `~/minefleet360` sur git selon le plan en 4 étapes.
3. **GPS, après décision sur la rétention** : tranche suivante du §1.3 — **conservation brute `telematics_raw_event`** (ledger d'ingestion avec issue de traitement, rétention courte par défaut, purge tracée ; prépare la quarantaine de l'horodatage futur ; bornée par l'avis juriste sur la rétention). **Instruments prêts (30 nov)** : dossier de décision #627 (Q1-Q7) et brouillon de notice de confidentialité (#632, Q6) — l'avis juriste n'a plus qu'à trancher et rédiger.
4. Flake e2e hors-ligne : remède vérifié en place (§9.1, 30 nov) — récurrence à surveiller. **Réparation de `mfa.spec.ts`** : **CLOSE** — trois défauts corrigés (dont le 3ᵉ par exécution locale réelle) et la spec recâblée en CI par #639 (27/28, preuve CI 9/9) ; la recette terrain rejoue le parcours avec une vraie application d'authentification (cahier, scénario 9).
5. Arbitrage restant : réceptions/inventaires carburant hors ligne (écritures de stock) ou retour au protocole pilote — **dossier d'arbitrage prêt** (#631 : option C « événement » recommandée, garde-fous non négociables, tranchage en deux tranches).
6. **Révoquer le jeton GitHub transmis par chat.**
