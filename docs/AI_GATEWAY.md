# Passerelle IA DSIG (P06-D, audit d'intégration P9-10)

**État : code prêt, coupé par défaut. Aucun échange réel avec la passerelle n'a été effectué**, ni en P06-D ni lors de l'audit P9-10 du 17 décembre 2026. Les tests utilisent un serveur HTTP local qui applique le contrat relu dans le code de la passerelle.

## Usage

Un seul : le bouton « Rédiger une synthèse » de l'écran Qualité des données (`GET /api/v1/data-quality/summary`, même permission que le rapport). Le texte est d'abord calculé par l'application ; la passerelle ne fait que le reformuler. Aucune décision n'en dépend.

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

Un appel n'est jamais rejoué. Trois échecs de suite suspendent les appels 60 secondes, par processus. Un appel à la fois par processus. Le délai `MF_AI_GATEWAY_TIMEOUT_SECONDS` (20 s par défaut, 60 au plus) borne la connexion et l'attente de la réponse, et une échéance globale borne la lecture du corps : un corps envoyé au compte-gouttes est abandonné à l'échéance. Ni proxy d'environnement, ni redirection suivie. La connexion PostgreSQL est rendue avant l'attente.

**Limite :** le contrôle porte sur les nombres, pas sur le sens. Un texte peut associer un bon nombre au mauvais constat ; l'écran demande donc de relire et les totaux restent affichés dessous.

## Risques

1. **Délai trop court sous charge.** La passerelle peut garder la demande jusqu'à 30 s en file avant l'inférence ; MineFleet abandonne à 20 s et compte un échec. La route ne vérifie pas la déconnexion de l'appelant (aucun `is_disconnected` dans `app/gateway`) : l'inférence abandonnée par MineFleet est probablement exécutée quand même, et consomme le quota si les quotas sont actifs. Le délai doit être fixé après mesure en recette.
2. **Clé partagée entre sociétés.** Une clé unique implique un quota, un intervalle de 5 s et une file communs à toutes les sociétés MineFleet : une société très active peut priver les autres de synthèse IA (le texte calculé reste servi). Aucune donnée d'une société ne part, donc pas de fuite entre sociétés.
3. **Réseau.** Le réseau `private` de la passerelle (`internal: true`) contient aussi Ollama, joignable sans authentification : MineFleet ne doit pas le rejoindre.
4. **Version non vérifiable des images en service** (aucune étiquette de révision).
5. **État par processus** du coupe-circuit et de la pause : avec plusieurs processus d'API, chacun peut faire un premier appel.

## Activation en recette : ce qu'il faut au propriétaire (accord requis)

Aucune de ces étapes n'a été faite. Aucun secret n'est demandé ici ni écrit dans le dépôt.

1. **Instance et révision** : désigner l'instance de passerelle de recette et sa révision (au moins `fe1ecf6`, contrat `0.5.0-dev`), et non la V0.1 de `~/dsig-ai-gateway`.
2. **Clé dédiée**, créée côté passerelle par DSIG avec `scripts/keys.py` au format v2 : un tenant propre (par exemple `minefleet`), une application (par exemple `minefleet-api`), **portée `chat` seule**, avec date d'expiration si la rotation est prévue. La clé est remise par le canal de secrets habituel et déposée dans `MF_AI_GATEWAY_API_KEY` (32 caractères au moins) par le propriétaire.
3. **Quota** : décider si les quotas sont activés sur cette instance (`QUOTAS_ENABLED`, Valkey) et quel plan affecter au tenant MineFleet (le plan `starter` proposé suffit à l'usage actuel) ; éventuellement une priorité via `INFERENCE_APP_PRIORITIES`.
4. **Réseau entre conteneurs** : un réseau Docker dédié, partagé par le service `gateway` et le service `api` de MineFleet seulement (ni Ollama, ni la base), par exemple via un fichier de surcharge compose propre à la recette. L'URL interne prend alors la forme `http://<alias-sans-point>:8000` (nom de conteneur sans point ou adresse privée ; sinon HTTPS), à renseigner dans `MF_AI_GATEWAY_URL`. Le port publié sur l'hôte (`127.0.0.1:${GATEWAY_PORT:-18080}`) n'est pas joignable depuis le conteneur de l'API.
5. **Délai** : mesurer la durée réelle d'une synthèse sur l'instance retenue, puis fixer `MF_AI_GATEWAY_TIMEOUT_SECONDS` (60 au plus).
6. **Activation** : `MF_AI_GATEWAY_ENABLED=true`, redémarrage de l'API, un échange réel en recette, lecture du journal `app.ai_gateway` (statut et code) et du journal d'audit de la passerelle par l'identifiant de corrélation.

Retour arrière : `MF_AI_GATEWAY_ENABLED=false` et redémarrage.

Le SDK `dsig_gateway` n'est pas utilisé : il n'est pas publié sur un registre de paquets, et un seul appel est nécessaire.
