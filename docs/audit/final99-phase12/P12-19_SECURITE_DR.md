# P12-19 — Sécurité et reprise après sinistre : matrice de couverture, trous comblés, protocole second hôte

Préparé le 19 décembre 2026 (FINAL99 phase 12, lot P12-19), base `main@fcc13835` (Alembic 0120).

> **Revue interne.** Ce document est rédigé par l'équipe de développement à partir de ses propres tests et
> documents. **Ce n'est ni un audit indépendant, ni un test d'intrusion, ni une certification.** Les mesures
> « CI » prouvent un comportement dans un environnement de test ; elles ne prouvent pas l'absence de
> vulnérabilité. Le dossier destiné à l'auditeur externe reste [DOSSIER_AUDIT_EXTERNE.md](../../security/DOSSIER_AUDIT_EXTERNE.md).

Méthode : lecture du code, des tests et des documents d'exploitation ; tests ajoutés exécutés sur PostgreSQL
jetable ; lectures publiques et en lecture seule (registre GHCR, API GitHub). **Aucune instance (recette,
démonstration, production) n'a été sollicitée, aucun secret, sauvegarde ni volume n'a été lu ou touché.**

## 1. Matrice de couverture

Légende du type de preuve : **T** test automatisé exécuté en CI à chaque PR ; **R** mesure réelle sur l'hôte de
recette (sociétés fictives) ; **L** lecture en lecture seule (registre, API GitHub) ; **C** constat par lecture
du code ou de la configuration ; **N** non prouvé. Les tests sont sous `backend/tests/` sauf mention ;
commande commune : `cd backend && pytest -p no:randomly <fichier>` sur base jetable (`frontend` :
`npx vitest run --maxWorkers=1 <fichier>`).

Dernière exécution CI complète et verte de `main` connue à la rédaction : run `ci` 50461303766, 19-12-2026
07:43 UTC, sur `5f7c0db5` (les runs de `fcc13835` étaient en cours). Les lignes T ci-dessous sont donc
mesurées au plus tard le 19-12 sur ce commit, et sur la PR de ce lot pour les tests nouveaux.

