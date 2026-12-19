# Mise à jour de la recette vers `11fff2b4` — 19 décembre 2026

- **Nature** : mise à jour réelle de l'instance de recette du VPS OVH partagé (`minefleet.51-75-248-4.sslip.io`,
  `MF_ENV=staging`, sociétés fictives `fictif-minier` et `fictif-transport` uniquement), suivie d'un audit en
  lecture seule et de deux sondes d'isolation par l'API.
- **Accord du propriétaire** : 19 décembre 2026 (« ok continuer » en réponse à la demande nommant la mise à jour
  de la recette de `3965c691` vers la tête de `main` avec sauvegarde). La démonstration du 22 décembre
  (`~/minefleet-demo`, candidat `0c144291`) est une instance séparée : **non touchée**.
- **Procédure suivie** : `docs/ops/MISE_A_JOUR_RECETTE_0113_VERS_TETE.md` §3, scripts de `infra/deploy/` en
  `11fff2b4`. Manifeste `release-11fff2b4.json` (schéma 2, `application-only-forward-schema`, retour arrière
  applicatif = images `3965c691`).
- **Ce que ce rapport ne prouve pas** : le retour arrière applicatif n'a pas été exercé (il n'a pas été
  nécessaire) ; aucun traceur réel ni charge ; l'essai physique iPhone (P11-02) reste à faire par le propriétaire ;
  l'IA reste coupée (`MF_AI_GATEWAY_ENABLED` non positionné) ; le rôle `mf_monitor` n'est **pas** créé et le
  collecteur d'observabilité n'est pas installé (décision P11-23 en attente).

## État avant / après

| Élément | Avant | Après |
|---|---|---|
| Commit | `3965c691` | `11fff2b4fff96f975b343844dca0f8a817ee2bb9` |
| API | `api@sha256:cf64d76d…` | `api@sha256:bc41142aa79187d6ba72f194613db7d2a4567bcc9b2eb383f7cb5bbfff746e62` |
| Web | `web@sha256:03b0305f…` | `web@sha256:e2a92eb4511440969ae6df0934e1c3a8edda484d1b01f0723e831ba911a164d2` |
| Schéma Alembic | `0113` | `0119` (0114 à 0119) |
| PostgreSQL | conteneur `f00a37a78f50`, volume `minefleet-reset-20261125t093602z_db-data` | même conteneur, non redémarré, même volume |
| Images | Cosign + provenance SLSA vérifiées pour les quatre images du manifeste (run `release-images` `50437666468`) | — |

## Séquence exécutée (UTC)

