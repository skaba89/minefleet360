# Charge HTTP mesurée en local — 15 décembre 2026 (lot 19, FINAL99 phase 7)

**Ces chiffres ont été mesurés sur une machine de développement. Ce n'est pas une capacité de production.** Ils
ne valent pas pour la recette OVH : pas de latence réseau réelle, pas de proxy Caddy, pas de TLS, et le client
de charge tourne sur la même machine que l'API et PostgreSQL. Ils servent à comparer des versions entre elles,
à repérer des défauts sous concurrence et à préparer la mesure sur recette. Les seuils du §8 sont des
**propositions à valider** par le propriétaire, après une mesure sur recette à jour (décision n° 9 de
`docs/audit/TRANSMISSION_CLAUDE_2026-12-14.md`).

Les mesures précédentes (novembre, jeux `qa`, `standard` et `large`, 6 vCPU) se trouvent dans
[`PERFORMANCE_DEMO.md`](PERFORMANCE_DEMO.md). Pour l'ingestion GPS et le flux SSE en recette, voir
[`GPS_INGEST_LOAD_TEST.md`](GPS_INGEST_LOAD_TEST.md) et [`GPS_SSE_LOAD_TEST.md`](GPS_SSE_LOAD_TEST.md).

## 1. Machine, versions, configuration

| Élément | Valeur |
|---|---|
| Processeur | 4 vCPU Intel Xeon @ 2,10 GHz (machine virtuelle partagée), 15 Gio de RAM, pas de swap |
| Système | Linux 6.18 |
| PostgreSQL | 16.16 (Ubuntu), même machine ; `max_connections` = 300, `shared_buffers` = 128 Mo ; JIT coupé et `plan_cache_mode=force_custom_plan` par l'API |
| Python et bibliothèques | Python 3.12.3, uvicorn 0.56.0 (`[standard]` : uvloop, httptools), FastAPI 0.167.0, Starlette 1.10.0, SQLAlchemy 2.1.10, psycopg 3.3.10, argon2-cffi 25.1.0 : les versions de `backend/pyproject.toml`, comme l'image |
| Lancement de l'API | comme `infra/deploy/docker-compose.prod.yml` : `uvicorn app.main:app --workers 2 --proxy-headers --forwarded-allow-ips 127.0.0.1`, journal d'accès actif, `MF_ENV=staging`, `MF_MFA_ENFORCEMENT=enroll` (défaut), clés MFA et de limitation éphémères. 4 processus pour la comparaison du §3.2 |
| Pool SQLAlchemy | défaut : 5 + 10 connexions par processus, 30 s d'attente au plus ; pool des limiteurs : 2 + 5 |
| Code mesuré | `main` = `cedd11c` (référence) ; puis la branche `feature/final99-p7-http-load` (corrections, §6) |

