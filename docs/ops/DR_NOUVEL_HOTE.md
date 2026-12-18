# Reprise après sinistre — remise en service sur un hôte neuf (P9-27)

Procédure de l'étape 4 du réflexe d'incident (`DR_CAMPAGNE_R1_2026-12-16.md`, §5) : remonter MineFleet sur
une machine qui n'a jamais porté l'application, à partir du coffre de sauvegarde. Outil :
`infra/deploy/dr-rebuild-host.sh`. Le propriétaire approuve toute remise en service ; l'opérateur l'exécute.

## 1. Ce que fait le script

À partir **uniquement** du dépôt extrait au SHA voulu, d'un objet du coffre (`minefleet-AAAAMMJJTHHMMSSZ.dump.gpg`
et son `.sha256`), du fichier de la phrase de déchiffrement, des images API et web, et d'un compte **fictif** de
contrôle, il :

| # | Étape (chronométrée dans le rapport) | Refus / échec |
|---|---|---|
| 1 | préconditions : projet Compose `mfdr-…` absent (projet, conteneurs, réseau, volumes), ports `127.0.0.1` libres, dossier de travail neuf, empreinte SHA-256 de l'objet | **refus, code 3**, aucune action Docker |
| 2 | images : présence (tirage si référence par digest absente), révision (`--expected-revision`), tête Alembic attendue (étiquette `com.minefleet.alembic-head` de l'image API ou `--expected-head`) | refus code 3 si révision différente ou tête inconnue |
| 3 | déchiffrement `gpg` dans le dossier de travail (mode 700) ; le dump en clair est supprimé dès la copie dans la base | échec code 1 |
| 4 | configuration : `compose.env` (600) avec secrets **neufs** jamais affichés ; valeurs de l'exploitant facultatives (`--operator-env`) | — |
| 5 | base PostGIS neuve par `docker-compose.prod.yml` (même amorçage `infra/db/init` que la recette : rôles `mf_owner`, `mf_app`) ; la base vide est recréée pour recevoir le dump tel quel | arrêt si la base neuve contient déjà un objet |
| 6 | `pg_restore --exit-on-error` (propriétaires et droits conservés) | échec code 1 |
| 7 | contrôles : nombre de tables, tête Alembic **égale** à l'attendue, propriétaires, RLS forcée par société et fail-closed sous `mf_app`, décisions de roue immuables (`restore-gates.sql`, partagé avec `verify-restore.sh`), empreinte de contenu facultative (`--expected-fingerprint`) | **tête différente : refus code 3** ; autres : échec code 1 |
| 8 | démarrage de l'API et de l'interface (images fournies, `--no-build --pull never`) | échec code 1 |
| 9 | `/api/v1/health` et `/api/v1/ready` en 200 | échec code 1 |
| 10 | page web servie (racine de l'application et script versionné) | échec code 1 |
| 11 | lecture métier authentifiée : connexion du compte fictif, `/me`, `/sites`, `/vehicles`, au moins un site et un engin visibles (API connectée en `mf_app`, RLS active) | échec code 1 |

Le rapport `rapport.json` (dossier de travail) contient les durées par étape, les empreintes (objet chiffré et dump
en clair), les identifiants et révisions des images, la tête Alembic attendue et restaurée, le nombre de tables et
les codes HTTP. Il ne contient **aucun** mot de passe, jeton, e-mail ni donnée métier (seul le code de société du
compte de contrôle y figure).

### Garde-fous

- Nom de projet imposé `mfdr-<minuscules, chiffres, tirets>` : `minefleet`, la démo ou un autre SaaS sont
  impossibles par construction. Toutes les commandes Compose portent `-p <projet>` ; `COMPOSE_PROJECT_NAME`,
  `COMPOSE_FILE` et `COMPOSE_PROFILES` hérités sont ignorés.
- Ports publiés sur `127.0.0.1` seulement (`docker-compose.dr.yml`) ; la base n'a aucun port publié.
- Suppression (`down -v`) **seulement** du projet du script : `--teardown` (projet créé par la même exécution)
  ou `--destroy --project mfdr-… --workdir <dossier>` (refusé si `compose.env` du dossier ne désigne pas ce
  projet ou si un conteneur ne porte pas l'étiquette `com.minefleet.dr-rebuild=<projet>`).
- Sans `--teardown`, l'instance reste en service sur `127.0.0.1` : c'est la remise en service.

## 2. Prérequis de l'hôte neuf

- Linux avec Docker Engine et Docker Compose v2, `gpg`, `python3`, `openssl`, `sha256sum`, `git`, `rclone`
  (pour tirer l'objet du coffre) et, pour des images signées, `cosign`.
- Mémoire : base (1 Go max), API (768 Mo max), web (128 Mo max) selon `docker-compose.prod.yml`.
- Accès en lecture au coffre (clé B2 de lecture, **hors dépôt**) et la phrase de déchiffrement (gestionnaire de mots
  de passe du propriétaire, prérequis P2 de la campagne R1).
- La clé `MF_MFA_ENCRYPTION_KEY` **d'origine** (sauvegardée hors serveur, cf. `docker-compose.prod.yml`) : sans
  elle, les seconds facteurs TOTP restaurés sont illisibles (réenrôlement par `minefleet reset-platform-mfa` et par
  les administrateurs de société).
- Un compte de contrôle **fictif** présent dans la sauvegarde (fichier au format de `business-smoke.py` :
  `MF_SMOKE_WORKSPACE`, `MF_SMOKE_EMAIL`, `MF_SMOKE_PASSWORD`, `MF_SMOKE_TOTP_SECRET` si MFA ; mode 600).

## 3. Pas à pas

```bash
# 1. Dépôt au SHA de la version en service (celui des images)
git clone https://github.com/skaba89/minefleet360.git && cd minefleet360 && git checkout <sha>

# 2. Objet du coffre (dernier point ; s'il est refusé, prendre le précédent)
rclone lsf "$MF_OFFSITE_REMOTE" --files-only --include 'minefleet-*.dump.gpg' | sort | tail -1
mkdir -m 700 ~/dr-coffre
rclone copyto "$MF_OFFSITE_REMOTE/<objet>" ~/dr-coffre/<objet>
rclone copyto "$MF_OFFSITE_REMOTE/<objet>.sha256" ~/dr-coffre/<objet>.sha256

# 3. Images signées : vérifier la signature comme staging-release.sh avant de les utiliser
cosign verify --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-identity-regexp '^https://github\.com/skaba89/minefleet360/\.github/workflows/release-images\.yml@refs/(heads/main|tags/v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.]+)?)$' \
  ghcr.io/skaba89/minefleet360/api@sha256:<digest>
# (idem pour l'image web)

# 4. Valeurs de l'exploitant (facultatif, mode 600) : MF_MFA_ENCRYPTION_KEY d'origine, MF_SMTP_*, MF_PUBLIC_WEB_URL…
#    Liste fermée de clés ; jamais affichées.

# 5. Remise en service
bash infra/deploy/dr-rebuild-host.sh --project mfdr-reprise-1 \
  --object ~/dr-coffre/<objet> --passphrase-file /chemin/phrase \
  --api-image ghcr.io/skaba89/minefleet360/api@sha256:<digest> \
  --web-image ghcr.io/skaba89/minefleet360/web@sha256:<digest> \
  --smoke-credentials /chemin/compte-fictif.env --operator-env /chemin/exploitant.env \
  --expected-revision <sha> --env staging
```

Lire `~/minefleet-dr/mfdr-reprise-1/rapport.json` : `resultat` doit valoir `REMISE_EN_SERVICE_CONTROLEE`.

6. **Bascule (manuelle, hors script)** : proxy HTTPS (`docker-compose.edge.yml` sur un proxy partagé, ou profil
   `standalone-proxy` avec `Caddyfile`), DNS vers le nouvel hôte, certificat, puis `business-smoke.py` sur l'URL
   publique. Réactiver la sauvegarde quotidienne (`backup.sh`, `offsite.env`) et la supervision sur le nouvel hôte.
7. Prévenir les utilisateurs de la perte de données entre l'horodatage de l'objet et l'incident (RPO).

En cas d'échec : le journal des services du projet est affiché, l'instance reste en place pour diagnostic ;
la supprimer par `bash infra/deploy/dr-rebuild-host.sh --destroy --project mfdr-reprise-1 --workdir <dossier>`.

## 4. Ce que la CI prouve — et ne prouve pas

Le job `backup-restore` (`.github/workflows/ci.yml`) exerce le script à chaque PR sur l'exécuteur GitHub, machine
vierge distincte du VPS :

1. `dr-synthetic-source.sh` monte une source **fictive** (`docker-compose.prod.yml`, migrations de la révision,
   `minefleet seed-fictif`), la sauvegarde comme `backup.sh` et calcule son empreinte de contenu ;
2. `upload-offsite-backup.sh` la chiffre dans un coffre **local** rclone ; l'objet et son `.sha256` en sont tirés ;
3. `dr-rebuild-host.sh` remonte l'instance avec l'image API et l'image web **construites à la révision**
   (révision vérifiée), compare l'empreinte de contenu, puis contrôle `/health`, `/ready`, la page web et la
   lecture métier du compte DISPATCHER fictif de `fictif-minier` ;
4. refus rejoués : projet existant (l'instance nominale survit et répond encore), port pris, empreinte altérée,
   tête Alembic différente (avec nettoyage de ce seul projet) ; aucun conteneur, volume ni réseau `mfdr-` ne reste.

**La CI ne prouve pas** :

- des **données réelles** ou la recette : la source est fictive et générée à chaque exécution ;
- un **second hôte physique** du propriétaire : l'exécuteur est un autre hôte, mais éphémère et non dimensionné
  comme la cible ;
- le **DNS, le TLS, le proxy public** et la bascule du trafic (étape 6, manuelle) ;
- le **coffre B2 réel** (coffre local rclone) ni la clé de lecture B2 du nouvel hôte ;
- la **signature des images** (images construites dans le job, non signées) ; sur un hôte réel, `cosign verify`
  avant l'exécution (étape 3) ;
- la conservation des seconds facteurs : la CI utilise une clé MFA neuve et un compte sans MFA ;
- la reprise des tâches planifiées, des captures de courrier et du stockage documentaire (hors base).

Les durées mesurées en CI sont des preuves de l'exercice synthétique, pas un engagement RTO.
