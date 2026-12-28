# Passerelle IA DSIG (P06-D, audit d'intégration P9-10)

**Mise à jour du 28-12-2026 : activée sur la seule démo (données fictives), avec l'accord du propriétaire. Coupée en recette et en production.**

**État au 18-12-2026 : code prêt, coupé par défaut. Aucun échange réel avec la passerelle n'a été effectué**, ni en P06-D, ni lors de l'audit P9-10 du 17 décembre 2026, ni lors de la préparation P11-04 du 18 décembre 2026 (aucun conteneur démarré, aucune clé créée). L'IA n'est **pas disponible** dans MineFleet tant que le plan d'activation P11-04 n'a pas été exécuté avec l'accord du propriétaire. Les tests utilisent un serveur HTTP local qui applique le contrat relu dans le code de la passerelle.

## Usage

Un seul : le bouton « Rédiger une synthèse » de l'écran Qualité des données (`GET /api/v1/data-quality/summary`, même permission que le rapport). Le texte est d'abord calculé par l'application ; la passerelle ne fait que reformuler les écarts chiffrés. Ce qui est sans écart, sans donnée ou non autorisé est ajouté mot pour mot par l'application, et sans écart aucun appel n'est fait. Aucune décision n'en dépend.

Raison (essai réel sur données fictives, démo, 28-12-2026, `qwen3:8b`) : le modèle confondait deux contrôles voisins et changeait « aucune donnée sur les capteurs sans roue » en « des capteurs n'ont pas de roue ». La consigne réduite a rendu deux textes exacts, en 17 et 29 s (45 s auparavant). Après une pause, le chargement du modèle dépasse 60 s : le texte calculé est alors servi.

## Ce qui part

Des libellés fixes, des totaux et la durée de la période. Ni société, ni site, ni engin, ni personne. L'en-tête `X-Request-ID` est un identifiant aléatoire tiré à chaque appel, sans rien de la société. La demande, la réponse et la clé ne sont pas journalisées. Le journal `app.ai_gateway` contient le résultat, le statut HTTP, le code d'erreur de la passerelle (s'il a la forme d'un code fixe), l'identifiant de corrélation et la durée.

## Versions constatées (17 décembre 2026)

| Source | Version | Remarque |
|---|---|---|
| Dépôt `skaba89/dsig-ai-gateway`, branche `main` | `1f6b630` (17-12-2026), `version="0.5.0-dev"` dans `app/gateway/main.py` | Contrat de `POST /v1/chat` identique à `fe1ecf6` (relu en P06-D) : `contracts/chat.py`, `contracts/common.py`, `routers/chat.py`, `auth.py`, `deps.py`, `limiter.py` et `quota.py` n'ont pas changé. Seul ajout entre les deux : `AI_NUM_THREAD`. |
| Dossier `~/dsig-ai-gateway` du VPS | « recette V0.1 » (`README.md`), un seul fichier `app/main.py` de 40 lignes | Ce n'est pas un dépôt git. Son conteneur `dsig-ai-gateway-gateway-1` est arrêté depuis le 9 décembre. Contrat différent (voir plus bas). |
| Images en service sur le VPS | `dsig-ai-gateway:demo-gsp-20261217`, `dsig-ai-gateway:local` | Utilisées par les démos Gestion scolaire et Kora. Aucune étiquette de révision : leur version n'est pas vérifiable sans les interroger, ce qui n'a pas été fait. |

**Il faut donc que DSIG désigne l'instance et la révision visées pour MineFleet** ; le connecteur est aligné sur `main`.

## Contrat réel de `POST /v1/chat` (`main` 1f6b630)

| Élément | Passerelle | Connecteur MineFleet |
|---|---|---|
| Authentification | `Authorization: Bearer <clé>` ; la clé est comparée à son empreinte SHA-256 dans le fichier de clés, rechargé à chaud. La clé porte tenant, application et portées ; la route exige la portée `chat`. | Envoie `Bearer`. Aucune donnée de société dans la demande : le tenant de la passerelle est déduit de la clé. |
| Corps | `{prompt: 1..6000 caractères, max_tokens: 1..256 (128 par défaut), model?: ≤ 64}`, champs inconnus refusés ; `Content-Length` obligatoire, 32 768 octets au plus. | `{prompt, max_tokens: 256}`, JSON UTF-8. Bornes contrôlées **avant** l'appel (corrigé en P9-10) : hors bornes, raison `REFUSED`, aucun appel. Pas de `model` : la passerelle choisit. |
| En-têtes facultatifs | `X-Request-ID` repris s'il respecte `^[A-Za-z0-9][A-Za-z0-9_-]{7,63}$`, renvoyé en réponse. | Envoie un identifiant aléatoire de 32 caractères (ajouté en P9-10). |
| Réponse 200 | `{model, text, request_id, usage: {prompt_tokens, completion_tokens, duration_ms}}` | Lit `text` et `model`, ignore le reste. |
| Erreurs | Enveloppe `{"error": {"code", "message", "request_id"}}` | Le code est seulement journalisé. |
| 400 `model_not_allowed`, 403 `forbidden`, 413 `body_size`, 422 `validation_error` | — | `REFUSED`, compte comme un échec. |
| 401 `unauthorized` (+ `WWW-Authenticate: Bearer`) | clé absente, inconnue, désactivée ou expirée | `REFUSED`, compte comme un échec. |
| 429 `rate_limited` / `busy` / `quota_exceeded` + `Retry-After` (secondes) | intervalle par clé, file pleine ou attente dépassée, quota | `BUSY`, ne compte pas comme un échec. **`Retry-After` respecté** (corrigé en P9-10) : plus aucun appel de ce processus pendant ce délai, borné à 300 s. |
| 503 `model_unavailable`, `no_model_available` (+ `Retry-After: 30`), `quota_unavailable` (+ `Retry-After: 30`), `key_store_invalid` | moteur en panne, disjoncteur du modèle ouvert, compteur de quota injoignable, fichier de clés illisible | `UNAVAILABLE`, compte comme un échec ; `Retry-After` respecté. |