Le client de charge partage les 4 vCPU de la machine : les débits sont donc pessimistes. La machine virtuelle
partagée varie d'une série à l'autre (jusqu'à environ 15 %, §3.3). Aucun autre agent ne faisait de mesure
pendant la phase de mesure.

## 2. Jeu de données (fictif, reproductible)

```bash
# base dédiée minefleet_p7load_test, migrations 0110, compte PLATFORM_ADMIN fictif
minefleet demo seed --profile standard --seed 42 --anchor 2026-12-14 --parallel --credentials-out <fichier>
```

Génération en 26 min 45 s. Trois sociétés DEMO : 84 engins (dont 45 de transport, avec traceur), 96 conducteurs,
4 044 missions, 15 993 rotations, 15 990 pesées, 65 900 positions GPS (14 derniers jours), 2 002 distributions
de carburant, 8 100 relevés de compteurs, 445 inspections HSE, 275 pneus, 47 comptes. Base : 207 Mo.
Toutes ces données sont fictives : graine fixée, ancrage au 14 décembre 2026.

Les données varient pendant la campagne de mesure : les écritures (§4) ajoutent des événements de mission et
des entrées d'audit, et la sonde d'ingestion (§5) ajoute 2 240 positions sur 16 engins.

## 3. Lecture : parcours d'un exploitant

Outil : `scripts/perf_load.py` (étendu par ce lot). Mélange `exploitation` : chaque écran enchaîne les appels
que fait l'interface, et le temps d'un écran est la **somme** de ces appels. C'est pessimiste pour le tableau
de bord, que le navigateur charge en parallèle. Le tableau de bord d'exploitation fait 10 appels : 4 compteurs
d'état du parc, 5 engins, dernières positions GPS, ordres de travail ouverts, anomalies de carburant, incidents
HSE ouverts et missions ouvertes. Viennent ensuite la tour de contrôle (25 signaux), la flotte en direct
(dernières positions), le parc (≤ 200), les missions (50), le carburant sur 30 j, la qualité des données sur
30 j et les indicateurs sur 7 j. Sessions AUDITOR (lecture seule, portée société), une par société.
Utilisateurs **sans pause** : 1 utilisateur simulé représente plusieurs utilisateurs réels, qui ouvrent un
écran toutes les 10 à 30 s.

```bash
python scripts/perf_load.py --accounts <fichier> --api http://127.0.0.1:8107 --mix exploitation \
  --levels 1,5,10,20,40 --duration 30 --pg-sample --login-levels 1,5,10,20 --write-levels 1,5,10,20 --exports
```

La colonne « PG » est le relevé de `pg_stat_activity` toutes les 100 ms avec le rôle applicatif. Elle compte
toutes les connexions de l'API : pool principal, pool des limiteurs et, après correction, pool des écritures
détachées.

### 3.1 Référence `cedd11c`, 2 processus

| Utilisateurs sans pause | Écrans | Écrans/s | p50 (ms) | p95 (ms) | p99 (ms) | max (ms) | Erreurs | Connexions PG max | dont en transaction inactive |
|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|
| 1 | 534 | 17,8 | 32 | 175 | 209 | 351 | aucune | 11 | 1 |
| ↳ appels HTTP | 1 389 | 46,2 | 17 | 44 | 67 | 240 | aucune | | |
| 5 | 1 386 | 45,9 | 54 | 393 | 490 | 649 | aucune | 12 | 5 |
| ↳ appels HTTP | 3 555 | 117,6 | 36 | 86 | 136 | 311 | aucune | | |
| 10 | 1 379 | 45,5 | 98 | 812 | 986 | 1 174 | aucune | 17 | 10 |
| ↳ appels HTTP | 3 701 | 122,1 | 70 | 160 | 325 | 409 | aucune | | |
| 20 | 1 319 | 43,2 | 206 | 1 839 | 2 064 | 2 313 | aucune | 26 | 19 |
| ↳ appels HTTP | 3 371 | 110,5 | 159 | 383 | 498 | 608 | aucune | | |
| 40 | 1 198 | 38,7 | 454 | 4 166 | 4 681 | 5 241 | aucune | 32 | 30 |
| ↳ appels HTTP | 3 043 | 98,3 | 368 | 698 | 903 | 1 173 | aucune | | |

Par écran, à 40 utilisateurs sans pause (p50 / p95 / p99, en ms) :

| Écran | p50 | p95 | p99 |
|---|---:|---:|---:|
| Tableau de bord d'exploitation (10 appels en série) | 3 869 | 4 702 | 4 908 |
| Tour de contrôle (25 signaux) | 449 | 762 | 858 |
| Flotte en direct | 313 | 654 | 738 |
| Parc (≤ 200) | 336 | 590 | 652 |
| Missions (50) | 523 | 870 | 1 050 |
| Carburant 30 j | 385 | 682 | 985 |
| Qualité des données 30 j | 396 | 621 | 643 |
| Indicateurs 7 j | 412 | 693 | 750 |

Aucune erreur 5xx. Pendant toute la série, aucune attente de verrou et aucune requête SQL vue en cours
depuis plus de 200 ms. Le débit plafonne dès 5 utilisateurs, à environ 120 appels HTTP par seconde. Au-delà,
les requêtes attendent leur tour. La limite vient du calcul Python : les deux processus sont à 100 % d'un cœur,
et la colonne « en transaction inactive » le montre aussi (§7.2).

### 3.2 Même code, 4 processus

| Utilisateurs | Écrans/s | p50 (ms) | p95 (ms) | p99 (ms) | Appels HTTP/s | Erreurs | Connexions PG max |
|---:|---:|---:|---:|---:|---:|---|---:|
| 1 | 16,5 | 32 | 179 | 274 | 41,4 | aucune | 7 |
| 10 | 63,2 | 77 | 528 | 786 | 169,9 | aucune | 25 |
| 20 | 59,4 | 159 | 1 249 | 1 547 | 157,3 | aucune | 31 |
| 40 | 54,2 | 328 | 2 900 | 3 374 | 142,4 | aucune | 46 |

Avec 4 processus, le débit gagne environ 40 % à 10 utilisateurs (sur 4 vCPU partagés avec le client).
Chaque processus occupe environ 175 Mio après la charge.

### 3.3 Variation de la machine

Rejouée plus tard sur la base enrichie par les §4 et §5, la référence `cedd11c` donne 37,7 écrans/s à
10 utilisateurs et 34,9 à 40. La branche corrigée, mesurée juste avant dans les mêmes conditions, donne 39,1
et 32,8. L'écart entre les deux reste dans la variation de la machine, et les corrections ne touchent pas le
chemin de lecture. Une comparaison n'a de sens que si les deux séries sont jouées dans les mêmes conditions.

### 3.4 Exports (pages de 200, première société)

| Export | Lignes | Pages | Durée totale | Page la plus lente |
|---|---:|---:|---:|---:|
| Pneus | 110 | 1 | 49 ms | 48 ms |
| Inspections HSE | 178 | 1 | 39 ms | 38 ms |
| Incidents HSE | 2 | 1 | 23 ms | 23 ms |
| Missions (référence) | 1 618 | 9 | 405 ms | 50 ms |

## 4. Connexion et écriture représentative

**Connexion** : `POST /auth/login` (argon2id, ouverture de session en base), comptes AUDITOR, sans pause.

| Simultanées | `cedd11c` : connexions/s | p50 / p95 / p99 (ms) | Branche : connexions/s | p50 / p95 / p99 (ms) |
|---:|---:|---:|---:|---:|
| 1 | 12,4 | 79 / 94 / 103 | — | — |
| 5 | 18,6 | 269 / 315 / 332 | 17,3 | 273 / 407 / 458 |
| 10 | 18,2 | 549 / 676 / 720 | 16,6 | 611 / 958 / 1 058 |
| 20 | 17,8 | 1 127 / 1 467 / 1 624 | 16,8 | 1 158 / 1 981 / 2 123 |
| 40 | 17,1 (série de 20 s) | 2 243 / 3 144 / 3 873 | 16,3 | 2 317 / 3 509 / 3 725 |

Les mesures de la branche sont prises sous une limite mémoire de 768 Mio (§6.2), sans aucune erreur. La
connexion est limitée par le processeur, à environ 17 par seconde pour 2 processus. Le §6.2 traite la mémoire.
Sur `cedd11c`, le relevé PostgreSQL voit quelques attentes de verrou brèves pendant les connexions : 1, 1
et 6 échantillons à 5, 10 et 20 connexions. Aucune ne dure plus de 200 ms.

**Écriture** : un DISPATCHER suspend une mission (motif codé) puis la reprend, avec `If-Match`. C'est le
service réel, avec verrou de la mission, contrôle de version, événement et audit. Chaque utilisateur
travaille sur sa propre mission, prise parmi les 5 comptes DISPATCHER.

| Simultanés | Écritures/s | p50 (ms) | p95 (ms) | p99 (ms) | Erreurs | Connexions PG max | Attentes de verrou |
|---:|---:|---:|---:|---:|---|---:|---:|
| 1 | 19,5 | 44 | 60 | 225 | aucune | 14 | 0 |
| 5 | 46,3 | 94 | 265 | 334 | aucune | 14 | 0 |
| 10 | 45,2 | 205 | 424 | 512 | aucune | 19 | 0 |
| 20 | 44,6 | 422 | 753 | 878 | aucune | 27 | 0 |

Concurrence sur la même ressource (`--write-levels 5 --write-shared 2`, 5 utilisateurs sur 2 missions,
5 s) : 284 écritures, dont 145 refusées en `409 VERSION_CONFLICT`. C'est la réponse attendue. Il n'y a eu
**aucune erreur 5xx et aucun état incohérent** : chaque client relit la mission puis reprend.

## 5. Ingestion GPS

Outil : `scripts/gps/benchmark_ingest.py --provision` sur l'API locale. Il prend 8 traceurs fictifs sur des
engins sans traceur, fait une rafale de 20 points par traceur, puis une phase soutenue. Pour le provisionnement
seulement (compte TENANT_ADMIN sans second facteur), cette série tourne avec `MF_MFA_ENFORCEMENT=off`. Les
traceurs ne dépendent pas de ce réglage.

| Série | Points envoyés | Acceptés (204) | 429 | Autres | Acceptés/s | Client p50 / p95 / p99 (ms) |
|---|---:|---:|---:|---|---:|---|
| Rafale, 8 × 2 points/s, **avec 10 lecteurs sans pause en même temps** | 160 | 160 | 0 | aucune | 9,3 | 313 / 531 / 831 |
| Soutenu 120 s, 8 × 1 point/s, avec 10 lecteurs | 960 | 960 | 0 | aucune | 6,4 | 248 / 484 / 683 |
| Rafale seule, 8 × 2 points/s | 160 | 160 | 0 | aucune | 14,0 | 52 / 132 / 160 |
| Soutenu seul 60 s, 8 × 2 points/s | 960 | 556 | **404** | aucune | 8,4 | 47 / 84 / 143 |

- Mesurée par `GET /gps/metrics`, la latence d'ingestion (`received_at − recorded_at`, émetteur décalé de 1 s)
  reste à p50 = p95 = 1,0 s, p99 = 1,1 s, sous charge de lecture comme sans.
- Pendant la lecture concurrente (10 lecteurs, 140 s), les lecteurs n'ont eu aucune erreur, à 33,4 écrans/s.
  Le relevé PostgreSQL compte 17 attentes de verrou, toutes sur le compteur de limitation par adresse
  (`SELECT app.auth_limit(...)`, jusqu'à 227 ms). Tous les points viennent de 127.0.0.1 : ils partagent donc
  une seule ligne de compteur.
- Les **429** de la dernière série viennent de la limite par adresse source : 1 000 points par minute et par
  IP, soit environ 16,7 points/s (`app/fleet/gps_tracker_ingest.py`). Le comportement est voulu, et le
  limiteur fonctionne. En production, c'est un plafond dès que des traceurs partagent une adresse (NAT
  d'opérateur mobile). Par exemple, 1 000 engins qui émettent toutes les 30 s font 33 points/s. Voir §8.

## 6. Défauts trouvés et corrigés

Chaque défaut a un test qui échoue sur `cedd11c` puis passe sur la branche.

### 6.1 Un refus 403 prenait une seconde connexion du pool principal

**Constat.** Un refus d'autorisation est audité dans sa propre transaction (`record_detached`), alors que la
requête détient déjà une connexion du pool principal (authentification, droits). Quand autant de refus
simultanés qu'il y a de connexions dans le pool (15 par processus) attendent tous une seconde connexion,
plus aucun ne peut avancer avant le délai du pool (30 s). Ils échouent alors en 500, et toutes les autres
requêtes du processus attendent aussi. La quarantaine d'un point GPS futur (`gps_atomic_ingestion`) suit le
même schéma. Le pool des limiteurs avait déjà été séparé pour cette raison (`app/core/ratelimit.py`).

**Mesure** (`--denied-levels`, compte MECHANIC sur le journal d'audit ; en parallèle, 2 lecteurs légitimes) :

| Refus simultanés | `cedd11c` | Branche |
|---:|---|---|
| 5 | 164,6 refus/s, p99 68 ms, aucune erreur | 112,9/s, p99 111 ms, aucune erreur (lecteurs en parallèle) |
| 10 | 172,6/s, p99 136 ms, aucune erreur | 130,9/s, p99 160 ms, aucune erreur |
| **40** | **2,9/s, p95 59,9 s, 500 × 32** ; les lecteurs légitimes reçoivent aussi des **500** (`/vehicles`, `/hse/incidents`) et attendent jusqu'à 90 s | **132,8/s, p99 681 ms, max 795 ms, aucune erreur** ; aucune erreur pour les lecteurs |

Dans le journal de l'API de référence : `audit_detached_failed … TimeoutError: QueuePool limit … timed out`.
N'importe quel compte authentifié pouvait ainsi bloquer un processus en enchaînant des requêtes interdites.

**Correction.** `app/core/db.py` reçoit un bloc séparé, `new_detached_session()` : un pool distinct et borné
(2 + 3 connexions par processus, mêmes options de session), utilisé par `record_detached` et par la
quarantaine GPS. **Test** : `backend/tests/test_pool_detached_writes.py` réduit le pool principal à une
connexion. Sur `cedd11c`, il obtient `TimeoutError` puis 500, et aucune trace de quarantaine. Sur la branche,
le refus reste un 403 audité et la trace est écrite.

### 6.2 Argon2id sans borne de concurrence : processus tués sous la limite mémoire de production

**Constat.** Chaque calcul argon2id (paramètres par défaut d'argon2-cffi) réserve 64 Mio. Jusqu'ici, rien ne
limitait le nombre de calculs simultanés par processus, sinon les 40 fils du serveur. Pendant des connexions
simultanées, la mémoire résidente de chaque processus montait à environ 445 Mio avec 5 connexions, environ
610 Mio avec 10 et environ 1,1 Gio avec 40. Au repos, elle est d'environ 190 Mio.

**Preuve sous la limite de production.** `docker-compose.prod.yml` limite le service API à 768 Mio
(`mem_limit: 768m`, pour les 2 processus). La même limite est reproduite par un cgroup mémoire local, sans
swap :

| Connexions simultanées (20 s) | `cedd11c` | Branche |
|---:|---|---|
| 3 | 16,4/s, aucune erreur, pic 492 Mio | 16,2/s, aucune erreur, pic 429 Mio |
| 5 | 17,3/s, aucune erreur, pic 620 Mio | 17,3/s, aucune erreur, pic 495 Mio |
| **10** | **2,5/s, 60 connexions coupées sur 60 ; 8 processus tués par le noyau (OOM), 7 « Child process died »** | **16,6/s, aucune erreur, pic 497 Mio** |
| 20 | — | 16,8/s, aucune erreur, pic 501 Mio |
| 40 | — | 16,3/s, aucune erreur, pic 506 Mio |

Une prise de poste où une dizaine de personnes se connectent en même temps suffisait donc à faire tuer les
processus de l'API, et toutes les requêtes en cours sur ces processus étaient perdues.

**Correction.** `app/core/security.py` borne les calculs argon2 à 2 simultanés par processus
(`MAX_CONCURRENT_PASSWORD_HASHES`, sémaphore autour de `hash_password` et `verify_password`). Les paramètres
argon2, l'empreinte factice et le temps constant ne changent pas. Le débit de connexion reste le même, car le
calcul est limité par le processeur. **Test** : `backend/tests_unit/test_password_hash_concurrency.py`.
Sur `cedd11c`, 12 calculs tournent en même temps ; sur la branche, 2 au plus.

### 6.3 Requête N+1 sur le fuseau des sites (conducteurs, échéances)

**Constat.** `zones.setdefault(site, site_timezone(db, site))` exécutait la requête de fuseau à chaque
habilitation ou permis, parce que `setdefault` évalue son argument dans tous les cas. Pour `GET /drivers`
(page de 200) dans la société DEMO, il y avait 44 requêtes SQL, dont 38 identiques, contre 11 pour une page
de 5. `GET /workforce/expirations` avait le même défaut. **Correction** : une lecture par site
(`app/workforce/service.py`). **Test** : `backend/tests/test_workforce_timezone_queries.py`. Avec 6 conducteurs,
il y a 6 lectures sur `cedd11c` et 1 sur la branche. L'effet sur le temps de réponse est faible (environ 0,5 ms
par requête évitée). C'est un défaut de forme N+1, sans incidence sur l'exactitude des réponses.

### 6.4 Pas de N+1 sur les parcours mesurés

Nombre de requêtes SQL par appel, compté par écouteur SQLAlchemy sur la base chargée (compte AUDITOR,
authentification et droits compris) : il ne dépend pas de la taille de page pour `/vehicles` (5),
`/missions` (16 à 5 comme à 200 lignes), `/weighing-tickets` (14), `/work-orders` (11), `/fuel/issues` (5)
et `/control-tower/signals` (6). Requêtes par écran : 5 à 16. Temps SQL : 4 à 35 ms (35 ms pour la qualité
des données sur 30 j, 29 ms pour la tour de contrôle).

## 7. Constats sans défaut, avec piste

### 7.1 Requêtes lentes

`pg_stat_statements` est disponible sur le serveur, mais il n'est pas chargé, et aucun rôle n'a le droit de
l'activer ni de régler `log_min_duration_statement` sur cette base. Le relevé `pg_stat_activity` toutes les
100 ms ne voit **aucune requête applicative en cours depuis plus de 200 ms** pendant toutes les séries de
lecture et d'écriture. Il ne voit que le compteur de limitation GPS (§5). Le temps de réponse est surtout du
temps Python : ORM, validation, sérialisation, droits. Il faudra le mesurer sur recette avec
`pg_stat_statements` activé.

### 7.2 Connexions tenues pendant le calcul Python

À 40 utilisateurs, 30 connexions sont en transaction inactive : la requête garde sa connexion et sa transaction
pendant tout son traitement Python. Le pool principal (15 par processus) est alors pris en entier, sans
erreur, car les requêtes rendent leur connexion bien avant les 30 s. Il n'y a pas de fuite : le nombre redescend
à chaque palier. Piste, non appliquée : relâcher la connexion avant la sérialisation sur les listes longues.
Il faudra d'abord mesurer sur recette.

### 7.3 Tableau de bord d'exploitation

C'est l'écran le plus lourd : 10 appels, et 3,9 s en p50 à 40 utilisateurs sans pause, appels mis bout à bout. Piste : une route de synthèse des compteurs. Ce serait une nouvelle route, hors du
périmètre de ce lot.

### 7.4 Budget de connexions PostgreSQL

Après correction, chaque processus peut ouvrir au plus 15 connexions (pool principal), 7 (limiteurs) et
5 (écritures détachées), soit 27. Avec 2 processus, cela fait 54 au plus ; avec 4, 108. Le conteneur
PostgreSQL de production garde la valeur par défaut, `max_connections` = 100 : avec 4 processus, il faut donc
relever `max_connections` ou réduire les pools. Pic observé ici : 44 connexions (2 processus, 40 refus
simultanés), 46 (4 processus, 40 lecteurs).

## 8. Seuils proposés — **à valider** (aucun n'est approuvé)

| Indicateur | Proposition | Mesure locale (2 processus) |
|---|---|---|
| Erreurs 5xx sous charge nominale | 0 | 0 en lecture, connexion et écriture ; 0 en refus 403 après correction |
| Écran (tous écrans confondus), p95, charge nominale | ≤ 1 s | 0,81 s à 10 utilisateurs sans pause (tableau de bord compris) |
| Tableau de bord d'exploitation complet, p95 | ≤ 2 s | pas mesuré écran par écran à 10 utilisateurs ; 4,7 s à 40 utilisateurs sans pause (10 appels en série) |
| Connexion, p95, 10 simultanées | ≤ 1,5 s, sans erreur ni redémarrage de processus | 0,96 s après correction (perte des processus sur `cedd11c`) |
| Écriture de mission, p95 | ≤ 1 s | 0,42 s à 10 écritures simultanées |
| Ingestion GPS, latence p95 (`/gps/metrics`) | ≤ 5 s | 1,0 s (émetteur décalé de 1 s) |
| Mémoire de l'API en pointe de connexions | < 80 % de `mem_limit` | 506 Mio sur 768 Mio après correction |

Charge nominale à confirmer avec l'exploitant. Hypothèse de travail : 10 utilisateurs sans pause correspondent
à 100 à 300 utilisateurs réels, qui ouvrent un écran toutes les 10 à 30 s.

## 9. Ce qui reste à mesurer sur recette (accord requis)

- Tout ce document, sur la machine OVH et derrière Caddy, en TLS et avec un client distant, après la mise à
  jour de la recette sur `main` (G02).
- `pg_stat_statements` activé sur la recette, pour un classement réel des requêtes.
- Le plafond d'ingestion par adresse source (1 000 points/min) face au plan d'adressage des traceurs réels
  (NAT de l'opérateur) : décision à prendre avant un pilote à grande flotte.
- `MF_API_WORKERS` : 4 processus demandent de relever `mem_limit` et `max_connections` (§7.4).
- Le flux SSE sous charge combinée (`GPS_SSE_LOAD_TEST.md`) et un vrai réseau mobile pour l'application de
  terrain.

## 10. Reproduire

```bash
# API comme en production (2 processus), base dédiée
cd backend && MF_ENV=staging MF_DB_NAME=<base> MF_MFA_ENCRYPTION_KEY=<32 octets base64url> MF_RATE_LIMIT_KEY=<≥ 32 car.> \
  uvicorn app.main:app --host 127.0.0.1 --port 8107 --workers 2 --proxy-headers --forwarded-allow-ips 127.0.0.1

# Lecture, connexion, écriture, exports (§3, §4)
python scripts/perf_load.py --accounts <fichier> --api http://127.0.0.1:8107 --mix exploitation \
  --levels 1,5,10,20,40 --duration 30 --pg-sample --login-levels 1,5,10,20 --write-levels 1,5,10,20 --exports
# Concurrence sur la même mission (§4)
python scripts/perf_load.py --accounts <fichier> --api http://127.0.0.1:8107 --levels "" \
  --write-levels 5 --write-shared 2 --duration 5
# Refus 403 en rafale (§6.1), avec en parallèle un second client : --mix exploitation --levels 2 --duration 75
python scripts/perf_load.py --accounts <fichier> --api http://127.0.0.1:8107 --levels "" \
  --denied-levels 5,10,40 --duration 20 --pg-sample
# Ingestion GPS (§5), base DEMO locale seulement
MF_GPS_BENCH_URL=http://127.0.0.1:8107 MF_GPS_BENCH_TOKEN_ADMIN=<jeton TENANT_ADMIN> \
  python scripts/gps/benchmark_ingest.py --provision --devices 8 --burst-points 20 --burst-spacing 0.5 \
  --sustained-seconds 120 --sustained-spacing 1.0
```

Limite mémoire (§6.2) : l'API est lancée dans un cgroup mémoire v1 local
(`memory.limit_in_bytes` = 805306368), et l'on relève `memory.max_usage_in_bytes` et `memory.oom_control`.
Le relevé `--pg-sample` utilise `MF_DB_HOST`, `MF_DB_PORT`, `MF_DB_NAME` et `MF_APP_PASSWORD`, sans jamais
les afficher. La base de mesure était une base `*_test` dédiée : la suite pytest l'a ensuite réinitialisée.
