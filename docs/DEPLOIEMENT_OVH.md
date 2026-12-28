# Déploiement sur OVH Cloud — environnement réel (recette puis production)

> Décision client (2026-10-26) : **pas de démo jetable**, mais le **vrai projet** déployé avec une configuration de production, alimenté pour l'instant de **données exclusivement fictives** pour les tests. Les données réelles n'arrivent qu'après levée des bloquants du §5.

## 1. Environnements
| `MF_ENV` | Usage | Données | Commande `seed-fictif` |
|---|---|---|---|
| `staging` (recette) | Tests fonctionnels, recette client, formation | **Fictives** (`minefleet seed-fictif`), tenants marqués `is_demo` | Autorisée |
| `production` | Exploitation réelle | Réelles | **Refusée** (US-1.30 A3) |

Même image, même `docker-compose.prod.yml`, même durcissement : seule la variable `MF_ENV` et le contenu changent. Recommandation : deux machines distinctes (recette et production) le moment venu, pour ne jamais mélanger données fictives et réelles.

## 2. À fournir par le client
| Élément | Détail |
|---|---|
| Machine | VPS ou instance Public Cloud OVH, **Ubuntu 24.04**, 2 vCPU / 4 Go RAM minimum pour la recette (dimensionnement non mesuré) |
| Accès SSH | IP + utilisateur sudo ; clé publique du poste de déploiement dans `~/.ssh/authorized_keys` (pas de mot de passe SSH) |
| Nom de domaine | Ex. `recette.<domaine>` : enregistrement DNS **A** vers l'IP (certificat HTTPS) |
| E-mail ACME | Adresse d'exploitation pour Let's Encrypt |