### Admission, délais et quotas côté passerelle (valeurs par défaut de `app/gateway/config.py`)

- Une seule inférence à la fois. Jusqu'à 4 appelants attendent (`INFERENCE_MAX_WAITERS`), chacun 30 s au plus (`INFERENCE_MAX_WAIT_S`) ; au-delà, 429 `busy`.
- 5 s au moins entre deux appels d'une même clé (`RATE_MIN_INTERVAL_S`), sinon 429 `rate_limited`. **Une seule clé MineFleet sert tous les processus et toutes les sociétés** : au plus un appel toutes les 5 s pour tout MineFleet.
- Délai vers le moteur : 180 s (`AI_TIMEOUT_S`). Plafond de 256 jetons de réponse (`AI_MAX_TOKENS_CAP`).
- Disjoncteur par modèle : 3 échecs, 30 s de pause, puis `503 no_model_available`.
- Quotas : aucun par défaut (`Unlimited`). Actifs seulement avec `QUOTAS_ENABLED` et Valkey ; plans proposés dans `app/gateway/quotas/plans.json` (par exemple `starter` : 300 demandes par jour, 200 000 jetons par mois). Une demande en erreur ne consomme pas de quota.
- Journal d'audit : une ligne par demande avec identifiant, méthode, chemin, statut, tenant et durée ; jamais le texte. Pas de journal d'accès uvicorn (`--no-access-log`) ; au plus 8 connexions simultanées (`--limit-concurrency 8`, 503 au-delà).
- Autres routes (non utilisées par MineFleet) : `/v1/rag/*` (RAG), `/v1/documents/extract` et `/analyze` (OCR, analyse), `/v1/jobs`, `/v1/quality/dossiers`, `/v1/usage`, `/v1/models`, `/v1/admin/*`, `/healthz`, `/readyz`, `/metrics`. MineFleet ne doit recevoir que la portée `chat`.

### Instance V0.1 de `~/dsig-ai-gateway` : écarts si elle était retenue