| # | Étape | Résultat observé |
|---|---|---|
| 0 | CI de `main` sur `11fff2b4` | `ci`, `e2e-isolation`, `security-static` : succès |
| A | `audit-staging-readonly.sh --live` 03:29 | 0 échec, 4 points en SKIP (inchangés) |
| B | `staging-release.sh plan` | `PLAN OK` : signatures, base saine en `0113`, montages, réseaux, ports et fonds PMTiles conservés |
| C | `verify-offsite-backup.sh minefleet-20261219T021701Z.dump.gpg` (image API `3965c691`) | `OFFSITE_RESTORE_OK`, 26 s |
| — | fenêtre : `pg_stat_activity` | 0 requête active ; dernière position GPS reçue le 16-12 (aucun traceur n'émet) |
| D | `staging-release.sh apply` 03:31 → 03:32 | smoke métier avant (11 contrôles) ; sauvegarde vérifiée et envoyée au coffre (`minefleet-20261219T033149Z.dump.gpg`, conservation 30 j) ; migrations `0114 → 0119` ; révision = toutes les têtes ; `api` et `web` remplacés seuls ; `/ready` ; smoke métier après (11 contrôles) ; exécution comparée ; `RELEASE OK` |
| E | `audit-staging-readonly.sh --live` 03:32 | 0 échec (A4 permissions et isolation PostgreSQL OK) |
| F | sonde d'isolation historique (`isolation-probe.py`, GET seulement, comptes fictifs `AUDITOR`) 03:33 | 164 lectures croisées : 140 × 404, 20 × 403, 4 × 200 à liste vide ; **0 fuite** (`ISOLATION_OK`) |
| G | sonde des routes de synthèse (`isolation-probe-p11.py`, GET seulement) | témoin sur son propre site : 18 × 200 ; site de l'autre société : **36 × 404** sur cockpits, rapports (lecture et export), analytique (production, carburant, maintenance, disponibilité, export production) et copilote ; **0 fuite** (`ISOLATION_OK`) |
| H | tâches planifiées après la mise à jour (03:34–03:35) | `minefleet-monitor`, `gps-signal-sweep`, `notify-deliver` : succès |

Note sur G : les premiers essais ont renvoyé 422 (paramètres `from`/`to` absents pour l'analytique, puis refusés
par les cockpits et rapports, qui rejettent les paramètres inconnus). Un 422 est un refus de forme avant toute
lecture ; la sonde ne le compte pas comme réussite et n'a été déclarée verte qu'après le témoin à 200.

## Retour arrière disponible

- Applicatif : `MF_STAGING_CHANGE_APPROVAL=rollback:11fff2b4fff96f975b343844dca0f8a817ee2bb9 bash staging-release.sh
  rollback /abs/release-11fff2b4.json` → images `3965c691`, schéma laissé en 0119 (compatible, revue §1).
- Schéma : pas de downgrade en recette ; restauration de `minefleet-20261219T033149Z.dump.gpg` avec accord.

## Journaux (hors dépôt, sur l'hôte, `~/minefleet-release/preuves/`, sans secret contrôlé)

| Fichier | SHA-256 |
|---|---|
| `audit-avant-11fff2b4.log` | `962542a4424be016d0032346816605490549c3de104341729837d2fc35d33e14` |
| `plan-11fff2b4.log` | `b6f487a3e6b7525e7a4293450cd5af923badd99de81f409fc26a38fa9487279a` |
| `verify-offsite-20261219.log` | `d5cd85756a4f91acf4c4ad05d467519efe6abc754d7b68d017103644877597fb` |
| `apply-11fff2b4.log` | `c25c58eabab3a695c27afa1d84e54ce067ed0cfc968e2a0c4550df4d72ae7837` |
| `audit-apres-11fff2b4.log` | `e1fa17713c135a004cbea053a6f0f51c16fad183ee2b6376312c9db7f718c60a` |
| `isolation-11fff2b4-20261219T0333Z.log` | `9adb4650b0da91db12cc0090ccdb1c744c129aaa4431299dd62e74bb65fde3b9` |
| `isolation-p11-11fff2b4.log` | `adb5be6e3207010f6c816eceaee8d7e4481e90315b0691841f25168246c7ff0b` |
| `isolation-probe-p11.py` | `b4ff0318012e6c4b1185b3a5e06643af3f84dfa9af633c36e8a0aa130e2c2321` |

## Protections GitHub de `main` (même accord, 19-12 ~03:25 UTC)

Avant : 5 contrôles requis, `enforce_admins` désactivé. Après : **9 contrôles requis** (backend, frontend,
tenant-isolation, browser-smoke, demo-journeys, backup-restore, ops-monitoring, SAST Python, Secret scanning),
**`enforce_admins` activé** ; force-push et suppression de `main` toujours interdits ; `strict` inchangé (faux).
L'ancien réglage est conservé hors dépôt pour un retour arrière. Non modifiés (hors du périmètre accordé) :
analyse de secrets GitHub, protection à la poussée, mises à jour de sécurité Dependabot.

## Suite

- P11-02 : la recette porte désormais la correction hors ligne ; l'essai physique iPhone en 9 étapes
  (`docs/OFFLINE_FIELD_ACCEPTANCE.md`) peut être fait par le propriétaire. L'incident reste **ouvert** jusque-là.