## 3. Architecture (une machine)
Deux variantes, même image et même base :
- **machine dédiée** : le service `caddy` du projet (profil `standalone-proxy`) publie 80/443 ;
- **serveur partagé** (cas du VPS actuel, qui héberge d'autres applications) : `docker-compose.edge.yml` attache la seule API au réseau Docker externe `edge` (alias `minefleet-api`) ; le proxy commun du serveur publie 80/443 et sert `vps-proxy-minefleet.caddy`. L'API est aussi publiée sur `127.0.0.1:8200` pour les vérifications par tunnel SSH.

Services :
- `caddy` (machine dédiée) ou proxy commun : seul point exposé (80/443), HTTPS automatique, en-têtes de sécurité ; `/api/*` vers l'API, tout le reste vers l'interface.
- **Compression et ETag** : le proxy ne doit pas compresser `/api/*`, car il suffixe l'ETag (`"7-zstd"`) renvoyé dans `If-Match`. L'API accepte ce suffixe depuis #984 ; la CI vérifie les deux cas avec un vrai Caddy (`frontend/e2e/proxy-etag.spec.ts`). Constat en lecture seule du 2026-12-14 : le fichier du proxy commun est conforme au modèle, mais la recette exécute encore `64222589`, antérieur à #984.
- `web` : interface (fichiers statiques Vite servis par Caddy, `frontend/Dockerfile`), non root, système de fichiers en lecture seule, aucun secret ; CSP stricte. Sur le serveur partagé, alias `minefleet-web` du réseau `edge`.
- `api` : image `runtime` non root ; secrets applicatifs `MF_APP_PASSWORD`, `MF_JWT_SECRET` et, si SMTP activé, `MF_SMTP_PASSWORD`. Aucun secret propriétaire PostgreSQL.
- `migrate` : tâche ponctuelle, seule à recevoir le secret `mf_owner`.
- `db` : PostgreSQL 16 + PostGIS, **aucun port publié**, nom d'hôte unique `minefleet-db` ; pas de base de test (`MF_CREATE_TEST_DB` absent).
- Limites mémoire : API 768 Mo, base 1 Go (serveur partagé).
- Processus API : `MF_API_WORKERS` (défaut 2, ≈ 170 Mo chacun en charge) ; débit mesuré et dimensionnement dans `docs/PERFORMANCE_DEMO.md` §5.
- `MF_FORWARDED_ALLOW_IPS` : seuls ces pairs (IP/CIDR) peuvent transmettre `X-Forwarded-For` (sinon usurpation d'IP possible : limitation de débit, audit). Machine dédiée : sous-réseau du projet ; serveur partagé : sous-réseau `edge` (risque résiduel : les autres conteneurs de `edge`, qui sont vos propres applications ; à restreindre à l'IP du proxy si elle est fixée).

## 4. Procédure (SSH, chaque étape journalisée)
1. Durcissement : mises à jour, `ufw` (22, 80, 443), `PasswordAuthentication no`, mises à jour de sécurité automatiques.
2. Docker Engine + plugin Compose (dépôt officiel).
3. Code : `git archive <commit> | ssh … tar -x` depuis le poste de déploiement (aucun identifiant GitHub sur le serveur), ou clone avec une **clé de déploiement en lecture seule**. Le commit déployé est noté dans `DEPLOYED_COMMIT`.
4. `infra/deploy/.env.prod` créé **sur le serveur** (secrets `openssl rand -hex 32`, droits `600`), `MF_ENV=staging`. Double authentification : `MF_MFA_ENCRYPTION_KEY` (32 octets base64url, voir `.env.prod.example`) **sauvegardée hors serveur** — sa perte rend tous les seconds facteurs invérifiables (retrait par l'administrateur puis réenrôlement). Limitation d'authentification : `MF_RATE_LIMIT_KEY` (au moins 32 caractères) obligatoire, **clé HMAC dédiée du secret JWT** — sa rotation remet à zéro les verrouillages en cours, sans effet sur les sessions ni les seconds facteurs.
5. Construire les images puis démarrer la base : `docker compose -f docker-compose.prod.yml --env-file .env.prod build api migrate web`, puis `docker compose ... up -d db`. `.env.prod` doit contenir `MF_PUBLIC_WEB_URL` (URL HTTPS de l'interface : liens d'invitation et de réinitialisation) et `MF_ALLOWED_ORIGINS` (même origine : contrôle du rafraîchissement de session).
6. `docker compose ... run --rm migrate`, puis démarrer/recréer `api`, `web` et le proxy choisi. La version applicative R3 exige les migrations `0008` et `0009` avant de servir les authentifications ; la tranche 1c ajoute `0010` (affectations). Serveur partagé : recopier `vps-proxy-minefleet.caddy` dans `~/vps-proxy/sites/minefleet.caddy` (adresse ACME renseignée) puis `~/vps-proxy/reload.sh`, qui valide avant de recharger.
7. Premier `PLATFORM_ADMIN` (`MF_BOOTSTRAP_PASSWORD` saisi de façon interactive) : `minefleet create-platform-admin`.
8. **Recette** : `minefleet seed-fictif >> comptes-recette.txt` (fichier `600` sur le serveur, jamais affiché dans un terminal partagé) → 2 sociétés fictives, 4 sites (dont 2 en UTC+1), 16 comptes (un par rôle et par société), 20 véhicules, 16 conducteurs, permis (valides, proches de l'échéance, expirés), habilitations. Les mots de passe sont affichés **une seule fois** à transmettre aux testeurs par un canal sûr.
9. Vérifications : `/api/v1/health` → 200, route protégée sans jeton → 401, certificat valide, `/` et `/affectations` → page de l'interface avec en-tête `Content-Security-Policy`, connexion d'un compte fictif dans le navigateur.
10. Sauvegarde : `backup.sh` en cron quotidien.

## 5. Conditions avant tout passage en production (données réelles)
| Bloquant | Référence |
|---|---|
| ~~MFA (TOTP) pour `PLATFORM_ADMIN`, `TENANT_ADMIN`, `HR`, `FINANCE`~~ — **livré (D-40)**, à valider en recette avec de vrais téléphones | C-03, SEC-04 |
| Avis juridique guinéen : base légale, hébergement hors Guinée, durées de conservation | C-01, C-08, C-09 |
| Sauvegardes chiffrées hors machine + test de restauration — **mécanisme livré (D-41)**, destination à choisir et à activer (§8) | SEC-15 |
| Limitation de débit partagée (pas en mémoire) et supervision/alertes | SEC-07, QA-32 |
| Envoi d'e-mails réel (fournisseur) au lieu de la capture locale | D-28, SEC-08 |
| Interface web et tests E2E (tranche 1c), revue sécurité finale | PLAN_LOT1 |
| Machine dédiée à la production, distincte de la recette | §1 |

### Configuration email et authentification après R3

`MF_MAIL_BACKEND=capture` reste autorisé en recette avec données fictives. Les captures sont privées (répertoire0700/fichiers0600), purgées à chaque nouvel envoi selon `MF_MAIL_CAPTURE_TTL_SECONDS` (24h par défaut). Sans nouvel envoi, elles persistent : l'exploitant doit aussi prévoir leur suppression à échéance. La capture est refusée au démarrage en `MF_ENV=production`.

Pour SMTP : `MF_MAIL_BACKEND=smtp`, `MF_SMTP_HOST`, `MF_SMTP_PORT`, `MF_SMTP_SENDER`, et si authentification requise le couple `MF_SMTP_USERNAME`/`MF_SMTP_PASSWORD`. `MF_SMTP_USE_SSL=true` utilise TLS dès la connexion; sinon STARTTLS est obligatoire, sans repli en clair. `MF_PUBLIC_WEB_URL` doit être l'URL HTTPS réelle de l'interface en recette/production. La construction du transport ne teste pas le réseau : vérifier l'envoi avec le fournisseur dans un environnement autorisé avant exploitation.

La demande anonyme de reset conserve sa réponse202 même si SMTP échoue; l'échec est journalisé par le code `email_delivery_failed`, sans destinataire ni lien. L'envoi s'exécute en tâche de fond du processus après réponse, sans file durable ni retry automatique : suivre les alertes et permettre une nouvelle demande après rétablissement. Les invitations administratives conservent un échec explicite du transport après création du compte.

Les compteurs sont partagés entre les deux workers par PostgreSQL, avec pool distinct et clés HMAC. La table `app.auth_failure_bucket` est globale mais ne contient aucune identité en clair; mf_app n'y possède aucun droit direct. Les fonctions bornées utilisent uniquement l'horloge DB. Capacité :10000 clés actives par namespace, puis refus conservateur des nouvelles clés; les expirées sont purgées lors d'un nouvel échec. La vérification du seuil et le constat d'échec étant distincts, des requêtes déjà en vol peuvent dépasser le seuil avant leur comptabilisation; ce mécanisme ne garantit pas un plafond strict de requêtes simultanées.

Le même secret JWT doit être utilisé par toutes les instances; sa rotation invalide les sessions signées et les empreintes de limiteurs précédentes. Superviser la disponibilité PostgreSQL et la saturation des compteurs. Les empreintes de refresh consommés sont bornées à1024 par session; au plafond, la session est révoquée et exige une nouvelle connexion. Elles restent stockées avec la session jusqu'à sa purge, qui doit faire partie de la politique de rétention.

Double authentification (D-40) : un compte `mfa_enabled` reçoit un défi après le mot de passe (`/auth/mfa/verify`) ; seule une session marquée `otp` donne accès et peut être rafraîchie. Les rôles sensibles sans second facteur sont limités à leur compte jusqu'à l'enrôlement (`MF_MFA_ENFORCEMENT=enroll`, défaut). Perte du téléphone : codes de récupération, sinon retrait par l'administrateur (`POST /users/{id}/reset-mfa`) ; pour un `PLATFORM_ADMIN`, `docker compose ... run --rm api minefleet reset-platform-mfa --email <e-mail>`. Seul `TENANT_ADMIN` actif d'une société : `minefleet reset-tenant-admin-mfa --tenant <code> --email <e-mail> --reference <demande de support>` (refusée s'il reste un autre administrateur actif).

## 6. Retour arrière

Le retour arrière par `git checkout` et reconstruction locale n'est plus la procédure cible : il ne garantit pas que les mêmes artefacts sont réutilisés. Pour staging, utiliser le manifeste et les images par digest décrits dans `docs/STAGING_RELEASE_ROLLBACK.md`.

Le rollback recrée uniquement l'API et l'interface avec les images précédentes dont le label OCI correspond au commit déclaré. Aucune migration n'est rétrogradée hors `local/test/ci` : le schéma reste en avant et les migrations doivent respecter une stratégie d'expansion/contraction compatible avec la version applicative précédente. Une restauration de sauvegarde relève d'une décision d'incident séparée, sur un environnement isolé, jamais d'un automatisme contre la base active.

## 7. Recette déployée (2026-10-26)
| Élément | Valeur |
|---|---|
| Serveur | VPS OVH `vps-235d8499.vps.ovh.net` (51.75.248.4), Ubuntu 26.04, **partagé** avec gestion-scolaire-pro, Kora et Kora Finance |
| Variante | Serveur partagé (`docker-compose.edge.yml`), `MF_ENV=staging`, répertoire `~/minefleet360` |
| Adresse | `https://minefleet.51-75-248-4.sslip.io` (pas de nom de domaine : nom sslip.io dérivé de l'IP, comme Kora) ; API sous `/api/v1/` (santé : `/api/v1/health`) |
| Données | Fictives : 2 sociétés, 4 sites, 18 comptes (dont l'administrateur plateforme), 20 véhicules, 16 conducteurs, permis et habilitations |
| Comptes | `~/minefleet360/infra/deploy/comptes-recette.txt` (`600`) : à récupérer puis supprimer |

Vérifié sur le serveur (via `127.0.0.1:8200`) : migrations à `0007` (head) ; `/health` 200 ; route protégée sans jeton 401 ; mauvais mot de passe 401 ; connexion d'un compte fictif 200 ; chaque société ne voit que ses 10 véhicules ; véhicule d'une autre société 404 ; compte d'une société refusé sur l'espace de l'autre 401 ; masquage des champs RH (téléphone, contrat…) pour OPS_MANAGER, visibles pour HR ; paramètre inconnu 422 ; DISPATCHER refusé en création de véhicule 403 ; sauvegarde `pg_dump` (fichier `600`, dossier `700`).

**Mise à jour du 2026-10-26/27 — tranche 1c (affectations + interface web)** : commit `6808ead` (PR #4) + correctif `1abbe97` (PR #6), noté dans `DEPLOYED_COMMIT`. Sauvegarde préalable `backups/minefleet-20261026T184903Z.dump`. Migrations `0007` → `0010` (R3 puis affectations), `MF_PUBLIC_WEB_URL` ajouté à `.env.prod`, services `api` et `web` recréés, site du proxy partagé remplacé (validé par `reload.sh`). Vérifié depuis l'extérieur : `/api/v1/health` 200 ; `/`, `/affectations`, `/activation` 200 (interface) ; `/api/v1/vehicle-assignments` sans jeton 401 ; en-tête `Content-Security-Policy` présent.
Incidents pendant le déploiement : (1) `docker compose run` sans `-T` lisait l'entrée standard et a interrompu le script distant après la migration — exécuter les commandes compose distantes avec `-T` / `</dev/null` ; (2) le conteneur `web` redémarrait en boucle (`operation not permitted`) à cause de la capacité de fichier du binaire Caddy sous `cap_drop: ALL` — corrigé par PR #6. Interface indisponible (502) pendant l'intervalle ; API restée disponible.

**Mise à jour du 2026-10-27 — écrans de saisie et d'administration** : commit `1340687` (PR #6 et #7), conteneur `web` seul reconstruit (serveur, infrastructure et base inchangés). Vérifié depuis l'extérieur : `/`, `/vehicules`, `/conducteurs`, `/affectations`, `/administration/sites` 200 ; API santé 200, route protégée sans jeton 401 ; CSP présente ; bundle servi identique au build testé (`index-guIX9EIZ.js`).

**Mise à jour du 2026-10-27 — double authentification (D-40)** : commit `d3b61f4` (PR #8, #9, #10). Sauvegarde préalable `backups/minefleet-20261027T183912Z.dump`. `MF_MFA_ENCRYPTION_KEY` générée **sur le serveur** (jamais affichée ni transmise), `MF_MFA_ENFORCEMENT=enroll` ; migration `0010` → `0011` ; `api` et `web` recréés. Vérifié depuis l'extérieur : santé 200 ; `/`, `/mon-compte/securite` 200 ; `/api/v1/me/mfa` sans jeton 401 ; `/api/v1/auth/mfa/verify` avec un défi invalide 401 ; CSP présente. Conséquence : les comptes fictifs `TENANT_ADMIN`, `HR`, `FINANCE` (et le `PLATFORM_ADMIN`) configurent une application d'authentification à leur prochaine connexion.
**À faire par l'exploitant** : sauvegarder la clé hors serveur (`ssh … "grep ^MF_MFA_ENCRYPTION_KEY= ~/minefleet360/infra/deploy/.env.prod"`, à lancer dans son propre terminal).

**Reste à faire par l'exploitant** (actions refusées à l'agent : configuration d'un autre projet et tâche planifiée persistante) :
1. ~~Exposition HTTPS~~ — **fait le 2026-10-26** : site copié dans `~/vps-proxy/sites/minefleet.caddy`, proxy commun rechargé, certificat Let's Encrypt obtenu ; `https://minefleet.51-75-248-4.sslip.io/api/v1/health` 200 depuis l'extérieur, autres sites du proxy toujours servis.
2. ~~Sauvegarde quotidienne~~ — **fait le 2026-10-26** : crontab de `ubuntu` = `17 2 * * * $HOME/minefleet360/infra/deploy/backup.sh >> $HOME/minefleet360/infra/deploy/backup.log 2>&1` (script testé en environnement minimal ; rétention locale 7 fichiers).
3. Copie hors machine chiffrée des sauvegardes (§5).

## 8. Copie des sauvegardes hors du serveur (D-41)
`backup.sh` délègue le chiffrement AES-256 et le transfert à `upload-offsite-backup.sh`. Le coffre reçoit uniquement le chiffré et son checksum SHA-256. La rétention distante ne cible que les noms canoniques MineFleet et exclut les autres objets. Le dispositif reste inactif tant que `offsite.env` n'existe pas.
1. Choisir la destination (OVH Object Storage, autre S3, serveur SFTP) et la déclarer : `rclone config` (nom du remote, ex. `ovh-s3`).
2. Phrase de chiffrement : `head -c 48 /dev/urandom | base64 > ~/.minefleet-offsite-passphrase && chmod 600 ~/.minefleet-offsite-passphrase` — **la conserver aussi dans un coffre** : sans elle, les copies sont illisibles.
3. `cp offsite.env.example offsite.env && chmod 600 offsite.env`, renseigner des valeurs simples `KEY=value` sans guillemets ni syntaxe shell. Le fichier et la phrase secrète doivent être non symboliques et en mode `400` ou `600`.
4. Lancer `./backup.sh` une fois et vérifier la présence du couple `.dump.gpg` / `.dump.gpg.sha256`, jamais du `.dump` clair, dans le remote.
5. **Test de restauration trimestriel minimum** : sur un hôte isolé et un volume temporaire chiffré, exécuter `MF_OFFSITE_RESTORE_TMPDIR=/volume/temp bash verify-offsite-backup.sh minefleet-...dump.gpg --api-image IMAGE_IMMUABLE`. Archiver la sortie expurgée, les heures, la version d'image et les durées observées. Ce test ne doit jamais cibler la base active.