| Domaine | Preuve existante (fichier / document) | Commande ou référence | Dernière mesure réelle | Type | Trou éventuel |
|---|---|---|---|---|---|
| **MFA** | `test_mfa.py` (TOTP, défi 5 min, limite de débit du second facteur), `test_mfa_key_rotation.py` | `pytest -p no:randomly tests/test_mfa.py tests/test_mfa_key_rotation.py` | CI 19-12 (`5f7c0db5`) | T | Conservation des seconds facteurs après remise en service sur un autre hôte : exige la clé MFA d'origine hors VPS (DR_NOUVEL_HOTE §2) — **non exercée** (CI : clé neuve, compte sans MFA) |
| **RBAC** | `test_authz_matrix.py` (une permission par route, matrice ↔ routes ↔ frontend), `scripts/gen_permissions.py --check`, `test_security_p10a.py` (escalade) | `pytest tests/test_authz_matrix.py tests/test_security_p10a.py` | CI 19-12 | T | — |
| **RLS** | `test_database.py::test_dbt40_…forced_rls`, `test_security_p10a.py::test_rls_*`, `test_migration_rls_dml.py` ; gates `restore-gates.sql` à chaque restauration | idem ; `verify-restore.sh` | CI 19-12 ; recette 19-12 03:32 (audit A4 OK après passage en 0119, [reçu](../preuves/staging/RELEASE_STAGING_2026-12-19_11fff2b4.md)) | T / R | Droits **par site** applicatifs seulement (R-P925-1) |
| **IDOR / oracle d'existence** | `test_security_p925_enterprise.py`, `test_security_p1121_audit.py` (analytique 4 faits × lecture/export, rapports, cockpits), `test_copilot.py::test_other_site_and_other_tenant_are_not_found`, P12-14b (#1092, trajets GPS filtre `site_id`) | `pytest tests/test_security_p1121_audit.py tests/test_copilot.py` | CI 19-12 ; recette 19-12 03:33 : sonde historique 164 lectures, sonde P11 36 × 404, **0 fuite** | T / R | Oracle **temporel** non mesuré (question ouverte P9-25 §8) |
| **Isolation inter-sociétés** | RLS ci-dessus ; job CI `tenant-isolation` (parcours navigateur) ; **nouveau P12-19** : jeton à signature valide désignant une autre société → même 401 | `pytest tests/test_security_p1219_dr.py -k forged` | CI (PR de ce lot) ; recette 19-12 (sondes F et G) | T / R | Sonde recette non étendue aux routes P12 (aucune route nouvelle de données en phase 12 à ce jour hors filtres GPS) |
| **Exports** | `test_security_p1121_audit.py::test_csv_exports_neutralise_formulas…`, `test_analytics_api.py::test_fuel_api_scope_bounds_and_csv`, `test_reports.py::test_csv_export_has_the_report_figures_and_no_person` ; **nouveau P12-19** : export **sans filtre** d'un compte limité à un site = ce site seul, paramètres d'élargissement refusés, journal par société | `pytest tests/test_security_p1219_dr.py -k export` | CI (PR de ce lot) | T | Export de rapport sans `site_id` par un compte limité à un site : contenu non vérifié ligne à ligne (agrégats) |
| **PWA / service worker** | `frontend/src/lib/serviceWorker.test.ts` (aucune réponse `/api/` servie ni conservée), `offlineAccountIsolation.p925.test.ts`, `offlineSharedDevice.test.ts`, `offlineLogout*.test.ts` | `npx vitest run --maxWorkers=1 src/lib/serviceWorker.test.ts …` | CI 19-12 (job `frontend`) | T | Données locales non chiffrées sur appareil partagé (R-P925-2, accepté par conception, à confirmer) |
| **API (en-têtes, sessions)** | `test_security_p1121_audit.py::test_every_api_answer_is_nosniff_no_store_and_correlated`, `test_refresh_security.py`, `test_sessions.py`, `test_auth.py` ; **nouveau P12-19** : durée de vie exacte du jeton d'accès, fin de session à `session_max_age`, jetons fabriqués (sans algorithme, autre clé, autre type, sans `exp`) | `pytest tests/test_security_p1219_dr.py` | CI (PR de ce lot) | T | Durées 15 min / 12 h = valeurs provisoires de `config.py` (Q21, Q22), **non arbitrées** ; le test les plafonne, il ne les valide pas |
| **Intégration IA** | `test_ai_gateway.py`, `test_security_p1121_audit.py` (gabarit fixe, injection, clé côté API seule, CSP `connect-src 'self'`), `test_copilot.py::test_ai_disabled_by_default_is_never_presented_as_available` | `pytest tests/test_ai_gateway.py tests/test_copilot.py` | CI 19-12 ; recette : IA **coupée** (`MF_AI_GATEWAY_ENABLED` absent, reçu du 19-12) | T | Échange réel avec la passerelle DSIG : N ; fidélité du sens : N (R-P1121-2) |
| **Dépendances** | CI `pip-audit --skip-editable` (backend), `npm audit --omit=dev --audit-level=high` (frontend) ; Dependabot | `.github/workflows/ci.yml` l. 78 et 384 | CI 19-12 ; L 19-12 : mises à jour de sécurité Dependabot **activées** | T / L | — |
| **SBOM** | `release-images.yml` : `sbom: true` (BuildKit, SPDX) ; **nouveau P12-19** : `test_every_published_image_carries_an_sbom_and_a_signed_provenance` | registre GHCR (lecture anonyme du manifeste) | **L 19-12 08:21 UTC** : images `api@sha256:bc41142a…` et `web@sha256:e2a92eb4…` (release `11fff2b4`, run 50437666468) : attestation `https://spdx.dev/Document` présente (2,4 Mo et 0,45 Mo) à côté de la provenance SLSA v1 | T / L | **SBOM non signé par Cosign ni vérifié** au déploiement (seule la provenance l'est) : proposition W1 (§4) |
| **Signatures d'images** | `release-images.yml` (Cosign keyless, auto-vérification, attestation SLSA v1 signée) ; `staging-release.sh` refuse une image non signée ; `test_ops_audit_script.py::test_release_workflow_signs_and_verifies_buildx_provenance` | `cosign verify …` (DR_NOUVEL_HOTE §3) | R 19-12 : signatures et provenance vérifiées pour les 4 images du manifeste avant la mise à jour de la recette | T / R | La CI DR (`backup-restore`) utilise des images construites dans le job, non signées |
| **Secrets** | gitleaks (`Secret scanning`), analyse de secrets GitHub et protection à la poussée ; `test_security_p925_enterprise.py` (clé IA jamais rendue, jeton de traceur jamais journalisé) | job `Secret scanning` | L 19-12 : `secret_scanning` et `push_protection` **activés** (étaient désactivés le 18-12, R-P1121-1) | T / L | Motifs non-fournisseur et contrôle de validité désactivés |
| **Sauvegardes** | `backup.sh` (quotidienne 02:17 UTC, 7 locales) → `upload-offsite-backup.sh` (B2, 30 j) ; `test_ops_backup_freshness.py` ; job CI `backup-restore` | `verify-offsite-backup.sh <objet>` | R 19-12 03:31 : sauvegarde de mise à jour envoyée au coffre (`minefleet-20261219T033149Z.dump.gpg`) | T / R | Règle de cycle de vie du compartiment B2 illisible avec la clé du VPS (**E5**) ; ancienne chaîne hors dépôt en échec (annexe A de DISASTER_RECOVERY_EVIDENCE) — décision du propriétaire |
| **Chiffrement** | sauvegardes : OpenPGP symétrique AES-256, S2K SHA-512, MDC (campagne R1, contrôle 2) ; transit : HTTPS Caddy + HSTS 1 an ; secrets TOTP chiffrés (`MF_MFA_ENCRYPTION_KEY`) | campagne R1 §3 | R 16-12 (paquets OpenPGP inspectés) | R / T / C | **Chiffrement au repos du volume PostgreSQL : N** (non documenté, dépend de l'hébergeur) |
| **Rotation des clés** | `docs/ops/ROTATION_SECRETS.md` ; `test_mfa_key_rotation.py` ; **nouveau P12-19** : rotation de `MF_JWT_SECRET` → jetons d'accès invalidés, session renouvelée par le cookie sans reconnexion (comportement annoncé par la procédure) | `pytest tests/test_security_p1219_dr.py -k rotation` | CI (PR de ce lot) | T | **Aucune rotation réelle consignée** sur la recette (registre d'exploitation non fourni) |
| **Restauration** | `verify-restore.sh`, `verify-offsite-backup.sh`, `dr-rebuild-host.sh` ; `tests/test_ops_dr_rebuild.py` ; job CI `backup-restore` | voir §2 | R 19-12 : `OFFSITE_RESTORE_OK` 26 s ; CI à chaque PR | T / R | Remise en service sur un **hôte réel distinct** : N (§3) |
| **RPO / RTO** | cibles figées le 16-12 : RPO 24 h, RTO 4 h (DR_CAMPAGNE_R1 §0) | §2 | R 16-12 et 19-12 | R | RTO **de bout en bout** (hôte neuf + DNS + TLS + bascule) : N |
| **DNS / TLS** | `Caddyfile`, `vps-proxy-minefleet.caddy` (ACME automatique) ; `test_security_p1121_audit.py::test_https_proxies_send_hsts_and_framing_headers` (configuration du dépôt) ; **nouveau P12-19** : seul le proxy autonome publie un port hors boucle locale, jamais la base | `pytest tests/test_security_p1219_dr.py -k port` | CI ; **aucune mesure des en-têtes ni du certificat réellement servis** consignée dans le dépôt | T / N | Mesure en ligne (lecture seule) à décider : §5 décision 3 ; bascule DNS jamais exercée |

### Protections de `main` (lecture seule, 19-12-2026 08:2x UTC)

Relu par `gh api …/branches/main/protection` : **9 contrôles requis**, `enforce_admins: true` (le registre
R-P1121-1 du 18-12 est donc en grande partie levé). Restent : `strict: false` (fusion possible sur une base non
rejouée), motifs de secrets non-fournisseur désactivés. Aucun réglage modifié.

## 2. RPO / RTO — mesures réelles existantes

Aucune valeur nouvelle n'est produite par ce lot : récapitulatif des mesures déjà consignées.

| Date (UTC) | Exercice | Environnement | Mesure | Source |
|---|---|---|---|---|
| 16-12 07:24 | restauration hors machine préliminaire (coffre B2 → instance jetable → API) | VPS de recette | 24 s ; âge de l'objet 5 h 07 | DISASTER_RECOVERY_EVIDENCE.md, annexe A |
| 16-12 09:45 | **campagne R1** (14 contrôles, 3 incidents) | VPS de recette, coffre B2 | **RTO 23,2 s** (téléchargement → API prête) ; RPO 0 s pour l'objet de la campagne, **pire cas structurel ≈ 24 h** ; cible 24 h tenue **sans marge** | DR_CAMPAGNE_R1_2026-12-16.md §6 |
| 17-12 07:10 | contrôle E3/E4 (tête Alembic comparée) | VPS de recette, coffre B2 | 26 s | DR_CAMPAGNE_R1, complément 17-12 |
| 18-12 14:05 | remise en service sur machine vierge (`dr-rebuild-host.sh`) | exécuteur GitHub, source **fictive**, coffre **local** | **15,6 s** (11 étapes) ; job complet 2 min 11 s | DR_CAMPAGNE_R1, complément 18-12 ; PR #1067 run 50308101244 |
| 18-12 | même script, essai jetable | VPS (projets `mfdr-essai-p927*`, supprimés) | 27 s | idem |
| **19-12 03:30** | restauration hors machine avant mise à jour (`verify-offsite-backup.sh minefleet-20261219T021701Z.dump.gpg`) | VPS de recette, coffre B2 | **26 s**, `OFFSITE_RESTORE_OK` ; âge de l'objet ≈ 1 h 13 | RELEASE_STAGING_2026-12-19_11fff2b4.md, étape C |

Lecture : la **restauration** (coffre → base contrôlée → API prête) est mesurée de façon répétée entre 23 et 27 s
sur un dump de recette d'environ 1 Mo. Ces chiffres **ne sont pas un RTO** au sens de l'engagement : ils
n'incluent ni l'approvisionnement d'un hôte, ni le tirage des images, ni le DNS, le TLS et la bascule, ni le
temps de décision humain, et ne valent que pour le volume actuel de données fictives. Le RPO reste borné par la
fréquence de sauvegarde (quotidienne) : **24 h dans le pire cas**, égal à la cible.

## 3. Protocole d'essai sur un second hôte physique indépendant

**Statut : NON EXÉCUTÉ** — aucun hôte indépendant n'est disponible au 19-12-2026. Ce protocole ne doit pas être
présenté comme réalisé ; il le sera après accord explicite du propriétaire et mise à disposition de l'hôte.

### 3.1 Objet

Mesurer le **RTO de bout en bout** d'une reprise réelle : d'un hôte vierge du propriétaire, distinct du VPS OVH
(autre machine, autre fournisseur ou autre centre de données), jusqu'au service rendu sur une URL HTTPS de test,
à partir du **coffre B2 réel** et des **images signées**. Compléter la campagne R1 (§5 étape 4, « non mesurée »).

### 3.2 Prérequis (tous consignés avant T0)

| # | Prérequis | Preuve attendue |
|---|---|---|
| H1 | Accord écrit du propriétaire : périmètre (recette, sociétés fictives), hôte, fenêtre, opérateur | message daté |
| H2 | Hôte vierge : Linux, Docker Engine + Compose v2, `gpg`, `python3`, `openssl`, `rclone`, `cosign`, `git` ; ≥ 2 Go de mémoire disponible pour les conteneurs (limites de `docker-compose.prod.yml`) ; jamais porteur de MineFleet | inventaire `docker version`, `free -m`, `df -h` |
| H3 | Clé B2 **de lecture seule** dédiée à l'essai, remise hors dépôt, révoquée après | identifiant de clé (jamais la valeur) |
| H4 | Phrase de déchiffrement tirée du gestionnaire du propriétaire (prérequis P2 de R1), jamais affichée | attestation de l'opérateur |
| H5 | Clé `MF_MFA_ENCRYPTION_KEY` **d'origine** disponible hors VPS (sinon l'essai le note comme écart : seconds facteurs illisibles) | oui / non |
| H6 | Digests des images signées de la version en service et SHA du dépôt correspondant | manifeste de release |
| H7 | Compte de contrôle **fictif** présent dans la sauvegarde (format `business-smoke.py`), fichier mode 600 | nom du compte seulement |
| H8 | Nom DNS **de test** (jamais celui de la recette ni de la démonstration) pointable vers l'hôte, TTL noté | enregistrement et TTL |
| H9 | Démonstration du 22-12 (`~/minefleet-demo`, `0c144291`) et recette **non touchées** : l'essai ne lit que le coffre | engagement de l'opérateur |