Corps `{prompt, max_tokens}` sans refus des champs inconnus ; aucune portée (toute clé du fichier ouvre `/v1/chat`) ; erreurs `{"detail": "..."}` ; 429 sans `Retry-After` dès qu'une inférence est en cours ou moins de 5 s après l'appel précédent de la même clé (pas de file d'attente) ; 503 `Model unavailable`. Le connecteur reste compatible (mêmes champs `text` et `model`), mais sans pause demandée par la passerelle. Le `README.md` de ce dossier la décrit comme un prototype de recette (clés en clair sur disque, conteneur en root). **Elle n'est pas recommandée pour MineFleet.**

## Comportement du connecteur

| Situation | Raison affichée à l'API | Effet |
|---|---|---|
| Passerelle coupée | `DISABLED` | texte calculé, aucun appel |
| Quota, saturation, appel déjà en cours dans ce processus, pause `Retry-After` d'un 429 | `BUSY` | texte calculé |
| Clé ou demande refusée, demande hors bornes du contrat | `REFUSED` | texte calculé |
| Panne, délai dépassé, coupe-circuit ouvert, pause `Retry-After` d'un 503 | `UNAVAILABLE` | texte calculé |
| Réponse hors contrat | `INVALID_RESPONSE` | texte calculé |
| Nombre absent du rapport, ou phrase coupée | `UNFAITHFUL` | texte du modèle écarté |

Un appel n'est jamais rejoué. Le repli est déterministe : le texte calculé est construit avant l'appel, ne dépend que du rapport, et l'écran dit pourquoi l'IA n'a pas servi (`fallback`). Trois échecs de suite suspendent les appels 60 secondes, par processus. Un appel à la fois par processus. Le délai `MF_AI_GATEWAY_TIMEOUT_SECONDS` (20 s par défaut, 60 au plus) borne la connexion et l'attente de la réponse, et une échéance globale borne la lecture du corps : un corps envoyé au compte-gouttes est abandonné à l'échéance. Ni proxy d'environnement, ni redirection suivie. La connexion PostgreSQL est rendue avant l'attente.

**Limite :** le contrôle porte sur les nombres, pas sur le sens. Un texte peut associer un bon nombre au mauvais constat ; l'écran demande donc de relire et les totaux restent affichés dessous.

## Risques

1. **Délai trop court sous charge.** La passerelle peut garder la demande jusqu'à 30 s en file avant l'inférence ; MineFleet abandonne à 20 s et compte un échec. La route ne vérifie pas la déconnexion de l'appelant (aucun `is_disconnected` dans `app/gateway`) : l'inférence abandonnée par MineFleet est probablement exécutée quand même, et consomme le quota si les quotas sont actifs. Le délai doit être fixé après mesure en recette.
2. **Clé partagée entre sociétés.** Une clé unique implique un quota, un intervalle de 5 s et une file communs à toutes les sociétés MineFleet : une société très active peut priver les autres de synthèse IA (le texte calculé reste servi). Aucune donnée d'une société ne part, donc pas de fuite entre sociétés.
3. **Réseau.** Le réseau `private` de la passerelle (`internal: true`) contient aussi Ollama, joignable sans authentification : MineFleet ne doit pas le rejoindre.
4. **Version non vérifiable des images en service** (aucune étiquette de révision).
5. **État par processus** du coupe-circuit et de la pause : avec plusieurs processus d'API, chacun peut faire un premier appel.


L'ancienne liste « Activation en recette » (P9-10) est remplacée par le plan P11-04 ci-dessous.

## P11-04 — Préparation de l'activation (18 décembre 2026)

**Rien n'a été activé.** Aucun conteneur, volume, image, réseau ni modèle n'a été créé, modifié ou démarré sur le VPS ; aucune clé n'a été créée ; aucun modèle n'a été téléchargé. Constats faits en lecture seule (`docker ps`, `docker inspect` sans les variables secrètes, `docker images`, `free -m`, `nproc`, `df`, `/proc/meminfo`) et par lecture du dépôt `skaba89/dsig-ai-gateway` (API GitHub, sans clone ni écriture).

### 1. Audit de la passerelle

| Élément | Constat |
|---|---|
| Révision de `main` | `79c05ff` (18-12-2026 07:15 UTC). Aucune étiquette ni version publiée (`git tag` et releases vides). `version="0.5.0-dev"` dans `app/gateway/main.py`. |
| Contrat `/v1/chat` depuis l'audit P9-10 (`1f6b630`) | **Inchangé.** Entre `1f6b630` et `79c05ff`, seuls `app/Dockerfile` (retrait de pip), le RAG (`rag/trust.py`, `routers/rag.py`), `docs/SECURITY.md` et un banc de qualification ont changé. |
| Image `dsig-ai-gateway:local` (créée le 09-12 05:00 UTC, base de la démo GSP et de Kora démo) | Révision non étiquetée ; le dernier `main` antérieur est `b915c8a`. Entre `b915c8a` et `1f6b630`, le contrat HTTP de `/v1/chat` (corps, réponses, codes d'erreur, `Retry-After`, `X-Request-ID`) est le même ; ont changé : file d'attente à priorités (`INFERENCE_APP_PRIORITIES`), `AI_NUM_THREAD`, sonde mémoire du moteur, refus des doublons dans le fichier de clés, et la **réserve mémoire minimale de 3 072 Mio** (absente avant). Déduction par dates, **non vérifiée** dans l'image (il aurait fallu créer un conteneur). |
| Image `dsig-ai-gateway:demo-gsp-20261217` | `local` + correctif de la démo GSP (`~/gsp-demo/ia/build-gateway`) : contrôle mémoire avant rechargement ; accepte `HOST_RESERVE_MIB=1024`. Propre à la démo GSP. |
| Authentification | `Authorization: Bearer` ; empreinte SHA-256 dans le fichier de clés v2 (`scripts/keys.py`), rechargé à chaud ; la clé porte tenant, application, portées, expiration. Clés révocables (`disable`) et renouvelables avec recouvrement (`rotate`, 168 h au plus). |
| Tenant | Déduit de la clé ; MineFleet n'envoie aucune donnée de société. |
| Admission | Une inférence à la fois **par instance de passerelle** ; intervalle minimal par clé ; file bornée en nombre et en attente ; 429 + `Retry-After`. Réserve mémoire de l'hôte vérifiée avant chaque chargement de modèle : `MemAvailable < HOST_RESERVE_MIB + memory_mib du modèle non chargé` → modèle refusé → `503 no_model_available`. `--limit-concurrency 8` (uvicorn). |
| Délais | `AI_TIMEOUT_S` (180 par défaut) vers le moteur ; `INFERENCE_MAX_WAIT_S` (30) en file. La route ne surveille pas la déconnexion de l'appelant. |
| Quotas | Coupés par défaut ; `QUOTAS_ENABLED` exige Valkey ; plans dans `app/gateway/quotas/plans.json`. |
| Métriques | `GET /metrics` (Prometheus) protégé par la portée `metrics:read` : requêtes par route et statut, durée, inférences par issue, jetons par tenant, refus de quota, disjoncteur du modèle. `/healthz` (processus) et `/readyz` (Ollama, modèle installé, clés) sans authentification. |
| `X-Request-ID` | Repris s'il respecte `^[A-Za-z0-9][A-Za-z0-9_-]{7,63}$`, renvoyé en réponse et écrit dans le journal d'audit. |

**Écarts entre le connecteur et la passerelle** (fichiers du dépôt MineFleet) :

1. Délais incompatibles avec les valeurs par défaut de la passerelle : MineFleet abandonne à `MF_AI_GATEWAY_TIMEOUT_SECONDS` (20 s par défaut, 60 au plus, `backend/app/core/config.py` l. 181) alors que la passerelle peut attendre 30 s en file puis 180 s de génération. **Traité côté instance** : `infra/ai-gateway/compose.yaml` fixe 10 s de file + 45 s de génération = 55 s < 60 s, à condition de régler `MF_AI_GATEWAY_TIMEOUT_SECONDS=60` (valeur de travail).
2. `max_tokens` fixé à 256 (`backend/app/core/ai_gateway.py`, `MAX_TOKENS`, et l'appel de `complete`) pour une synthèse demandée en 50 mots au plus. Sur processeur, la durée suit le nombre de jetons. La passerelle peut plafonner côté serveur (`AI_MAX_TOKENS_CAP`) ; un plafond trop bas tronque le texte, qui est alors écarté (`UNFAITHFUL`). À décider après mesure.
3. Coupe-circuit et pause par processus : l'API tourne avec `MF_API_WORKERS` (2 par défaut, `infra/deploy/docker-compose.prod.yml` l. 92) ; deux appels simultanés sont possibles, le second reçoit `429 rate_limited` (intervalle de 5 s par clé) → `BUSY`, texte calculé. Acceptable.
4. Métriques : MineFleet n'a pas de point Prometheus. Ajouter une route exigerait `main.py` et `authz_matrix.yaml` (réservés) : **non fait**. Les mesures MineFleet viennent du journal structuré (ci-dessous) ; les mesures passerelle de son `/metrics` avec une clé `metrics:read` distincte, jamais donnée à l'API MineFleet.
5. Sonde d'observabilité (`infra/deploy/probe-observability.py`, `MF_OBS_AI_GATEWAY_URL`) : elle tourne sur l'hôte et la passerelle n'a aucun port publié. Le nom `minefleet-ai-gateway` n'est résolu que dans les réseaux Docker. À l'activation, soit laisser la sonde coupée et suivre l'état de santé Docker (`docker inspect --format '{{.State.Health.Status}}' minefleet-ai-gateway-1`), soit renseigner l'adresse privée du conteneur (http privé accepté par la sonde) après avoir vérifié que l'hôte la joint sur un réseau interne. **Non vérifié.**
6. Version : aucune route ne donne la révision (OpenAPI coupée). La révision et le condensat de l'image doivent être consignés par le propriétaire au démarrage.

### 2. Ressources du VPS (18-12-2026, 16:46 UTC)

| Mesure | Valeur |
|---|---|
| Processeurs | 6 |
| Mémoire | 11 671 Mio au total, **3 781 à 3 981 Mio disponibles** (`MemAvailable`), échange 4 095 Mio **entièrement occupé** (0 libre) ; pression mémoire faible à l'instant de la mesure |
| Disque `/` | 96 Go, 77 Go utilisés, **20 Go libres** (80 %) |
| Charge | 1,8 à 2,5 |
| IA de la démo GSP | `gsp-demo-ia-ollama-1` (`ollama-cpu:0.40.22`, 2 560 Mio, 2 CPU, `cpu_shares` 128, modèle `gsp-qwen3:1.7b` **non chargé** au moment de la mesure, maintien 5 min) et `gsp-demo-ia-gateway-1` (384 Mio, 0,5 CPU, `HOST_RESERVE_MIB=1024`, `AI_TIMEOUT_S=110`) sur le réseau interne `gsp-demo_demo-ia`. Selon `~/gsp-demo/LISEZMOI.md`, il lui faut 2 824 Mio libres pour charger son modèle. |
| Autres passerelles | `kora-demo-ia-gateway-1` (`dsig-ai-gateway:local`, sans moteur : `ollama-absent.invalid`), `ia-essai-page-1` (`demo-gsp-20261217`, 128 Mio). |

**Conséquence chiffrée :**

- Passerelle de `main` (réserve ≥ 3 072 Mio) + modèle 1,7B (1 800 Mio) : le chargement exige **4 872 Mio disponibles**. Avec 3,8 à 4,0 Go aujourd'hui, la passerelle MineFleet répondrait `503 no_model_available` à chaque appel : **non activable en l'état**, quoi qu'on fasse côté MineFleet.
- Avec une image à réserve abaissée (comme celle de la démo GSP, 1 024 Mio) : le modèle MineFleet se chargerait (2 824 Mio requis), mais il occuperait environ 1,7 Gio ; il resterait ~2,1 Go, **sous le seuil de 2 824 Mio de la démo GSP**, dont l'IA répondrait alors 503 tant que le modèle MineFleet est en mémoire. Les deux IA ne peuvent pas cohabiter chargées avec la mémoire actuelle (et sans échange libre, un dépassement finit en OOM).

### 3. Coexistence avec les présentations

- **22-12 (MineFleet)** : la présentation se fait sans IA (`docs/qa/PRESENTATION_2026-12-22.md`). Ne rien démarrer avant ni pendant ; l'instance `~/minefleet-demo` et le candidat `0c144291` ne sont pas concernés par ce lot.
- **26-12 (Gestion Scolaire)** : la démo GSP dépend de `gsp-demo-ia-*` et du modèle `qwen3:1.7b`. Ne rien démarrer qui consomme de la mémoire avant la fin de cette démo.
- **Fenêtre d'activation proposée : après le 26-12**, une fois la démo GSP terminée et son IA arrêtée par son propriétaire, ou après libération de mémoire constatée (`MemAvailable` ≥ 4 872 Mio + marge pour la passerelle de `main`).

### 4. Instance dédiée proposée (prête, non démarrée)

Fichiers : `infra/ai-gateway/compose.yaml`, `infra/ai-gateway/.env.example`, `infra/ai-gateway/models.json`, `infra/ai-gateway/Modelfile`, `infra/deploy/docker-compose.ai-gateway.yml`. Leurs invariants (aucun port, réseaux internes, limites, confinement, budget de délai, absence de secret) sont vérifiés sans démarrage par `backend/tests/test_ai_gateway_deploy.py`.

- **Projet Compose `minefleet-ai`** : `ollama` (2 560 Mio, 2 CPU, `cpu_shares` 128, maintien 2 min, file 2) et `gateway` (384 Mio, 0,5 CPU, lecture seule, `cap_drop: ALL`, `no-new-privileges`, utilisateur non root). Images désignées par le propriétaire, jamais tirées (`pull_policy: never`). Pas de redémarrage automatique pendant la qualification (`restart: no`).
- **Réseaux** : `minefleet-ai-moteur` (passerelle ↔ Ollama) et `minefleet-ai-api` (passerelle ↔ API MineFleet), tous deux `internal: true`. **Aucun port publié**, pas de lien avec `edge`. Seule l'API rejoint `minefleet-ai-api` (surcharge `docker-compose.ai-gateway.yml`) ; Ollama, sans authentification, reste injoignable depuis l'API.
- **URL côté MineFleet** : `MF_AI_GATEWAY_URL=http://minefleet-ai-gateway:8000` (nom sans point, accepté en HTTP par `config.py`).
- **Modèle** : `mf-qwen3:1.7b`, variante locale de `qwen3:1.7b` (2 fils, température 0,2, consigne neutre en français). Valeurs de travail.

**Réutiliser l'Ollama de la démo GSP : non recommandé** (et exclu avant le 26-12) :
1. l'API MineFleet ou une passerelle MineFleet devrait rejoindre `gsp-demo_demo-ia`, réseau d'un autre projet où Ollama répond sans authentification ;
2. le seul modèle installé, `gsp-qwen3:1.7b`, porte une consigne « gestion scolaire » ; un autre modèle chasserait le sien (`OLLAMA_MAX_LOADED_MODELS=1`) et chaque bascule rechargerait un modèle pendant la démo ;
3. deux passerelles devant un même moteur ont deux files indépendantes : la file GSP ne protège plus la démo, les inférences MineFleet s'intercalent ;
4. la mémoire du moteur GSP (2 560 Mio) est dimensionnée pour un seul modèle.

Une **mutualisation réelle** (une seule passerelle DSIG, un seul moteur, un tenant par application, priorités `INFERENCE_APP_PRIORITIES`, quotas par tenant) est la cible logique après le 26-12 ; c'est une décision d'architecture DSIG, hors de ce lot.

**Clé et tenant à créer par DSIG / le propriétaire** (rien n'est créé ici) : tenant `minefleet`, application `minefleet-api`, **portée `chat` seule**, avec expiration et rotation prévues ; fichier de clés dédié hors dépôt (`MF_AI_KEYS_FILE`), 0600. Une clé `metrics:read` distincte, seulement si un collecteur Prometheus est installé.

**Valeurs de travail (NON QUALIFIÉES)** : file 10 s, 2 en attente, génération 45 s, intervalle 5 s par clé (au plus 720 appels par heure pour tout MineFleet), 256 jetons au plus, `MF_AI_GATEWAY_TIMEOUT_SECONDS=60`, maintien du modèle 2 min, quotas de la passerelle coupés (sinon plan `starter` proposé par DSIG : 300 demandes par jour, 200 000 jetons par mois, avec Valkey en plus).

### 5. Connecteur MineFleet : ce qui a été ajouté en P11-04

Déjà présents avant ce lot : coupe-circuit (3 échecs, 60 s), respect de `Retry-After` (borné à 300 s), un appel à la fois par processus, bornes du contrat vérifiées avant l'appel, délai global, ni proxy ni redirection, repli sur le texte calculé.

Ajouté (`backend/app/core/ai_gateway.py`, `backend/app/data_quality/summary.py`, tests dans `backend/tests/test_ai_gateway.py`, serveur HTTP local, aucun appel réseau réel) :

- **Une ligne structurée par tentative**, y compris quand le coupe-circuit, une pause ou un appel déjà en cours empêchent l'envoi (`ai_short_circuit=true`) : `ai_event=attempt`, `ai_outcome`, `ai_status`, `ai_code`, `ai_duration_ms`, `gateway_request_id`. OK en INFO, le reste en WARNING. Passerelle coupée : aucune ligne.
- **Corrélation** : le formateur JSON ajoute `request_id` (requête MineFleet) ; `gateway_request_id` est l'`X-Request-ID` reçu par la passerelle et écrit dans son journal d'audit. Une ligne relie donc la requête de l'utilisateur à la demande côté passerelle, sans rien de la société.
- **Événements** `breaker_open` (WARNING), `breaker_closed` (INFO), `pause` (WARNING, raison et durée).
- **Texte écarté** (`UNFAITHFUL`) : WARNING `ai_event=rejected` avec `gateway_request_id`, sans le texte.
- Jamais journalisés : demande, réponse, clé.

Mesures tirées du journal pendant la qualification (exemple, sur la sortie JSON de l'API) :

```bash
docker logs minefleet-api-1 --since 1h 2>&1 | grep '"logger": "app.ai_gateway"' \
  | python3 -c 'import sys,json,collections
c=collections.Counter(); d=[]
for l in sys.stdin:
    r=json.loads(l)
    c[(r.get("ai_event"),r.get("ai_outcome"),r.get("ai_short_circuit"))]+=1
    if r.get("ai_outcome")=="OK": d.append(r["ai_duration_ms"])
d.sort(); print(dict(c)); print("p50", d[len(d)//2] if d else None, "max", d[-1] if d else None)'
```

**Réglages manquants (non ajoutés : `config.py` est réservé)** : aucun n'est bloquant. Seraient utiles plus tard : `MF_AI_GATEWAY_MAX_TOKENS` (aujourd'hui constante 256) et des seuils de coupe-circuit réglables (aujourd'hui 3 échecs / 60 s en constantes). Une route de métriques exigerait `main.py` et `authz_matrix.yaml`.

### 6. Plan d'activation pas à pas (pour le propriétaire)

Chaque étape exige l'accord écrit du propriétaire. Aucun secret n'est affiché ni écrit dans le dépôt. Un opérateur seul, aucune autre intervention sur le VPS pendant l'opération.

**Prérequis (tous obligatoires)**
1. Date postérieure au 26-12 et démo GSP terminée, **ou** accord explicite des propriétaires de GSP ; jamais avant ni pendant la présentation MineFleet du 22-12.
2. `grep MemAvailable /proc/meminfo` ≥ 4 872 Mio + 384 Mio (passerelle) avec la passerelle de `main` ; sinon ne pas aller plus loin (ou décision DSIG écrite sur une image à réserve abaissée, cf. décisions).
3. `df -h /` : au moins 5 Go libres (modèle ≈ 1,4 Go, images, journaux).
4. Révision de passerelle désignée (proposition : `79c05ff`) et image construite depuis cette révision par DSIG, condensat consigné.
5. Sauvegarde MineFleet du jour vérifiée (procédure habituelle) ; rien dans ce plan ne touche la base, mais l'API sera recréée.

**Étapes**
1. *Fichier de clés* (DSIG, depuis une copie de la révision retenue, stdlib seule) : `DSIG_KEYS_FILE=/opt/minefleet-ai/secrets/keys.json python3 scripts/keys.py init`, puis `... add minefleet minefleet-api chat`. La clé s'affiche une seule fois : la transmettre par le canal de secrets habituel, jamais par la PR, le ticket ou le journal. Vérifier `keys.py list` (identifiants seulement) et le mode 0600.
2. *Environnement* : `cd infra/ai-gateway && cp .env.example .env`, compléter images, `MF_AI_KEYS_FILE`, `MF_AI_UID`/`MF_AI_GID` (propriétaire du fichier de clés). `docker compose --env-file .env config --quiet` doit réussir.
3. *Modèle de base* dans le volume `minefleet-ai_models`, au choix du propriétaire : (a) téléchargement `qwen3:1.7b` (≈ 1,4 Go) avec une sortie Internet temporaire, à refermer ; ou (b) copie depuis le volume `gsp-demo_ia_models` monté **en lecture seule** dans un conteneur jetable (ne touche pas au conteneur GSP, mais lit un volume d'un autre projet : accord GSP requis).
4. *Démarrage du moteur seul* : `docker compose --env-file .env up -d ollama`, puis `docker compose exec ollama ollama create mf-qwen3:1.7b -f /minefleet/Modelfile` et `docker compose exec ollama ollama list`.
5. *Démarrage de la passerelle* : `docker compose --env-file .env up -d gateway`. Contrôles : état Docker `healthy` ; depuis le conteneur, `/healthz` = 200 et `/readyz` = 200 avec `ollama`, `model`, `keys` à `ok` (`docker compose exec gateway python -c "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:8000/readyz').read())"`). `docker port minefleet-ai-gateway-1` ne doit rien afficher.
6. *Raccordement de l'API (encore coupée)* : dans `infra/deploy/.env.prod`, `MF_AI_GATEWAY_URL=http://minefleet-ai-gateway:8000`, `MF_AI_GATEWAY_API_KEY=<clé>`, `MF_AI_GATEWAY_TIMEOUT_SECONDS=60`, **`MF_AI_GATEWAY_ENABLED=false`** ; relancer l'API avec la surcharge (`... -f docker-compose.ai-gateway.yml ... up -d --no-deps api`). Contrôles : santé de l'API, écran Qualité des données affiche « Texte calculé par l'application, sans intelligence artificielle ».
7. *Activation en recette* (`minefleet`, jamais `minefleet-demo`) : `MF_AI_GATEWAY_ENABLED=true`, relance de l'API, puis les appels de qualification ci-dessous.
8. *Consignation* : révision, condensats, mesures, décision GO/NO-GO, dans le registre du programme.

**Appels réels de qualification à mesurer** (par l'écran ou `GET /api/v1/data-quality/summary` avec un compte de recette fictif)

| Mesure | Comment | Seuil d'arrêt (valeur de travail) |
|---|---|---|
| Latence à froid | 1er appel après chargement (modèle absent de la mémoire) | > 55 s ou `UNAVAILABLE` |
| Latence à chaud | 10 appels espacés de 6 s ; p50 et max d'`ai_duration_ms` | max > 55 s |
| Qualité | 10 synthèses relues : nombres exacts, pas d'ajout, français ; taux d'`UNFAITHFUL` | > 2 textes écartés sur 10, ou un texte faux non détecté |
| Ressources | `docker stats --no-stream minefleet-ai-ollama-1 minefleet-ai-gateway-1` pendant l'appel ; `MemAvailable` avant/pendant/après | `MemAvailable` < 1 024 Mio, ou un OOM (`dmesg`), ou moteur > 2 560 Mio |
| Erreurs | comptage des `ai_outcome` dans le journal (commande ci-dessus) ; journal d'audit de la passerelle par `gateway_request_id` | toute `REFUSED` (clé, portée) |
| Saturation | 3 clics « Refaire la synthèse » en moins de 5 s | attendu : `BUSY` puis texte calculé, aucune erreur 5xx de l'API |
| Retour au mode sans IA | `docker compose stop gateway` pendant l'essai | attendu : `UNAVAILABLE`, puis `breaker_open` au 3e échec, texte calculé, API saine ; au redémarrage, `breaker_closed` |
| Autres applications | santé de GSP, Kora, MineFleet démo pendant et après | toute dégradation |

**Critères d'arrêt immédiat** : un seuil ci-dessus franchi, une alerte d'une autre application, `MemAvailable` sous 1 024 Mio, un échange de clé hors du canal prévu, ou toute demande du propriétaire.

**Retour arrière** (≈ 2 min, sans perte de données) :
1. `MF_AI_GATEWAY_ENABLED=false` dans `.env.prod`, relance de l'API (l'écran revient au texte calculé) ;
2. relance de l'API sans `docker-compose.ai-gateway.yml` (lien réseau retiré) ;
3. `cd infra/ai-gateway && docker compose stop` (moteur et passerelle arrêtés, mémoire rendue) ;
4. si l'abandon est définitif et sur accord : `docker compose down` (le volume `minefleet-ai_models` est conservé ; sa suppression est une décision à part), désactivation de la clé par DSIG (`keys.py disable <identifiant>`).

**Décisions et autorisations nécessaires (liste exacte)**
1. Accord du propriétaire pour activer l'IA dans MineFleet, et sur quelle instance (recette `minefleet` seulement dans un premier temps).
2. Date de la fenêtre (proposée : après le 26-12) et accord des propriétaires de la démo GSP si elle est antérieure.
3. DSIG : révision de passerelle retenue (proposée `79c05ff`) et construction de son image ; ou, à défaut de mémoire, décision écrite sur une image à réserve abaissée sous 3 072 Mio (risque OOM assumé).
4. Image Ollama retenue (réutiliser `ollama-cpu:0.40.22` déjà présente, ou autre), par condensat.
5. Source du modèle `qwen3:1.7b` : téléchargement (sortie Internet temporaire) ou copie en lecture seule depuis le volume GSP.
6. Création de la clé (tenant `minefleet`, application `minefleet-api`, portée `chat`), son expiration et le canal de remise.
7. Quotas : coupés (proposé) ou activés avec Valkey et un plan.
8. Valeurs de travail à valider après mesure : délais, `max_tokens`, maintien en mémoire, intervalle par clé.
9. Sonde d'observabilité : coupée (proposé) ou adresse privée à vérifier.
10. Passage éventuel à `restart: unless-stopped`, puis à une passerelle DSIG mutualisée après le 26-12.

## P12-08 — Centre de pilotage IA (lecture seule, 19 décembre 2026)

**Rien n'est activé, ni réglable, depuis cet écran.** Route `GET /api/v1/ai/status` (`backend/app/copilot/router.py`,
service `backend/app/copilot/ai_status.py`), écran `/pilotage-ia` (`frontend/src/pages/AiCenterPage.tsx`), tests
`backend/tests/test_ai_status.py`, `AiCenterPage.test.tsx`, `e2e-demo/copilote.spec.ts`.

### Droits

Permission **`supervision.ai.read`** (lecture, non liée à un site) : **DIRECTION** et **TENANT_ADMIN** (portée
société) seulement. Tous les autres rôles, le compte plateforme et un appel anonyme sont refusés (403 / 401, tests
dédiés et tests générés de la matrice). **À valider par le propriétaire.**

### Source de l'état

`app.core.ai_gateway.state(settings)` lit, sans appel réseau ni secret :

| Champ | Origine réelle |
|---|---|
| `enabled` | `MF_AI_GATEWAY_ENABLED` |
| `configured` | adresse et clé renseignées (jamais renvoyées) |
| `breaker_open`, `breaker_open_remaining_s` | coupe-circuit du connecteur (3 échecs, 60 s) |
| `paused_reason`, `paused_remaining_s` | pause `Retry-After` en cours |
| `call_in_progress` | appel en cours dans ce processus (un seul à la fois) |
| `last_outcome` | issue du dernier appel réellement parti de ce processus (ajout P12-08 : `Breaker.record`) |
| `qualified` | toujours `false` : aucune qualification n'est consignée (P11-04) |

### Statuts (dans cet ordre)

1. passerelle coupée → **DISABLED** ;
2. coupe-circuit ouvert → **UNAVAILABLE** ; pause `Retry-After` → **BUSY** (429) ou **UNAVAILABLE** (503) ;
   appel en cours → **BUSY** ;
3. activée sans aucun échange constaté par ce processus → **NOT_QUALIFIED** (jamais ACTIVE sans preuve) ;
4. dernier échange : `OK` → **ACTIVE**, `REFUSED` → **BLOCKED** (clé, portée), `BUSY` → **BUSY**, autre →
   **UNAVAILABLE**.

Fonctionnalités : synthèse de la qualité des données et reformulation du copilote suivent ce statut ; la **question
en texte libre** est toujours **NOT_QUALIFIED** (non développée, docs/AI_COPILOT.md §6). **Aujourd'hui (passerelle
coupée) : DISABLED, DISABLED, NOT_QUALIFIED** (test).

### Compteurs

Seul compteur existant dans l'application : **échecs consécutifs du coupe-circuit** (par processus). Nombre d'appels,
durées, textes écartés, jetons : **« non mesuré »** (valeur `null`, jamais zéro) ; ils ne vivent que dans le journal
structuré `app.ai_gateway` (P11-04) et le `/metrics` de la passerelle, non raccordés.

### Limites

- État **par processus** de l'API (`MF_API_WORKERS`, 2 par défaut) : deux lectures successives peuvent venir de deux
  processus différents et différer.
- État **commun à toutes les sociétés** (passerelle partagée) : la réponse ne contient aucune donnée de société
  (test : réponse identique pour deux sociétés, aucun identifiant). Elle révèle seulement, à la direction d'une
  société, l'état du connecteur, qui peut résulter d'appels d'une autre société (ex. coupe-circuit ouvert) ; aucune
  date d'appel n'est renvoyée. **À valider par le propriétaire.**
- Un statut ACTIVE ne vaut pas qualification : il dit seulement que le dernier échange de ce processus a abouti.
