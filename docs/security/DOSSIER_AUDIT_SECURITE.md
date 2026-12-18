# Dossier pour l'audit de sécurité indépendant — MineFleet 360

Préparé le 18 décembre 2026 (mission FINAL99 P9-25), base `main@ef453f86`. Ce dossier **prépare** un audit
indépendant : il ne le remplace pas et ne vaut pas attestation. Rien de ce qui suit n'a été vérifié sur une
instance réelle (recette, démonstration, production) ; toutes les preuves citées sont des tests automatisés sur
PostgreSQL jetable, des tests unitaires ou la lecture du code. Données entièrement fictives.

Suite (P11-21, 18-12) : [dossier remis à l'auditeur externe](DOSSIER_AUDIT_EXTERNE.md), qui couvre aussi
cockpits, rapports, data marts, purges et API analytique.

Documents liés, à lire avec celui-ci : [modèle de menaces](../MENACES_ET_CONTROLES.md),
[registre des risques ouverts](OPEN_RISKS.md), [matrice RBAC](../MATRICE_RBAC.md),
[passerelle IA](../AI_GATEWAY.md), [qualité des données](../DATA_QUALITY.md),
[rotation des secrets](../ops/ROTATION_SECRETS.md), audits antérieurs dans [docs/audit](../audit/).

## 1. Périmètre

| Dans le périmètre | Hors périmètre (non examiné ici) |
|---|---|
| API FastAPI `backend/app` (monolithe modulaire), base PostgreSQL/PostGIS et ses migrations Alembic | Hébergement réel (VPS, proxy TLS, pare-feu, sauvegardes hors site en conditions réelles) |
| Isolation multi-société (RLS) et droits par site, IDOR, oracles d'existence | Traceurs GPS physiques, passerelles TPMS réelles, réseau terrain |
| Application web React (PWA), caches locaux du navigateur, déconnexion sur appareil partagé | Application mobile native (non livrée), essais iPhone/Android physiques |
| Ingestion machine HTTP (traceurs GPS, TPMS) et son journal | Passerelle DSIG AI Gateway elle-même (dépôt séparé) |
| Connecteur vers la passerelle IA (désactivé par défaut) | Conformité juridique guinéenne (avis d'un juriste requis, voir R04) |
| Secrets dans le dépôt, journaux applicatifs | Tests d'intrusion dynamiques, revue de l'infrastructure CI elle-même |

## 2. Architecture d'isolation (résumé vérifiable)

1. **Base de données — défense de dernier rang.** Chaque table d'une société porte `tenant_id NOT NULL`, la RLS
   **forcée** (`FORCE ROW LEVEL SECURITY`, applicable même au propriétaire) et la politique
   `tenant_isolation` créée par `app.apply_tenant_rls` (`USING` et `WITH CHECK` sur
   `tenant_id = app.current_tenant_id()`, migration 0001). Le contexte est posé par transaction
   (`set_config('app.tenant_id', …, true)`, `backend/app/core/tenancy.py`) : il disparaît au COMMIT/ROLLBACK.
   Sans contexte, `app.current_tenant_id()` vaut NULL et aucune ligne n'est visible. Le rôle applicatif
   `mf_app` n'est pas propriétaire et ne peut pas lever la RLS.
2. **Clés étrangères composites** `(tenant_id, id)` : une ligne d'une société ne peut pas référencer celle d'une
   autre, même par erreur applicative.
3. **Ajout seul** pour les journaux et historiques (trigger `app.tg_append_only`, droits `SELECT, INSERT`
   seulement) : audit, journal d'ingestion, anomalies et seuils de qualité, mesures TPMS.
4. **API — autorisation.** Une seule permission par route (`SecuredRoute`, `backend/app/authz/routing.py`),
   déclarée dans `authz_matrix.yaml` avec ses rôles et portées (`TENANT` ou `SITE`) ; la matrice génère les
   permissions du frontend et un test vérifie l'alignement. La portée par site est appliquée dans chaque service
   (`auth.scope.covers_site`).
5. **Oracle d'existence.** Hors périmètre (autre société, autre site, module non lu), une ressource est
   « introuvable » : même 404, même corps, que si elle n'existait pas. Un rôle sans la permission reçoit 403
   avant toute recherche, donc indépendamment de l'existence de la ressource.
6. **Navigateur.** Jeton d'accès en mémoire seulement ; jeton de rafraîchissement en cookie httpOnly (ADR-003).
   Les données locales hors ligne (file d'envoi IndexedDB, brouillons, profil terrain, kit d'inspection) sont
   rattachées à un couple (espace, compte) ; la déconnexion efface celles du compte et laisse en place celles
   des autres comptes de l'appareil (décision n° 12, tablette partagée).

## 3. Matrice des contrôles et preuves

Légende : **T** = test automatisé exécuté en CI ; **C** = constat par lecture du code ; **N** = non prouvé.

### 3.1 Isolation multi-société et droits par site

| Contrôle | Preuve | Type |
|---|---|---|
| Toute table est globale (liste fermée) ou sous RLS forcée avec politique et `tenant_id NOT NULL` | `backend/tests/test_database.py::test_dbt40_every_table_is_global_or_tenant_scoped_with_forced_rls` | T |
| Le rôle applicatif ne contourne pas la RLS | `test_database.py::test_dbt08_app_role_cannot_bypass_rls` | T |
| Tables de la phase 9 (0113, 0114) : RLS forcée, politique, trigger d'ajout seul, `mf_app` limité à `SELECT, INSERT` (ni UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER) | `backend/tests/test_security_p925_enterprise.py::test_new_phase9_tables_are_forced_rls_append_only_without_update_delete_grants` | T |
| Réconciliation d'ingestion : `SECURITY INVOKER`, `search_path` figé, rien sans contexte de société | même fichier, `…_without_update_delete_grants` et `test_reconciliation_without_tenant_context_reads_nothing` ; `test_ingestion_journal.py::test_reconciliation_en_lecture_seule_et_cli` | T |
| Journal d'ingestion : lecture et écriture impossibles pour une autre société, ajout seul même pour le propriétaire | `test_ingestion_journal.py::test_isolation_et_ajout_seul` | T |
| Anomalies de qualité : autre société, autre site, module non lu → même 404 que l'inexistant, sur lecture, responsables, transitions et affectations ; RLS sur les trois tables | `test_data_quality_anomalies.py::test_other_company_other_site_and_unread_module_look_missing` | T |
| Trajet GPS : autre société / autre site / inexistant → 404 identique ; 403 identique sans la permission ; aucune trace d'audit de lecture pour une lecture refusée | `test_security_p925_enterprise.py::test_gps_track_gives_the_same_404_for_foreign_other_site_and_missing_vehicles` ; zones étrangères exclues : `test_gps_track_intelligence.py` | T |
| Suggestions de dispatching : même 404 (société, site hors portée, inexistant), même 403 sans permission | `test_security_p925_enterprise.py::test_dispatch_suggestions_same_404_for_foreign_out_of_scope_and_missing_site` ; `test_dispatch_suggestions_ranking.py::test_no_gps_position_and_foreign_tenant_data_stay_out` | T |
| Analyses carburant : données limitées à la société et aux sites ; même 404 / même 403 | `test_fuel_analysis.py::test_analysis_stays_within_tenant_and_sites` ; `test_security_p925_enterprise.py::test_fuel_analysis_same_404_for_foreign_out_of_scope_and_missing_site` | T |
| Alignement matrice d'autorisations ↔ routes ↔ frontend | `test_authz_matrix.py`, `scripts/gen_permissions.py --check` (CI) | T |
| Parcours navigateur multi-société | job CI `tenant-isolation` (`.github/workflows/e2e-isolation.yml`) | T |
| Isolation sur une instance réelle (REC) | — | N (R03) |

### 3.2 Journaux et données sensibles

| Contrôle | Preuve | Type |
|---|---|---|
| Le secret d'un jeton de traceur n'apparaît ni dans les journaux (niveau DEBUG compris) ni dans le journal d'ingestion, message accepté, refusé ou non authentifié | `test_security_p925_enterprise.py::test_tracker_token_secret_never_reaches_logs_or_ingestion_journal` | T |
| Le journal d'ingestion ne garde qu'une empreinte SHA-256 du message (aucune colonne de charge brute ni de coordonnées) | même test + contrainte `ck_ingestion_journal_digest` (0113) | T |
| Une panne du journal ne journalise pas de valeur métier | `test_ingestion_journal.py::test_echec_du_journal_ne_change_pas_la_reponse` | T |
| Export CSV des anomalies sans nom de personne, journalisé | `test_data_quality_anomalies.py::test_csv_export_carries_lineage_without_names_and_is_audited` | T |
| Aucun appel de journalisation applicative ne formate un mot de passe, jeton ou clé | balayage `grep` du 18-12 sur `backend/app` (un seul résultat : `refresh_token_reuse`, qui ne journalise que l'identifiant de société) | C |

### 3.3 Passerelle IA

| Contrôle | Preuve | Type |
|---|---|---|
| Coupée par défaut ; aucun appel quand elle l'est | `test_ai_gateway.py::test_disabled_by_default_and_never_contacted` ; `.env.prod.example` : `MF_AI_GATEWAY_ENABLED=false` ; compose : `${MF_AI_GATEWAY_ENABLED:-false}` | T / C |
| Activation refusée au démarrage sans URL HTTPS (ou privée) et clé d'au moins 32 caractères | `test_ai_gateway.py::test_unsafe_configuration_is_refused_at_startup` ; `config.py` | T |
| Seuls des libellés fixes et des totaux partent (ni société, ni site, ni engin, ni identifiant) | `test_ai_gateway.py::test_summary_sends_totals_only_and_releases_the_database` ; `data_quality/summary.py` | T |
| Identifiant de corrélation aléatoire, sans rien de la société | `test_ai_gateway.py::test_request_id_is_random_and_carries_nothing_from_the_tenant` | T |
| Clé jamais journalisée, jamais suivie par une redirection, jamais rendue par les réglages | `test_wrong_key_gets_the_real_401`, `test_redirect_never_carries_the_key_elsewhere` ; `test_security_p925_enterprise.py::test_ai_gateway_key_is_never_rendered_by_settings` | T |
| Le frontend n'affiche « rédigé par un modèle » que si le serveur répond `source = "AI"`, ce qui exige l'activation et une réponse fidèle aux chiffres ; aucune clé ni variable IA dans le frontend | `DataQualityPage.test.tsx` ; `is_faithful` testé ; balayage du 18-12 (aucun `import.meta.env` hors `PROD`) | T / C |
| Échange réel avec la passerelle DSIG | — | N (serveur local simulé uniquement) |

### 3.4 Navigateur et appareil partagé

| Contrôle | Preuve | Type |
|---|---|---|
| File d'envoi hors ligne par compte ; jamais rejouée sous la session d'un autre ; quarantaine des données sans propriétaire certain | `frontend/src/lib/offlineSharedDevice.test.ts` | T |
| Déconnexion volontaire : brouillons, file, profil terrain, kit d'inspection du compte effacés ; ceux des autres comptes conservés ; inventaire annoncé = ce qui est effacé | `offlineLogout.test.ts`, `offlineLogout.inventory.test.ts` | T |
| Kit d'inspection jamais servi à un autre compte ou espace | `offlineInspectionKit.test.ts` ; `offlineAccountIsolation.p925.test.ts` | T |
| Profil terrain : liste blanche de champs, pas de jeton ; à place unique (B remplace A) | `offlineFieldProfile.test.ts` ; `offlineAccountIsolation.p925.test.ts` | T |
| **Corrigé P9-25** : le journal des tentatives de synchronisation (diagnostic iPhone, mémoire de l'onglet) est vidé à la déconnexion et à l'expiration de session ; avant, le compte suivant du même onglet lisait les heures et compteurs d'envoi du précédent | `offlineAccountIsolation.p925.test.ts` ; `lib/offlineLogout.ts` | T |
| Jeton d'accès jamais écrit dans `localStorage` / `sessionStorage` | `offlineAccountIsolation.p925.test.ts` ; `api/client.ts` | T |
| Comportement sur Safari iOS / Android réels (purge effective d'IndexedDB, éviction) | — | N |

### 3.5 Secrets et chaîne d'approvisionnement

| Contrôle | Preuve | Type |
|---|---|---|
| Balayage de l'historique Git | job CI `Secret scanning` (gitleaks) | T |
| SAST Python (gravité et confiance élevées) | job CI `SAST Python` (bandit) | T |
| Dépendances Python et npm | `pip-audit` et `npm audit --omit=dev --audit-level=high` (ci.yml), Dependabot | T |
| Balayage complémentaire du 18-12 (fichiers d'exemple, docs, tests) : aucune clé AWS, clé privée, jeton GitHub/Slack, JWT, clé de type `sk-`/`re_`/`sk_live_` ; fichiers `*.example` : valeurs vides ou libellés descriptifs | script de balayage hors dépôt, sortie masquée (aucune valeur affichée) | C |

## 4. Constats de la revue P9-25 (PR #1044 à #1053)

| # | Constat | Gravité | Suite |
|---|---|---|---|
| 1 | Journal des tentatives de synchronisation conservé en mémoire après déconnexion : lisible par le compte suivant du même onglet (heures, déclencheur, compteurs ; aucun contenu de saisie ni identifiant) | Faible | **Corrigé** dans `frontend/src/lib/offlineLogout.ts`, test Vitest |
| 2 | Clé de signature JWT fixe (64 caractères hexadécimaux) écrite en clair dans `.github/workflows/ci.yml`, étape « Contrat OpenAPI » (`MF_ENV: test`, usage exclusif d'export du schéma) | Faible (aucune valeur de production) | Non corrigé : fichier réservé. Proposition : la générer à l'exécution (`openssl rand -hex 32` vers `$GITHUB_ENV`) |
| 3 | Analyse carburant par engin : l'historique de consommation d'un engin du périmètre inclut ses ravitaillements sur d'autres sites, intervenant dans la médiane de référence (pas dans les lignes affichées) | Information (choix de conception, identique à la fiche de consommation) | À arbitrer par le propriétaire |
| 4 | Profil terrain à place unique : au démarrage hors ligne sans session, l'appareil propose le profil du dernier compte (nom affiché, sites) à quiconque le tient | Accepté par conception (décision n° 12) ; à confirmer par l'auditeur | Risque résiduel R-P925-2 |
| 5 | Ajouts #1045 à #1053 : RLS forcée, portée par site, 404 indiscernables, absence de secret dans les journaux — **aucun défaut trouvé** sur les points testés | — | Tests d'attaque ajoutés (section 3) |

## 5. Risques résiduels

| ID | Risque | Commentaire |
|---|---|---|
| R-P925-1 | Le contrôle de site est applicatif (`covers_site`) ; la RLS ne couvre que la société | Un oubli de contrôle de site dans une nouvelle route ne serait rattrapé par aucune barrière en base. Atténuation : tests IDOR par lot, revue. Pas de RLS par site. |
| R-P925-2 | Appareil partagé : profil terrain et données des autres comptes restent sur l'appareil | Pas de chiffrement applicatif d'IndexedDB/localStorage ; protection = verrouillage de l'appareil. |
| R-P925-3 | Fonctions `SECURITY DEFINER` existantes (hors phase 9) | Non réexaminées une à une dans ce lot. |
| R-P925-4 | Passerelle IA : fidélité vérifiée sur les nombres seulement, pas sur le sens | Le texte reste marqué « à relire, les totaux font foi ». |
| R03, R04 | Isolation sur instance réelle ; confidentialité GPS des conducteurs | Voir [OPEN_RISKS.md](OPEN_RISKS.md). |

## 6. Ce qui n'est pas testé

- Aucun test d'intrusion dynamique (fuzzing, scanner DAST, attaque de session réelle).
- Aucun essai sur instance réelle ni sur appareil physique pour la purge locale.
- En-têtes HTTP de sécurité, TLS et proxy : dépendent de l'hébergement, non vérifiés ici.
- Épuisement de ressources (déni de service applicatif) au-delà des limites de débit existantes ; la limite
  de débit sur l'ingestion machine n'a pas été mesurée sous charge réelle.
- Échange réel avec la passerelle IA DSIG (seul un serveur local simulé est utilisé).
- Toutes les routes anciennes n'ont pas un test « 404 identique au corps près » : seules celles de la phase 9
  examinées ici et les lots qui l'ont prévu.

## 7. Gouvernance des analyses et de l'IA : inventaire honnête

MineFleet 360 **n'entraîne ni n'exécute aucun modèle d'apprentissage automatique**. Les « analyses » sont des
règles déterministes et des statistiques descriptives ; le seul modèle de langage est externe (passerelle DSIG),
facultatif et coupé par défaut.

| Exigence | Existant | Manque |
|---|---|---|
| Registre des modèles | Aucun. Versions de méthode éparses : `METHOD_VERSION = "fuel-analysis-v1"` (`fuel/analysis.py`), `check_version` des contrôles de qualité et lignage figé des anomalies (0114), stratégie de référence du dispatching nommée (`BASELINE_STRATEGY`). Nom du modèle renvoyé par la passerelle affiché, non conservé. | Registre unique (méthode, version, paramètres, date de mise en service, responsable) ; conservation du modèle IA utilisé par synthèse. |
| Évaluation des modèles | Prévision carburant évaluée sur le passé (28 j d'apprentissage, 7 j de test, 2 à 4 essais) avec fourchette d'erreur renvoyée ; classement du dispatching comparé à une stratégie de référence ; contrôle de fidélité numérique du texte IA (`is_faithful`). | Jeu d'évaluation figé et versionné, critères d'acceptation signés par un exploitant, évaluation du texte IA au-delà des nombres. Les seuils restent des « valeurs de travail ». |
| Détection de dérive | Rien de dédié. Les écarts robustes (médiane, écart absolu médian) signalent des valeurs atypiques, ce n'est pas une surveillance de dérive de méthode. Historique et tendance des contrôles de qualité (`data-quality/history/trend`) utilisables comme indicateur indirect. | Suivi dans le temps de l'erreur de prévision, alerte de dégradation, comparaison périodique à la stratégie de référence. |
| Historisation des recommandations | Anomalies de qualité : cycle complet en ajout seul. Seuils : ajout seul, motivés. | Suggestions de dispatching **non conservées** (« rien n'est écrit ») ; suggestions de réapprovisionnement carburant et synthèses IA non conservées : impossible de rejouer ce qui a été proposé à une date donnée ni de mesurer l'écart entre suggestion et décision humaine. |

Rien de cette section n'est présenté comme fait ; les manques sont des décisions à prendre (section 8).

## 8. Questions pour l'auditeur

1. La séparation « RLS par société en base + portée par site applicative » est-elle suffisante, ou faut-il une
   barrière par site en base pour les données les plus sensibles (positions GPS) ?
2. La politique « tablette partagée » (données des autres comptes conservées, profil terrain à place unique,
   pas de chiffrement local) est-elle acceptable au regard du modèle de menace terrain ?
3. Les réponses 404 indiscernables suffisent-elles, ou faut-il aussi égaliser les temps de réponse
   (oracle temporel) ?
4. Le journal d'ingestion conserve l'identifiant d'équipement et l'empreinte du message : est-ce une donnée
   personnelle au sens du droit applicable, et quelle durée de conservation retenir ?
5. Quelles exigences minimales pour activer la passerelle IA en production (DPA, hébergement, journal d'audit
   de la passerelle, revue humaine) ?
6. Faut-il conserver les recommandations (dispatching, réapprovisionnement, synthèses IA) pour la traçabilité,
   au prix de nouvelles données à protéger ?
7. Revue souhaitée des fonctions `SECURITY DEFINER` existantes et des privilèges du rôle de migration.

## 9. Reproduire les preuves

```bash
# Base jetable locale (voir docs/STRATEGIE_QUALITE_CI.md) ; jamais une instance réelle.
cd backend && pytest -p no:randomly tests/test_security_p925_enterprise.py tests/test_database.py \
  tests/test_ingestion_journal.py tests/test_data_quality_anomalies.py tests/test_ai_gateway.py
cd frontend && npx vitest run src/lib/offlineAccountIsolation.p925.test.ts src/lib/offlineSharedDevice.test.ts \
  src/lib/offlineLogout.test.ts src/lib/offlineLogout.inventory.test.ts
```
