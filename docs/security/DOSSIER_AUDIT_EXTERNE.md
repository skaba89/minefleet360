# Dossier remis à l'auditeur externe — MineFleet 360

Préparé le 18 décembre 2026 (mission FINAL99 P11-21), base `main@de73d0fb`.

> **Ceci est un audit interne.** Il a été préparé par l'équipe de développement, avec ses outils et sur ses
> propres tests. **Il ne vaut ni certification, ni attestation, ni audit indépendant.** Son but est de faire
> gagner du temps à un auditeur externe : périmètre, architecture, preuves vérifiables, trous connus et
> questions ouvertes. Aucune conclusion de ce document ne doit être citée à un client comme un avis
> indépendant.

Ce dossier reprend le [dossier P9-25](DOSSIER_AUDIT_SECURITE.md) (isolation, journaux, passerelle IA,
appareil partagé) et le complète avec les surfaces ajoutées depuis : cockpits (#1055), rapports (#1061),
data marts (#1063), purges de conservation (#1070), API analytique (#1073). À lire avec : [modèle de
menaces](../MENACES_ET_CONTROLES.md), [registre des risques ouverts](OPEN_RISKS.md), [matrice
RBAC](../MATRICE_RBAC.md), [architecture](../ARCHITECTURE.md), [passerelle IA](../AI_GATEWAY.md),
[architecture des données](../architecture/DATA_ENGINEERING_ARCHITECTURE.md), [rotation des
secrets](../ops/ROTATION_SECRETS.md).

Méthode : lecture du code, tests automatisés sur PostgreSQL jetable et lecture seule des réglages GitHub.
Aucun test d'intrusion, aucune requête vers la recette, la démonstration ou la production. Données
entièrement fictives.

## 1. Périmètre

| Demandé à l'auditeur | Hors périmètre de ce dossier |
|---|---|
| API FastAPI `backend/app` (monolithe modulaire, une permission par route) | Infrastructure d'hébergement réelle (VPS, pare-feu, système, sauvegardes en conditions réelles) |
| Base PostgreSQL/PostGIS : RLS forcée, rôles `mf_owner` / `mf_app`, fonctions `SECURITY DEFINER`, migrations Alembic 0001 → 0117 | Passerelle DSIG AI Gateway elle-même (dépôt séparé) |
| Application web React (PWA), service worker, données locales hors ligne | Application mobile native (non livrée) ; appareils physiques |
| Ingestion machine (traceurs GPS, TPMS) et journal d'ingestion | Traceurs physiques et réseau terrain |
| Exports CSV, rapports, cockpits, API analytique | Conformité juridique guinéenne (avis d'un juriste requis, R04) |
| Connecteur vers la passerelle IA (coupé par défaut) | Site vitrine (`website/`), hors produit |
| Chaîne CI/CD : SAST, secrets, dépendances, images signées, protections de `main` | Organisation interne de DSIG (gestion des accès des personnes) |

## 2. Architecture (résumé)

```
Navigateur (PWA) ──HTTPS──> Caddy (proxy, HSTS, en-têtes)
                               ├── /api/*  → API FastAPI (rôle base mf_app, sans BYPASSRLS)
                               │               ├── PostgreSQL/PostGIS (RLS forcée par société)
                               │               ├── ClamAV (analyse des pièces jointes)
                               │               └── Passerelle IA DSIG (facultative, coupée par défaut)
                               └── le reste → web (Caddy statique, CSP stricte)
Traceurs GPS / TPMS ──HTTPS + jeton d'appareil──> /api/v1/... (ingestion machine)
```

- **Isolation société** : chaque table d'une société porte `tenant_id NOT NULL`, la RLS **forcée** et une
  politique `USING`/`WITH CHECK` sur `app.current_tenant_id()` ; le contexte est posé par transaction. Le rôle
  `mf_app` n'est ni superutilisateur ni `BYPASSRLS`. Clés étrangères composites `(tenant_id, id)`.
- **Droits par site** : applicatifs (`auth.scope.covers_site`, `site_in_scope`), pas en base (R-P925-1).
- **Autorisation** : une seule permission par route (`SecuredRoute`), déclarée dans
  `backend/app/authz/authz_matrix.yaml` ; permissions du frontend générées à partir de la matrice.
- **Oracle d'existence** : hors périmètre, une ressource répond le même 404 que l'inexistant ; sans la
  permission, 403 avant toute recherche.
- **Sessions** : jeton d'accès en mémoire, rafraîchissement en cookie httpOnly avec rotation et détection de
  réutilisation ; double authentification TOTP.
- **Données analytiques** : vues `mart_*` en `security_invoker` (RLS de l'appelant), aucune matérialisation.

## 3. Flux de données sensibles

| Flux | Données | Contrôle principal | Preuve |
|---|---|---|---|
| Navigateur → API | saisies métier, positions de téléphone | jeton d'accès, permission par route, RLS | §4.1 |
| Traceur → API | positions GPS, mesures TPMS | jeton d'appareil (secret haché), journal d'ingestion en empreinte seule | `test_security_p925_enterprise.py::test_tracker_token_secret_never_reaches_logs_or_ingestion_journal` |
| API → passerelle IA | libellés fixes et entiers seulement | coupée par défaut, clé côté API, texte fidèle ou écarté | §4.4 |
| API → navigateur (CSV) | chiffres agrégés, codes de site, numéros de parc | permission d'export distincte, journal d'export, formules neutralisées, `no-store` | §4.3 |
| API → stockage local du navigateur | brouillons, file d'envoi, profil terrain, kit d'inspection | rattachement (espace, compte), effacement à la déconnexion | §4.5 |
| Purge de conservation | positions GPS anciennes | fonctions du propriétaire, non exécutables par `mf_app`, référence d'approbation obligatoire, trace d'audit | `test_retention_purge.py` |

## 4. Contrôles existants et preuves

**T** = test automatisé exécuté en CI ; **C** = constat par lecture du code ou de la configuration ;
**R** = constat sur la recette ; **N** = non prouvé. Les fichiers de tests sont sous `backend/tests/` ou
`frontend/src/` ; les contrôles CI sont ceux de la PR qui ajoute ce dossier (9 contrôles).

### 4.1 Isolation, RBAC, IDOR

| Contrôle | Preuve | Type |
|---|---|---|
| Toute table est globale (liste fermée) ou sous RLS forcée | `test_database.py::test_dbt40_every_table_is_global_or_tenant_scoped_with_forced_rls` ; `test_security_p10a.py::test_rls_catalog_every_tenant_table_has_forced_rls_and_tenant_bound_policies` | T |
| `mf_app` : ni superutilisateur, ni `BYPASSRLS` ; seules les fonctions `SECURITY DEFINER` d'une liste fermée lui sont exécutables ; vues en `security_invoker` | `test_security_p10a.py::test_rls_catalog_no_view_or_security_definer_bypass_for_app_role` | T |
| Sans contexte ou depuis une autre société : aucune ligne lue, modifiée ou supprimée | `test_security_p10a.py::test_rls_app_role_sees_no_row_without_context_or_from_another_tenant`, `…cannot_update_or_delete_rows_of_another_tenant` | T |
| Escalade de rôle, comptes et sites d'une autre société | `test_security_p10a.py` (5 tests `tenant_admin`/`site_scoped`/`self_escalation`) | T |
| Alignement matrice ↔ routes ↔ frontend | `test_authz_matrix.py`, `scripts/gen_permissions.py --check` | T |
| Trajet GPS, suggestions de dispatching, analyse carburant : même 404 / même 403 | `test_security_p925_enterprise.py` | T |
| **Nouveau P11-21** — API analytique (4 faits × lecture et export) : site, engin ou matière d'une autre société, site ou engin hors portée, référence inexistante → même 404 ; sans permission → même 403 ; aucun export refusé n'est journalisé | `test_security_p1121_audit.py::test_analytics_same_404_for_foreign_out_of_scope_and_missing_references` | T |
| **Nouveau P11-21** — `/reports`, `/reports/export`, `/cockpits` : même 404 (autre société, hors portée, inexistant), même 403 | `test_security_p1121_audit.py::test_reports_and_cockpits_same_404_for_foreign_out_of_scope_and_missing_site` | T |
| Rapports et cockpits : un élément n'est montré que si sa source est lisible sur le site choisi | `test_reports.py`, `test_cockpits.py` | T |
| Parcours navigateur multi-société | job CI `tenant-isolation` | T |
| Isolation croisée sur la recette : 164 lectures, 0 fuite (16-12, candidat `0c144291`) | `docs/audit/preuves/staging/RELEASE_STAGING_2026-12-16_0c144291.md`, ligne G | R — **antérieur** aux cockpits, rapports et API analytique |

### 4.2 Authentification et sessions

| Contrôle | Preuve | Type |
|---|---|---|
| Double authentification TOTP, rotation de la clé de chiffrement des secrets TOTP | `test_mfa.py`, `test_mfa_key_rotation.py` | T |
| Rotation du jeton de rafraîchissement, réutilisation → révocation, cookie d'une autre société sans effet | `test_refresh_security.py` | T |
| Sessions listées et révocables | `test_sessions.py` | T |
| Limites de débit sur l'authentification | `test_auth.py::test_us108_a3_rate_limited_after_max_failures`, `…reset_requests_are_rate_limited`, `test_mfa.py::test_second_factor_brute_force_is_rate_limited` | T |

### 4.3 Exports, rapports, journaux

| Contrôle | Preuve | Type |
|---|---|---|
| Neutralisation des formules (`= + - @` tabulation, retour chariot) dans toute cellule CSV | `test_data_quality_history.py::test_cells_neutralise_formulas_and_escape_specials` | T |
| **Nouveau P11-21** — de bout en bout : un numéro de parc saisi comme une formule (`=1+2`, `@SUM(A1)`, `=HYPERLINK(…)`, `+…;…`) sort neutralisé dans l'export analytique et dans l'export de rapport, lu comme un tableur le lit ; réponses `Cache-Control: no-store` | `test_security_p1121_audit.py::test_csv_exports_neutralise_formulas_typed_by_a_tenant` | T |
| Exports sans nom, adresse ou identifiant de personne, journalisés | `test_reports.py::test_csv_export_has_the_report_figures_and_no_person`, `test_analytics_api.py::test_fuel_api_scope_bounds_and_csv` | T |
| Journal d'ingestion : ajout seul, empreinte du message, aucun secret | `test_ingestion_journal.py`, `test_security_p925_enterprise.py` | T |
| Purges de conservation 0117 : non exécutables par `mf_app`, référence d'approbation obligatoire, auditées, aucune planification | `test_retention_purge.py::test_application_role_can_neither_purge_nor_delete`, `…refused_without_approval_reference`, `test_no_purge_is_scheduled_or_automated` | T |
| Pièces jointes : isolation entre sociétés, antivirus lent sans blocage de l'API | `test_upload_isolation.py` | T |

### 4.4 Passerelle IA (gouvernance)

MineFleet 360 n'entraîne ni n'exécute aucun modèle. Le seul modèle de langage est externe, facultatif, coupé
par défaut, et ne sert qu'à reformuler la synthèse de qualité des données.

| Contrôle | Preuve | Type |
|---|---|---|
| Coupée par défaut, aucun appel quand elle l'est ; activation refusée sans URL sûre et clé ≥ 32 caractères | `test_ai_gateway.py::test_disabled_by_default_and_never_contacted`, `…unsafe_configuration_is_refused_at_startup` | T |
| Clé jamais rendue par les réglages, jamais suivie par une redirection, jamais journalisée | `test_security_p925_enterprise.py::test_ai_gateway_key_is_never_rendered_by_settings`, `test_ai_gateway.py::test_redirect_never_carries_the_key_elsewhere`, `…wrong_key_gets_the_real_401` | T |
| **Nouveau P11-21** — injection de consignes : le texte envoyé n'est fait que du gabarit, de libellés fixes et d'entiers (vérifié ligne à ligne par une grammaire) ; un numéro de parc ou un motif de seuil rédigé comme une consigne au modèle n'y entre pas ; les totaux sont ceux de la société appelante seule ; le corps ne porte que `prompt` et `max_tokens` | `test_security_p1121_audit.py::test_ai_prompt_is_fixed_labels_and_integers_of_the_caller_only` | T |
| **Nouveau P11-21** — ni la demande, ni la réponse, ni la clé dans les journaux (niveau DEBUG) ; seule la ligne d'issue de l'appel | même test | T |
| **Nouveau P11-21** — une réponse qui « obéirait » à une consigne et inventerait un chiffre est écartée (`UNFAITHFUL`, texte calculé rendu) | `test_security_p1121_audit.py::test_ai_answer_obeying_an_injection_is_discarded` ; `test_ai_gateway.py::test_invented_number_or_truncated_text_is_rejected` | T |
| **Nouveau P11-21** — la clé n'est remise qu'au conteneur `api` (ni `web`, ni argument de construction, ni `env_file`) ; aucune référence à la passerelle ni variable de construction secrète dans le code du navigateur (seule `import.meta.env.PROD` est lue) | `test_security_p1121_audit.py::test_ai_key_is_given_to_the_api_container_only`, `…browser_code_has_no_ai_gateway_reference_nor_build_time_variable` | T |
| Le navigateur ne peut joindre que l'origine de l'application (`connect-src 'self'`) | `test_security_p1121_audit.py::test_web_content_security_policy_stays_strict` | T |
| Échange réel avec la passerelle DSIG | — (serveur local simulé uniquement) | N |
| Fidélité **du sens** du texte (un texte sans chiffre qui contredit les constats passe le contrôle) | — | N (R-P1121-2) |

### 4.5 Navigateur, hors ligne, appareil partagé

| Contrôle | Preuve | Type |
|---|---|---|
| File d'envoi, brouillons, profil terrain, kit d'inspection rattachés au compte ; effacés à la déconnexion ; jamais servis à un autre compte | `frontend/src/lib/offlineSharedDevice.test.ts`, `offlineLogout.test.ts`, `offlineLogout.inventory.test.ts`, `offlineInspectionKit.test.ts`, `offlineAccountIsolation.p925.test.ts` | T |
| Jeton d'accès jamais en `localStorage`/`sessionStorage` | `offlineAccountIsolation.p925.test.ts` | T |
| Le service worker ne sert ni ne conserve aucune réponse `/api/` — **étendu P11-21** aux rapports, cockpits, API analytique et synthèse IA | `frontend/src/lib/serviceWorker.test.ts` | T |
| Rapports, cockpits et API analytique : aucune écriture dans un stockage local (lecture du code : seuls les modules `offline*`, `HseOffline`, le thème et le client API y écrivent) | balayage du 18-12 | C |

### 4.6 En-têtes, CSP, TLS

| Contrôle | Preuve | Type |
|---|---|---|
| **Nouveau P11-21** — CSP de l'interface : `default-src`, `script-src`, `connect-src` = `'self'`, `frame-ancestors 'none'`, `object-src 'none'`, `base-uri 'self'`, ni `unsafe-inline`, ni `unsafe-eval`, ni joker | `test_security_p1121_audit.py::test_web_content_security_policy_stays_strict` (`frontend/deploy/Caddyfile`) | T |
| **Nouveau P11-21** — proxys livrés : HSTS ≥ 1 an, `X-Frame-Options: DENY`, `nosniff`, en-tête `Server` retiré | `…test_https_proxies_send_hsts_and_framing_headers` | T |
| **Nouveau P11-21** — toute réponse de l'API (200, 401, 404) : `nosniff`, `no-store`, `X-Request-ID` | `…test_every_api_answer_is_nosniff_no_store_and_correlated` | T |
| En-têtes réellement servis par la recette et la production, configuration TLS | — | N |

### 4.7 Chaîne d'approvisionnement et secrets

| Contrôle | Preuve | Type |
|---|---|---|
| Secrets dans l'historique Git | job CI `Secret scanning` (gitleaks, `.github/workflows/security-static.yml`) | T |
| SAST Python | job CI `SAST Python` (bandit `-lll -iii` : gravité **et** confiance élevées seulement) | T |
| Dépendances | `pip-audit` (backend), `npm audit --omit=dev --audit-level=high` (frontend), Dependabot (pip, npm, actions) ; alertes de vulnérabilité GitHub actives | T / C |
| Actions GitHub figées sur des commits | #1036 | C |
| Images : SBOM, provenance SLSA, signature Cosign keyless, vérification de la signature et de l'attestation dans le même flux ; manifestes de recette par digest | `.github/workflows/release-images.yml` ; run `49741233496` (candidat `0c144291`, succès) | T |
| Secret JWT de l'export OpenAPI tiré à l'exécution (constat n° 2 de P9-25 corrigé) | #1057 | C |

## 5. Protections GitHub de `main` (lecture seule, 18-12-2026)

Lu par `gh api` (`branches/main/protection`, `…/required_pull_request_reviews`, `rulesets`, dépôt,
`actions/permissions`, `vulnerability-alerts`, `environments`). **Aucun réglage n'a été modifié.**

| Point | État constaté | Bonne pratique | Écart |
|---|---|---|---|
| Contrôles requis | `backend`, `frontend`, `tenant-isolation`, `browser-smoke`, `demo-journeys` (5) | les 9 contrôles de la CI | **`SAST Python`, `Secret scanning`, `backup-restore`, `ops-monitoring` non requis** |
| Branche à jour avant fusion (`strict`) | `false` | `true` (ou file de fusion) | fusion possible sur une base non testée |
| Revue avant fusion | l'objet de protection principal ne renvoie pas `required_pull_request_reviews` ; la sous-ressource renvoie 1 approbation, sans `dismiss_stale_reviews` ni `require_last_push_approval` | 1 approbation au moins, revues périmées annulées après poussée | réponses de l'API incohérentes entre elles : **à vérifier dans l'interface** |
| Application aux administrateurs | `enforce_admins: false` | `true` | un administrateur peut contourner contrôles et revue |
| Résolution des conversations | `false` | `true` | — |
| Signatures de commits | `false` | recommandé (commits d'agents) | — |
| Historique linéaire | `false` | au choix du propriétaire | — |
| Poussée forcée / suppression | interdites | interdites | conforme |
| Rulesets | aucun | facultatif | — |
| Fusion automatique | autorisée (`allow_auto_merge: true`) | acceptable si les 9 contrôles sont requis | dépend de la ligne 1 |
| Analyse de secrets GitHub et protection à la poussée | **désactivées** (dépôt **public**) | activées (gratuites pour un dépôt public) | gitleaks ne voit un secret qu'après la poussée |
| Mises à jour de sécurité Dependabot | désactivées (mises à jour de version configurées) | activées | — |
| Analyse de code GitHub (CodeQL) | aucune analyse | recommandée en complément de bandit | — |
| Jeton des workflows | lecture par défaut, approbation de PR interdite | conforme | — |
| Actions autorisées | toutes, épinglage par SHA non imposé au niveau du dépôt | imposer l'épinglage | atténué : actions figées dans les fichiers (#1036) |
| Environnements de déploiement | aucun | environnement protégé pour la publication d'images | — |

**Recommandation (décision du propriétaire, rien n'est appliqué)** : rendre requis les 9 contrôles et
`strict`, activer `enforce_admins`, l'analyse de secrets avec protection à la poussée et les mises à jour de
sécurité Dependabot ; confirmer dans l'interface la règle de revue. Ces réglages changent la façon de
fusionner (les fusions faites aujourd'hui par contournement administrateur seraient bloquées) : à décider en
connaissance de cause.

## 6. Risques ouverts (résumé)

Registre complet : [OPEN_RISKS.md](OPEN_RISKS.md). Points propres à ce dossier :

| ID | Risque | Gravité proposée |
|---|---|---|
| R03 | Isolation sur la recette prouvée sur `0c144291`, avant cockpits, rapports et API analytique | Élevée tant que la sonde n'est pas rejouée |
| R-P925-1 | Droits par site applicatifs seulement (pas de RLS par site) | Moyenne |
| R-P1121-1 | Protections de `main` : 4 contrôles de sécurité non requis, administrateurs non soumis, analyse de secrets GitHub coupée | Moyenne |
| R-P1121-2 | Passerelle IA : contrôle de fidélité numérique seulement ; un texte sans chiffre contraire aux constats serait affiché comme rédigé par le modèle (avec la mention « à relire, les totaux font foi ») | Faible tant que la passerelle est coupée ; à traiter avant activation |
| R-P1121-3 | SAST limité aux constats de gravité et confiance élevées | Faible |
| R-P925-2 | Appareil partagé : profil terrain et données des autres comptes restent sur l'appareil, sans chiffrement local | Accepté par conception, à confirmer |

## 7. Ce qui est demandé à l'auditeur

1. **Revue de code ciblée** : `backend/app/authz/`, `backend/app/core/tenancy.py`, `security.py`,
   `ai_gateway.py`, `backend/app/marts/`, `backend/app/reports/`, `backend/app/cockpits/`,
   migrations 0001, 0113 à 0117 ; `frontend/src/api/client.ts`, `frontend/src/lib/offline*`,
   `frontend/public/sw.js`.
2. **Revue de la base** : rôles, privilèges, chaque fonction `SECURITY DEFINER` (R-P925-3), politiques RLS
   bornées du propriétaire (0117).
3. **Test d'intrusion** sur un environnement **dédié** fourni pour l'occasion (jamais la recette du client
   ni la production) : IDOR et oracles (404/403, temps de réponse), sessions et rafraîchissement, double
   authentification, ingestion machine (rejeu, jetons), exports CSV, pièces jointes, limites de débit.
4. **Avis** sur les questions de la section 8 du [dossier P9-25](DOSSIER_AUDIT_SECURITE.md) (barrière par
   site, appareil partagé, oracle temporel, journal d'ingestion et données personnelles, conditions
   d'activation de l'IA, conservation des recommandations) et sur les écarts GitHub de la section 5.
5. **Livrable attendu** : constats classés par gravité, reproductibles, avec recommandation ; mention claire
   de ce qui n'a pas été examiné.

## 8. Environnement et comptes à fournir (sans secret dans ce document)

| Élément | Contenu | Remarque |
|---|---|---|
| Environnement | instance dédiée construite depuis les images signées d'une release figée (digest) ; base neuve migrée ; IA coupée sauf session dédiée avec une passerelle de test | à créer : ni la recette, ni la démonstration du 22-12, ni la production |
| Sociétés | deux sociétés fictives (A, B), chacune avec deux sites | pour les essais inter-sociétés et hors portée |
| Comptes par société | `TENANT_ADMIN`, `DIRECTION`, `OPS_MANAGER` (société), `OPS_MANAGER` (un site), `DISPATCHER`, `DRIVER`, `MECHANIC`, `WORKSHOP_CHIEF`, `STOREKEEPER`, `FUEL_MANAGER`, `HSE`, `HR`, `FINANCE`, `AUDITOR` ; au moins un compte avec double authentification | adresses `@example.com` ; mots de passe remis **hors de ce dépôt** par un canal convenu, renouvelés après l'audit |
| Traceur | un jeton d'appareil fictif par société | révoqué après l'audit |
| Données | jeu fictif (`backend/app/seed.py`), sans personne réelle ni position réelle | — |
| Code | accès en lecture au dépôt, commit audité = digest des images | — |
| Contact | responsable sécurité désigné par le propriétaire | à désigner |

## 9. Reproduire les preuves

```bash
# Base PostgreSQL jetable (docs/STRATEGIE_QUALITE_CI.md) ; jamais une instance réelle.
cd backend && pytest -p no:randomly tests/test_security_p1121_audit.py tests/test_security_p925_enterprise.py \
  tests/test_security_p10a.py tests/test_database.py tests/test_ai_gateway.py tests/test_retention_purge.py \
  tests/test_analytics_api.py tests/test_reports.py tests/test_cockpits.py
cd frontend && npx vitest run src/lib/serviceWorker.test.ts src/lib/offlineAccountIsolation.p925.test.ts \
  src/lib/offlineSharedDevice.test.ts src/lib/offlineLogout.test.ts
```

## 10. Rappel

Ce dossier décrit l'état du code et des tests au commit indiqué. Un test vert prouve un comportement dans
un environnement de test, pas l'absence de vulnérabilité. **Audit interne : il ne remplace pas un audit
indépendant et ne vaut pas certification.**