### 3.3 Étapes chronométrées (horodatage UTC de début et de fin de chacune)

| # | Étape | Commande / référence |
|---|---|---|
| S0 | **T0** = décision de reprise (heure de l'accord H1 sur l'incident simulé) | — |
| S1 | Clonage du dépôt au SHA (H6) | DR_NOUVEL_HOTE §3 étape 1 |
| S2 | Choix et tirage du dernier objet du coffre + `.sha256` | §3 étape 2 (`rclone lsf … \| sort \| tail -1`, `rclone copyto`) |
| S3 | Vérification Cosign des deux images (identité `release-images.yml`) et de l'attestation SLSA v1 | §3 étape 3 |
| S4 | Remise en service `dr-rebuild-host.sh --project mfdr-essai-h2 …` (sans `--teardown`) | §3 étape 5 ; lire `rapport.json` |
| S5 | Proxy HTTPS (profil `standalone-proxy` ou proxy partagé de l'hôte), certificat ACME pour le nom H8 | §3 étape 6 |
| S6 | Bascule DNS du nom H8 ; mesure du délai de propagation observé (résolution depuis deux réseaux distincts) | `dig +short <nom>` |
| S7 | `business-smoke.py` sur l'URL publique de test ; en-têtes et certificat servis | `curl -sI https://<nom>/` ; date d'expiration du certificat |
| S8 | **T1** = smoke métier vert sur l'URL publique | — |
| S9 | Incidents simulés : objet altéré (refus avant déchiffrement), phrase erronée, tête Alembic différente | DR_NOUVEL_HOTE §1 (codes 3 / 1) |
| S10 | Suppression : `--destroy --project mfdr-essai-h2 --workdir …` ; révocation de la clé H3 ; dossier de travail effacé | §3, fin |

### 3.4 Critères d'acceptation

- `rapport.json` : `resultat = REMISE_EN_SERVICE_CONTROLEE` ; tête Alembic restaurée = tête de l'image ; RLS
  forcée et fail-closed sous `mf_app` ; empreinte de l'objet identique à celle du coffre.
- Signature et attestation vérifiées pour les deux images avant S4 (un échec arrête l'essai).
- `/api/v1/health`, `/api/v1/ready` en 200 et lecture métier authentifiée verte **sur l'URL HTTPS de test** ;
  HSTS, `X-Frame-Options: DENY`, `nosniff` servis ; certificat valide.
- **RTO de bout en bout = T1 − T0 ≤ 4 h** (cible figée le 16-12). Le RTO technique (S1 → S8) et le délai DNS
  sont rapportés séparément.
- **RPO observé** = T0 − horodatage de l'objet restauré ; comparé à la cible 24 h.
- Les trois incidents simulés sont refusés sans instance démarrée ni donnée restaurée partiellement.
- Aucun conteneur, volume ni réseau `mfdr-essai-h2` restant après S10 ; clé B2 révoquée.
- Un essai qui échoue produit quand même le rapport (écart et action corrective), jamais une « réussite partielle ».

### 3.5 Preuves à conserver (sans secret)

Rapport daté `docs/ops/DR_SECOND_HOTE_<AAAA-MM-JJ>.md` sur le modèle de DR_CAMPAGNE_R1 : prérequis H1–H9,
horodatages S0–S10, `rapport.json` (aucun secret par construction), sorties `cosign verify` (digests et identité),
`dig` et `curl -sI`, résultats du smoke, journaux conservés hors dépôt avec leur SHA-256, décision du propriétaire.
L'essai reste une **mesure interne** : il ne vaut pas audit indépendant de la reprise.

## 4. Modifications de workflow proposées (non committées — fichiers réservés)

| ID | Fichier | Proposition | Motif |
|---|---|---|---|
| W1 | `.github/workflows/release-images.yml` | Après « Vérifier l'attestation SLSA v1 » : extraire le SBOM (`docker buildx imagetools inspect "$IMAGE_REF" --format '{{json .SBOM.SPDX}}'`), vérifier qu'il est un document SPDX non vide (`jq -e '.spdxVersion and (.packages \| length > 0)'`), puis `cosign attest --yes --type spdxjson --predicate sbom.json "$IMAGE_REF"` et `cosign verify-attestation --type spdxjson --certificate-identity "$WORKFLOW_IDENTITY" …` | le SBOM est publié (lu le 19-12) mais **non signé** : rien ne garantit qu'il vient du workflow |
| W2 | `infra/deploy/staging-release.sh` (non réservé, mais dépend de W1) | une fois W1 en place, ajouter `cosign verify-attestation --type spdxjson` à côté de la vérification SLSA | n'ajouter qu'après W1, sinon toute release existante serait refusée |
| W3 | `.github/workflows/ci.yml`, job `backup-restore` | publier `rapport.json` de `dr-rebuild-host.sh` en artefact (rétention 30 j) et écrire le total dans `$GITHUB_STEP_SUMMARY` | garder une trace datée du temps de remise en service CI à chaque PR, sans relire les journaux |
| W4 | réglage de dépôt (pas un fichier) | `strict: true` sur la protection de `main` (ou file de fusion) | seul écart restant de R-P1121-1 |

## 5. Décisions à prendre par le propriétaire

1. **Second hôte** : fournir un hôte indépendant et autoriser le protocole §3 (clé B2 de lecture dédiée, nom DNS de test).
2. **W1–W4** : accepter ou non les modifications proposées (§4).
3. **Mesure en ligne des en-têtes et du certificat** de la recette (`curl -sI`, date d'expiration TLS) : lecture
   anonyme sans effet, mais non faite ici par la règle « aucune instance ».
4. **Durées de session** (15 min / 12 h, Q21–Q22) : les arbitrer ; le test P12-19 les plafonne seulement.
5. **E5** (cycle de vie B2) et retrait de l'ancienne chaîne de sauvegarde hors dépôt (toujours ouverts).
6. **Chiffrement au repos** du volume PostgreSQL : à documenter auprès de l'hébergeur ou à décider.

## 6. Ce que ce lot a modifié

- `backend/tests/test_security_p1219_dr.py` (8 tests, nouveaux) : durée de vie du jeton d'accès, fin de session,
  jetons fabriqués dont une signature valide sur une autre société, rotation de `MF_JWT_SECRET`, export sans
  filtre d'un compte limité à un site, paramètres d'élargissement d'export, ports publiés des fichiers Compose,
  SBOM et provenance du workflow de publication.
- Ce document.
- **Aucun défaut de code trouvé** : les 8 tests sont verts sur le code existant. Contrôle de leur pouvoir de
  détection : en retirant la restriction par site de `marts/service.py::_sites` (modification locale annulée), le
  test d'export échoue (le compte limité à S2 voit l'engin de S1).
- Aucune migration, aucun fichier réservé, aucune instance touchée.
