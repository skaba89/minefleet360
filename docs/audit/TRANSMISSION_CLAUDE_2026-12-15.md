# Transmission FINAL99 phase 7 — 15 décembre 2026

Base : `main` = `cedd11c7` (#1002), tête Alembic 0110. Au démarrage, la CI de `main` était verte sur 9 contrôles (sauvegarde-restauration vérifiée en fin de passage). Aucune PR n'était ouverte.

**Fusions par le propriétaire le 15 décembre, de 12 h 21 à 12 h 24 UTC** : #1010, #1009, #1008, #1007, #1006, #1005, #1004 et #1003. `main` = `6a7969ed`, tête Alembic **0111**, CI de `main` verte sur 9 contrôles (vérifiée). Puis, de 15 h 46 à 15 h 49 UTC : #1014, #1011, #1012 et #1013 (`main` = `875c1288`). Rien n'est déployé : la recette tourne toujours sur `64222589`. Score officiel **86/100** et verdict **NO-GO commercial / GO conditionnel pilote fermé** : inchangés.

## PR de la phase

Pour chaque PR, les 9 contrôles CI ont été vérifiés par l'API GitHub sur le SHA de tête indiqué. Les chiffres de tests sont ceux relevés par l'agent de chaque lot ; ils n'ont pas été rejoués par le coordinateur.

| PR | Lots | SHA vérifié | État | Défauts prouvés sur `cedd11c` | Migration |
|---|---|---|---|---|---|
| #1003 | 11 marges des contrats | `3c4aa2b` | fusionnée, 9/9 | recette facturée deux fois ou nulle si le mode de tarification change en cours de mission | non |
| #1004 | 14 tablettes partagées hors ligne | `707cf64` | fusionnée, 9/9 | 4 : purge des saisies d'autres comptes, purge totale à la déconnexion, envoi avec le jeton d'un autre compte, rejeu au nom d'un autre compte après rafraîchissement dans un autre onglet | non (IndexedDB v2) |
| #1005 | 08 historique et 09 export de la qualité des données | `bc55e97` | fusionnée, 9/9 | aucun (fonction nouvelle) | **0111** |
| #1006 | 10 simulation de conservation, lecture seule | `fc173a8` | fusionnée, 9/9 | 2 prouvés par `xfail(strict=True)`, non corrigés : purge GPS de toutes les sociétés sans trace d'audit ; aucune purge de la quarantaine | non |
| #1007 | 01 et 03 démonstration du 22 décembre | `d90257d` | fusionnée, 9/9 | 4 : excès de vitesse fictif possible selon la graine, approbation simulée possible hors base DEMO et par son auteur, engins sans mission absents de la carte, trace Python sans droit | non |
| #1008 | 13 dispatching et rotations | `8a17f1d` | fusionnée, 9/9 | 2 : division par zéro (réponse 422 trompeuse) si `MF_ROTATION_MIN_CYCLE=0`, recommandations sans raison lisible | non |
| #1009 | 20 supervision et résilience | `c39212b` | fusionnée, 9/9 | 3 : `/ready` bloqué jusqu'à 130 s (défaut psycopg, lu dans son code) face à un PostgreSQL muet, même défaut sur le pool des compteurs d'authentification, aucun `statement_timeout` (règle ST-85) | non |
| #1011 | 12 coûts unitaires | `f544dda` (main intégré) | fusionnée, 9/9 | 3 : tonnage et coût par tonne visibles sans `dispatch.indicators.read` (chef d'atelier), rotation sans pesée valide exclue du dénominateur (coût par tonne surestimé), main-d'œuvre comptée dans deux périodes contiguës coupées en cours de journée | non |
| #1012 | 19 tests de charge HTTP (local) | `3dd4c4e` (main intégré) | fusionnée, 9/9 | 3 : audit des refus 403 et quarantaine GPS sur une seconde connexion du pool principal (40 refus simultanés : 32 réponses 500), Argon2 sans borne de concurrence (10 connexions sous 768 Mio : processus tués par manque de mémoire), N+1 sur le fuseau des sites (`/drivers`, `/workforce/expirations`) | non |
| #1013 | coordination après fusions | `91405ab` | fusionnée, 9/9 | — | non |
| #1014 | 15 synchronisation PWA | `6fb4814` | fusionnée, 9/9 | 4 : shell hors ligne figé sur la première version installée, fichiers importés jamais mis en cache, page d'erreur 502/503/504 masquant les saisies locales, file d'envoi bloquée si l'horloge de l'appareil recule | non |
| #1015 | démonstration UX (suite 03/14) | `0ca6e3f` (main `875c1288` intégré) | brouillon ouvert | 3 : message de déconnexion faux depuis #1004, limite DEMO non signalée comme fictive, marqueurs de `/flotte-gps` hors de leur position mesurée et superposés (classe MapLibre retirée) | non |
| #1016 | 17 objectifs par site | `b8fb6e6` (main `875c1288` intégré) | brouillon ouvert | aucun (fonction nouvelle) | **0112** |

Après les fusions, `main` a été intégré dans #1011 et #1012 (fusion, sans force-push). Dans #1012, le pool des écritures détachées reprend désormais les délais bornés de #1009 (`connect_timeout`, `statement_timeout`, `pool_timeout`) ; deux tests ajoutés échouent sans ce changement et passent avec. Vérifié localement : 21 tests de résilience, de pool et d'Argon2 (#1012), 252 tests de coûts et de finance (#1011), `ruff` et `mypy` sans erreur. La CI des deux nouveaux SHA est indiquée dans la PR de coordination.

**Ordre de fusion restant** : #1015 avant de figer le candidat de démonstration (19 décembre), puis #1016 (seule migration, 0112) et cette PR de coordination. Les deux branches ont reçu `main` `875c1288` par fusion, sans conflit ; sur #1016, fichiers générés (permissions, matrice rôle-route, `schema.d.ts`), `ruff` et `mypy` revérifiés. Avant ces fusions, la combinaison des six branches #1011 à #1016 sur `6a7969ed` avait passé `tsc`, Vitest (681/681), `tests_migrations` (0111 → 0112) et 7 963 tests backend ciblés.

## Lot 05 — protections GitHub (lecture seule, 15 décembre)

Aucun réglage modifié. Par rapport au 14 décembre :

| Réglage | Constat |
|---|---|
| Visibilité | public |
| Fusion automatique | autorisée |
| Suppression de la branche après fusion | non |
| Rulesets | aucun |
| Protection de `main`, alertes de vulnérabilité | illisibles avec le jeton de cette session (403) ; dernier état lisible : tableau du 14 décembre |
| Actions tierces non figées par empreinte | `docker/build-push-action@v7`, `docker/login-action@v4`, `docker/metadata-action@v6`, `docker/setup-buildx-action@v4`, `gitleaks/gitleaks-action@v3`, `sigstore/cosign-installer@v3` |

Figer ces actions demande de lire leurs dépôts d'origine : hors du périmètre autorisé de cette session, recommandation seulement.

## Mesures de charge locales (#1012)

4 vCPU, PostgreSQL 16.16, uvicorn 2 processus, jeu de démonstration `standard` graine 42, client et base sur le même hôte, sans Caddy ni TLS : **ce ne sont pas des capacités de production**. Lecture : environ 120 appels HTTP/s au plafond, 0 erreur jusqu'à 40 utilisateurs (p95 de 175 ms à 4,2 s). Connexion : environ 17/s. Écriture concurrente sur une mission : conflits 409 attendus, aucune 5xx. Détail : `docs/PERFORMANCE_HTTP_LOCAL_2026-12.md` (#1012).

## Lots bloqués

| Lot | Blocage |
|---|---|
| 02 recette OVH | aucun accès ni accord pour l'hôte ; recette toujours sur `64222589` |
| 06 passerelle IA | aucun appel réel sans accord d'activation ni clé dédiée ; dépôt de la passerelle non modifié |
| 18 restauration externe | aucun coffre ni second serveur fournis |

## Réévaluation de maturité (Lot 04)

Seul le code fusionné compte. Les fusions de #1003 à #1009 renforcent la fiabilité (délais bornés, #1009), l'offline (#1004, en émulation) et les fonctions métier (#1003, #1005, #1008), mais aucun axe ne gagne de point : les axes encore incomplets attendent des preuves de terrain, de matériel ou d'audit indépendant, que la phase n'apporte pas. La proposition du 14 décembre (87/100) reste une proposition ; le score officiel reste **86/100**.

## Décisions du propriétaire

Les 12 décisions du 14 décembre restent ouvertes (la 12, tablettes partagées, est traitée techniquement par #1004). S'y ajoutent :

| # | Décision | Origine | Recommandation |
|---|---|---|---|
| 13 | Méthode de répartition des coûts par contrat, règle de changement de mode de tarification, plafond de recette | #1003 | choisir avec le contrôle de gestion ; la route reste refusée (409) tant que la méthode n'est pas approuvée |
| 14 | PIN local par compte sur tablette partagée ; effacement des saisies sans auteur par un administrateur | #1004 | PIN si les tablettes sont réellement partagées |
| 15 | Texte du message de déconnexion (« tout sera supprimé » est faux après #1004) ; contrôle serveur de l'auteur (`X-Offline-Author`) | #1004 | corriger le texte après fusion de #1005 ; contrôle serveur en second temps |
| 16 | Qui lance une mesure de qualité des données ; seuils par client | #1005 | TENANT_ADMIN et OPS_MANAGER ; pas de seuil sans valeur approuvée |
| 17 | Durées de conservation par catégorie, base légale, sort du journal d'audit, valeurs d'anonymisation | #1006 | avis d'un juriste guinéen avec l'exploitant ; puis correctif de la purge GPS par migration |
| 18 | Accessibilité de la carte (marqueurs superposés), mention « limite fictive » sur la page des alertes | #1007 | regrouper les marqueurs proches ; ajouter la mention avant le 22 décembre |
| 19 | Indicateur « temps de rotation » (moyenne sensible aux extrêmes), trajets par catégorie d'engin, seuils statistiques | #1008 | valider les seuils avec un exploitant |
| 20 | Délai d'exécution SQL de 30 s, `idle_in_transaction_session_timeout`, seuils d'alerte du runbook ; propositions sur `errors.py` (pool saturé en 503), `config.py`, `main.py`, `authz_matrix.yaml` (`/ready` public), `healthcheck` Docker de l'API | #1009 | valider 30 s après une mesure des gros rapports sur recette ; `healthcheck` = changement de déploiement, accord requis |
| 21 | Coût par tonne absent tant qu'une rotation n'a pas de pesée valide (ou affiché « maximum ») ; journée de main-d'œuvre rattachée à son minuit UTC ; `VehicleCost.tonnes` nullable | #1011 | règle stricte proposée ; validation par la finance et un exploitant |
| 22 | Sémaphore Argon2 (2 par processus), budget de connexions PostgreSQL (`max_connections = 100`, +5 par processus pour le pool détaché), `mem_limit` si 4 processus, plafond GPS de 1 000 points/min par IP derrière un NAT opérateur, `pg_stat_statements` sur recette | #1012 | revoir le budget avant tout passage à 4 processus ; mesurer sur recette |
| 23 | Suppression des saisies hors ligne de plus de 7 jours mesurée à l'heure de l'appareil ; `navigator.storage.persist()` ; aucune version IndexedDB plus basse lors d'un retour arrière | #1014 | ne jamais supprimer une saisie jamais tentée ; demander la persistance du stockage |
| 24 | Texte de déconnexion, mention « limite fictive (DEMO) », regroupement des marqueurs au-delà de 8 engins ; correctif d'une ligne à prévoir dans `TrackReplay.tsx` | #1015 | valider avant la répétition du 20 décembre |
| 25 | Droits des objectifs (TENANT_ADMIN ne fixe aujourd'hui que le carburant distribué, faute de lire les autres indicateurs) ; écart masqué si l'objectif change pendant la période ; lien de menu « Objectifs par site » | #1016 | choisir avec un exploitant ; lien de menu après fusion de #1015 et #1016 |

## Démonstration du 22 décembre

Dossier : `docs/qa/PRESENTATION_2026-12-22.md` (dans #1007). Répétitions des 20 et 21 décembre à faire ; étapes à rejouer : S2, S4, S5, S8 complet, saisies carburant et HSE. Repli : `cedd11c`. Aucune démonstration publique.

## Conditions toujours bloquantes

Les 8 conditions de `docs/qa/GO_NO_GO.md` restent sans preuve : recette à jour, restauration externe, isolation sur recette, revue juridique, traceur physique, Android physique, capacité GPS mesurée, alertes éprouvées.

## Prochaine action

Revue et fusion de #1015 puis #1016 ; figer le candidat de démonstration sur `main` (`6a7969ed` ou plus récent, avec 9/9) avant le 19 décembre, puis répétitions des 20 et 21 décembre (repli : `cedd11c`).
