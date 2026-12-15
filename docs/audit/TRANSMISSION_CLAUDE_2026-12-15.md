# Transmission FINAL99 phase 7 — 15 décembre 2026

Base : `main` = `cedd11c7` (#1002), tête Alembic 0110. Au démarrage, la CI de `main` était verte sur 9 contrôles (sauvegarde-restauration vérifiée en fin de passage). Aucune PR n'était ouverte.

Rien n'a été fusionné ni déployé pendant cette session. Score officiel **86/100** et verdict **NO-GO commercial / GO conditionnel pilote fermé** : inchangés.

## PR ouvertes (toutes en brouillon)

Pour chaque PR, l'état brouillon et les 9 contrôles CI ont été vérifiés par l'API GitHub sur le SHA de tête indiqué. Les chiffres de tests sont ceux relevés par l'agent de chaque lot ; ils n'ont pas été rejoués par le coordinateur.

| PR | Lots | SHA vérifié | CI | Défauts prouvés sur `cedd11c` | Migration |
|---|---|---|---|---|---|
| #1003 | 11 marges des contrats | `3c4aa2b` | 9/9 | recette facturée deux fois ou nulle si le mode de tarification change en cours de mission | non |
| #1004 | 14 tablettes partagées hors ligne | `707cf64` | 9/9 | 4 : purge des saisies d'autres comptes, purge totale à la déconnexion, envoi avec le jeton d'un autre compte, rejeu au nom d'un autre compte après rafraîchissement dans un autre onglet | non (IndexedDB v2) |
| #1005 | 08 historique et 09 export de la qualité des données | `bc55e97` | 9/9 | aucun (fonction nouvelle) | **0111** |
| #1006 | 10 simulation de conservation, lecture seule | `fc173a8` | 9/9 | 2 prouvés par `xfail(strict=True)`, non corrigés : purge GPS de toutes les sociétés sans trace d'audit ; aucune purge de la quarantaine | non |
| #1007 | 01 et 03 démonstration du 22 décembre | `d90257d` | 9/9 | 4 : excès de vitesse fictif possible selon la graine, approbation simulée possible hors base DEMO et par son auteur, engins sans mission absents de la carte, trace Python sans droit | non |
| #1008 | 13 dispatching et rotations | `8a17f1d` | 9/9 | 2 : division par zéro (réponse 422 trompeuse) si `MF_ROTATION_MIN_CYCLE=0`, recommandations sans raison lisible | non |
| #1009 | 20 supervision et résilience | `c39212b` | 9/9 | 3 : `/ready` bloqué jusqu'à 130 s (défaut psycopg, lu dans son code) face à un PostgreSQL muet, même défaut sur le pool des compteurs d'authentification, aucun `statement_timeout` (règle ST-85) | non |
| #1011 | 12 coûts unitaires | `e2239ba` | 9/9 | 3 : tonnage et coût par tonne visibles sans `dispatch.indicators.read` (chef d'atelier), rotation sans pesée valide exclue du dénominateur (coût par tonne surestimé), main-d'œuvre comptée dans deux périodes contiguës coupées en cours de journée | non |
| #1012 | 19 tests de charge HTTP (local) | `7237e43` | 9/9 | 3 : audit des refus 403 et quarantaine GPS sur une seconde connexion du pool principal (40 refus simultanés : 32 réponses 500), Argon2 sans borne de concurrence (10 connexions sous 768 Mio : processus tués par manque de mémoire), N+1 sur le fuseau des sites (`/drivers`, `/workforce/expirations`) | non |

Fichiers communs : `docs/INDICATORS.md` (#1005 et #1008, passages distincts, aucun conflit attendu) et `backend/app/core/db.py` (#1009 et #1012) : après fusion de #1009, intégrer `main` dans #1012 et appliquer au pool détaché les mêmes délais de connexion et d'exécution.

**Ordre de fusion proposé** : #1007 d'abord (candidat de démonstration, à figer avant le 19 décembre), puis #1004, #1008, #1003, #1006 et #1005 (seule migration et fichiers générés). #1011 peut suivre #1003. #1009 après la démonstration et la validation du délai d'exécution de 30 s (une requête plus longue serait annulée, 503), puis #1012. Après chaque fusion : intégrer `main` dans la suivante, régénérer si besoin, attendre 9/9 sur le nouveau SHA.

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

Seul le code fusionné compte : aucune PR de cette phase ne l'est. La proposition du 14 décembre (87/100) reste une proposition ; le score officiel reste **86/100**. Après fusion, #1004 et #1007 pourraient appuyer l'axe « UX/UI et offline » sans le relever tant qu'aucun appareil Android réel n'est essayé.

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

## Démonstration du 22 décembre

Dossier : `docs/qa/PRESENTATION_2026-12-22.md` (dans #1007). Répétitions des 20 et 21 décembre à faire ; étapes à rejouer : S2, S4, S5, S8 complet, saisies carburant et HSE. Repli : `cedd11c`. Aucune démonstration publique.

## Conditions toujours bloquantes

Les 8 conditions de `docs/qa/GO_NO_GO.md` restent sans preuve : recette à jour, restauration externe, isolation sur recette, revue juridique, traceur physique, Android physique, capacité GPS mesurée, alertes éprouvées.

## Prochaine action

Revue et fusion une par une dans l'ordre proposé, puis répétitions de démonstration sur le candidat figé.
