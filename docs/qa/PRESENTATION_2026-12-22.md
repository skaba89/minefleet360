# Présentation privée du 22 décembre 2026 — conduite et état de vérification

Rédigé le 15 décembre 2026 (FINAL99 Phase 7, lots 01 et 03). Ce document ne décrit que ce qui a été
**exécuté** ; chaque étape porte l'une des trois mentions « vérifié le … » (avec la source), « non vérifié » ou
« absent ». Toutes les sociétés, personnes, opérations, positions GPS, vitesses, limites, tarifs et approbations
de contrat montrés sont **fictifs** : aucune de ces valeurs n'est une valeur métier approuvée, aucune position
n'est présentée comme physique.

Répétitions : **20 décembre — à faire** ; **21 décembre — à faire**. Ni l'une ni l'autre n'a eu lieu à la date
de rédaction.

## Sources de vérification

| Repère | Ce qui a été exécuté le 15 décembre 2026 |
|---|---|
| T | `backend/tests/test_demo_seed.py`, API réelle, profil `qa` : 27 tests réussis |
| V | `minefleet demo verify` sur une base dédiée chargée par `demo seed --profile small --seed 42` : 41/41 |
| G | `frontend/e2e-demo/demo-gallery.spec.ts` à 390, 768 et 1440 px, `demo live-feed` lancé (voir `docs/qa/UI_GALLERY.md`) |
| S | `frontend/e2e-demo/saisies-demo.spec.ts` (projet Playwright `saisies`, lancé après tous les parcours en lecture seule) : S4, S5, S8 joués à l'écran ; S2 (refus, rien d'enregistré), S7 et S9 (16 décembre 2026) ; ces gestes consomment les scénarios |
| CI | job `demo-journeys` (`frontend/e2e-demo/parcours-demo.spec.ts`, profil `qa`, lecture seule), réussi sur `cedd11c` le 15 décembre 2026 |

## Les 24 étapes

| # | Étape | Compte | Écran | État |
|---|---|---|---|---|
| 1 | Connexion à un espace DEMO | ops-manager, direction, finance | `/connexion` | vérifié le 15 décembre 2026 (G, CI) |
| 2 | Tableau de bord et point critique | direction | `/` | vérifié le 15 décembre 2026 (CI) |
| 3 | Tour de contrôle : signaux du moment | ops-manager | `/tour-de-controle` | vérifié le 15 décembre 2026 (T, G) |
| 4 | Activité du jour : missions en cours (S0) | dispatcher.boke-mine | `/missions` | vérifié le 15 décembre 2026 (CI) |
| 5 | Parc : engin immobilisé par une panne (S1) | ops-manager | `/vehicules` | vérifié le 15 décembre 2026 (CI : panne ouverte à l'atelier) ; filtre « Immobilisé » non rejoué |
| 6 | Flotte GPS en mouvement, silhouettes (S18) | ops-manager ou auditor | `/flotte-gps` | vérifié le 15 décembre 2026 (T, G) — écart d'accessibilité des marqueurs superposés, voir « Risques » |
| 7 | Historique de trajet et zones (S13) | auditor | fiche véhicule → Historique de trajet | vérifié le 15 décembre 2026 (CI : entrée en aire de chargement) |
| 8 | Ouverture d'une alerte « Excès de vitesse » (S20) | ops-manager | `/flotte-gps/alertes` | vérifié le 15 décembre 2026 (T, G : DEMO-CAM-005, 48.1 km/h pour 40.0 km/h) |
| 9 | Prise en compte, clôture, historique de l'alerte | ops-manager | `/flotte-gps/alertes` | vérifié le 15 décembre 2026 (T, par l'API) ; clic « Prendre en compte » à l'écran non rejoué |
| 10 | Mission terminée et rotations pesées (S3) | dispatcher.boke-mine | `/missions/<id>` | vérifié le 15 décembre 2026 (CI) |
| 11 | Temps de rotation par trajet (S21) | ops-manager | `/indicateurs` | vérifié le 15 décembre 2026 (G : section affichée) ; valeurs non contrôlées |
| 12 | Mission bloquée puis reprise (S4) | dispatcher.boffa-port | `/missions` | automatisé (S, CI) : reprise à l'étape « En route à vide », suspension et reprise dans la chronologie ; rejoué le 15 décembre 2026 sur une base jetable `small` |
| 13 | Pesée en mode dégradé approuvée (S5) | ops-manager | `/pesees` | automatisé (S, CI) : enrôlement de la double authentification à la première connexion, puis « Approuver » ; rejoué le 15 décembre 2026 sur une base jetable `small` |
| 14 | Indicateurs de production (S6) | direction | `/indicateurs` | vérifié le 15 décembre 2026 (CI, V) |
| 15 | Contrat fictif, approbation simulée (S22) | direction | `/juridique` | vérifié le 15 décembre 2026 (T, G) |
| 16 | Revenus et marges, livraison non pesée (S19) | finance | `/couts`, bas de page | vérifié le 15 décembre 2026 (G, capture relue : BOFFA-PORT « Partiel (minimum) », pesée dégradée exclue) |
| 17 | Coût complet par engin (S12) | finance | `/couts` | vérifié le 15 décembre 2026 (CI, G) |
| 18 | Carburant : distribution à quatre yeux (S7) | fuel-manager.boke-mine puis ops-manager | `/carburant` | vérifié le 15 décembre 2026 pour la règle (V) ; automatisé (S, CI) : demande de 150 L, aucun bouton « Approuver » pour le demandeur, approbation par ops-manager, stock de cuve diminué de 150 L ; rejoué le 16 décembre 2026 sur une base jetable `small` |
| 19 | Panne et ordre de travail jusqu'à clôture (S8) | workshop-chief, mechanic.boffa-port | `/atelier` | automatisé (S, CI) : approbation, assignation au mécanicien du site, démarrage, 90 min saisies, compte rendu, aucun bouton de contrôle pour le mécanicien, contrôle conforme par le chef après relecture, « Clôturé » ; rejoué le 15 décembre 2026 sur une base jetable `small` |
| 20 | Incident HSE, action corrective, inspection non conforme (S9, S17) | dispatcher.boke-mine puis hse | `/hse` | vérifié le 15 décembre 2026 pour l'affichage (CI) et `HSE_ACTIONS_PENDING` (V) ; automatisé (S, CI) : déclaration (dispatcher), enquête et action confiée à ops-manager (hse), clôture refusée « Des actions correctives restent à réaliser ou à vérifier », réalisation (ops-manager), vérification puis « Clôturé » (hse) ; rejoué le 16 décembre 2026 sur une base jetable `small` |
| 21 | Smart Wheel Safety, capteur simulé | ops-manager de `fictif-transport` | `/iot` | vérifié le 15 décembre 2026 (G, hors espaces DEMO) ; capteurs Smart Wheel dans les espaces `demo-…` : **absent** |
| 22 | Qualité des données, synthèse sans IA | ops-manager | `/qualite-donnees` | vérifié le 15 décembre 2026 (G : « Texte calculé par l'application, sans intelligence artificielle. ») |
| 23 | Rôles et isolation (S2, S10, S11) | driver.boke-mine ; ops-manager sur `demo-tlm` | `/vehicules`, `/connexion` | vérifié le 15 décembre 2026 pour S10 et S11 (CI, V) ; refus `DRIVER_LICENSE_EXPIRED` (S2) automatisé (S, CI) : « Permis expiré ou non valide (échéance …) », rien d'enregistré ; **choisir un camion** (DEMO-CAM-001) : sur DEMO-VL-001 le motif affiché est « Catégorie de permis insuffisante », sur une pelle « Habilitation de conduite manquante » ; rejoué le 16 décembre 2026 |
| 24 | Réseau dégradé : dernière position connue | ops-manager | `/flotte-gps`, réseau coupé | vérifié le 15 décembre 2026 (G) ; préventif hors ligne (S14) : **absent** |

Les étapes 12, 13, 19 et les saisies des étapes 18, 20 et 23 ont été rejouées le 14 décembre 2026 sur une autre
instance (`DEMO_SCENARIOS.md`), pas dans ce lot : elles restent « non vérifiées » ici et sont à rejouer aux
répétitions.

Absents (aucune route créée dans ce lot) : écran « Dispatching » distinct (fonction portée par Missions et
Affectations) ; capteurs Smart Wheel dans les espaces DEMO (seul `fictif-transport` en a, simulés) ; revue des
roues alimentée (elle ne lit que des mesures `PHYSICAL`, il n'y en a aucune) ; maintenance préventive hors ligne
(S14) ; silhouettes moto, grue et fourgon (aucune catégorie d'engin correspondante sans migration : 11 des
15 catégories sont utilisées, 10 silhouettes distinctes à l'écran).

## Guide de navigation

1. Avant la séance (au moins 15 minutes) : base dédiée chargée et `minefleet demo verify` à 41/41 ; lancer
   `minefleet demo live-feed --api-url <API> --interval 15 --duration 120`. Le premier excès de vitesse s'ouvre
   environ 9 minutes après le lancement (observé deux fois le 15 décembre). Le flux réémet aussi, à l'arrêt, les
   engins garés.
2. Ouvrir l'URL de l'instance, espace `demo-bauxite`. Bandeau « Espace de démonstration … » visible sur chaque
   page : le montrer en ouverture.
3. Ordre conseillé : étapes 1 → 3 (tour de contrôle), 6 → 9 (GPS et alerte), 4, 10, 11, 14 (exploitation et
   production), 15 → 17 (contrats, revenus, coûts), 18 → 20, 22, 23, 24. L'étape 21 se fait dans l'espace
   `fictif-transport`, dans une autre fenêtre de navigation.
4. Dire à voix haute, à l'étape 8, que la limite de 40 km/h et les vitesses sont fictives : la page des alertes
   ne le rappelle pas elle-même (seul le bandeau global le fait).
5. Ne jamais dire qu'un contrat a été signé ou qu'un justificatif a été analysé : aucun document n'est déposé
   (« Aucun justificatif déposé pour ce contrat. »), l'approbation est simulée.

## Comptes de démonstration par rôle

Mots de passe : uniquement dans le fichier produit par `minefleet demo seed --credentials-out` (mode 600),
transmis par canal sûr puis supprimé ; à renouveler par `minefleet demo reset-credentials`. Aucun mot de passe
ici.

| Rôle | Espace `demo-bauxite` (sites BOKE-MINE, BOFFA-PORT) | Utilisé aux étapes |
|---|---|---|
| DIRECTION | `direction@demo-bauxite.example.com` | 1, 2, 14, 15 |
| OPS_MANAGER | `ops-manager@demo-bauxite.example.com` | 1, 3, 5, 6, 8, 9, 11, 13, 18, 22, 24 |
| FINANCE | `finance@demo-bauxite.example.com` | 16, 17 |
| AUDITOR | `auditor@demo-bauxite.example.com` | 6, 7 |
| DISPATCHER | `dispatcher.boke-mine@…`, `dispatcher.boffa-port@…` | 4, 10, 12, 20 |
| FUEL_MANAGER | `fuel-manager.boke-mine@…` | 18 |
| WORKSHOP_CHIEF / MECHANIC | `workshop-chief@…`, `mechanic.boffa-port@…` | 19 |
| HSE | `hse@…` | 20 |
| DRIVER | `driver.boke-mine@…` | 23 |
| TENANT_ADMIN | `admin@demo-bauxite.example.com` | paramétrage, si demandé |

Mêmes rôles dans `demo-or-hg` (site SIGUIRI-MINE) et `demo-tlm` (sites KAMSAR-DEPOT, CONAKRY-ATELIER), sur le
modèle `<rôle>@<espace>.example.com` ou `<rôle>.<site>@<espace>.example.com`. Étape 21 : compte OPS_MANAGER de
`fictif-transport` (sortie de `minefleet seed-fictif`).

## Parcours sans passerelle IA

La passerelle IA est coupée par défaut (`MF_AI_GATEWAY_ENABLED=false`, `docs/AI_GATEWAY.md`) et aucun échange
réel n'a jamais eu lieu. Toute la présentation se fait sans elle : le seul usage, « Rédiger une synthèse » sur
Qualité des données, affiche alors le texte calculé par l'application (étape 22, vérifié). Ne pas activer la
passerelle pour la séance (activation soumise à l'accord du propriétaire).

## Parcours en réseau dégradé

- Flotte GPS : à la coupure, la carte et la liste gardent la dernière position connue avec le message « hors
  connexion : dernière position connue, non actualisée » (étape 24, vérifié à trois largeurs).
- Si l'API devient injoignable : ne pas improviser de saisie ; passer aux captures de la galerie réalisées la
  veille sur la même instance (à produire à la répétition du 21 décembre ; ne jamais les diffuser).
- Si `demo live-feed` s'arrête : les camions passent en « Signal ancien » après quelques minutes ; le relancer
  (aucun effet sur les données chargées). Une alerte ouverte se referme dès que le camion repasse sous la limite.

## Parcours sans GPS physique (P9-04)

Aucun traceur ni boîtier GPS réel n'est raccordé (registre FINAL99, P9-16 BLOQUÉ). Toutes les positions montrées
viennent de `demo live-feed`, qui rejoue des trajets fictifs : le dire oralement dès l'étape 6.

- Formulation à employer : « positions simulées pour la démonstration ; le raccordement de traceurs réels fait
  l'objet d'une qualification à venir ». Ne jamais dire « en temps réel depuis les camions ».
- Si `demo live-feed` ne peut pas être relancé : rester sur la dernière position connue (étape 24, message
  « hors connexion : dernière position connue, non actualisée ») puis passer aux captures de répétition. Ne pas
  saisir de position à la main.
- Ne montrer ni vitesse ni alerte comme mesurée sur un engin réel ; la limite de 40 km/h est une valeur fictive.

## Hors candidat : ne pas montrer le 22

Le candidat reste `0c144291`. Les travaux fusionnés après lui sur `main` (phase 9, #1044 à #1058 : thème sombre
complet, cockpits par rôle, classement du dispatching, analyses carburant, qualité des données industrielle,
GPS intelligent, journal d'ingestion, correctif hors ligne iPhone) **ne sont pas dans l'instance de présentation**.
Ils tournent seulement sur la recette (`3965c691` depuis le 18-12, sans les fusions plus récentes).

- Ne pas annoncer ces fonctions comme disponibles dans la démonstration ; on peut les citer comme « en cours de
  qualification ».
- **Hors ligne sur iPhone : ne pas faire de démonstration.** L'essai physique du 17-18 décembre n'a pas abouti
  (saisie restée sur l'appareil, puis aucune saisie reçue) ; la cause n'est pas établie (registre, P9-02).
- Toute intégration d'un de ces travaux dans le candidat demande l'accord du propriétaire **avant le gel du 19**.

## Calendrier de sécurisation

| Date | Action | Condition |
|---|---|---|
| 19-12 | Gel du candidat `0c144291` | aucun changement ensuite sans défaut bloquant + accord |
| 20-12 | Répétition 1 sur l'instance actuelle (`00d2534d`) : 24 étapes, chronométrées | relever tout écart dans ce guide |
| 21-12 | Sauvegarde, mise à jour de l'instance vers `0c144291` (accord du 16-12), `demo verify` 41/41, répétition générale, captures de secours | si `demo verify` échoue : retour au repli `00d2534d` |
| 22-12 | Présentation ; `demo live-feed` lancé 30 min avant | parcours sans IA, positions présentées comme simulées |

## Retour à un candidat stable

1. Arrêter `demo live-feed`.
2. Revenir au code candidat (ci-dessous), migrations `alembic upgrade head` (tête **0112** pour `0c144291`,
   relevée dans le manifeste signé du 16 décembre ; la mention « 0110 » d'une version antérieure de ce guide était périmée).
3. Recréer la base dédiée, `minefleet create-platform-admin`, `minefleet demo seed --profile small --seed 42`
   (4 à 8 minutes mesurées le 15 décembre), `minefleet seed-fictif`, `minefleet seed-fictif-galerie`, puis
   `minefleet demo verify` : 41/41 attendu.
4. Relancer API, interface et `demo live-feed`, attendre l'ouverture de l'alerte.

## Candidat proposé

- **Candidat retenu** : `0c144291` (#1022), images signées construites le 16 décembre 2026 (run 49741233496),
  signatures vérifiées :
  - API `ghcr.io/skaba89/minefleet360/api@sha256:6d8d6fc178cff28fdff666c10d589c51dab2cce97659f4f5c63d54f32fd8da55` ;
  - interface `ghcr.io/skaba89/minefleet360/web@sha256:a337a58b64635ffe36c9643205170046734cd7c53d40cfdb494963dec47b83f3`.
- Les fusions suivantes (#1023 à #1030) ne touchent ni l'application ni sa base : tests, documentation et scripts
  d'exploitation. Le candidat reste donc `0c144291` ; la même image tourne sur la recette depuis le 16 décembre.
- **Gel le 19 décembre** : à partir de cette date, l'instance de présentation ne change plus, sauf défaut bloquant
  constaté en répétition et accord du propriétaire.
- **Mise à jour de l'instance de présentation le 21 décembre** (accord du propriétaire du 16) : sauvegarde, images
  ci-dessus, rechargement des données, `demo verify` 41/41, puis répétition générale.
- **Repli** : les images actuelles de l'instance de présentation (`00d2534d`), en place depuis le 15 décembre.

## Risques pour la séance

- Accessibilité : sur `/flotte-gps`, deux engins proches superposent leurs marqueurs (axe « target-size »,
  sérieux, à 390 et 1440 px) ; le cas de deux engins proches est traité par #1015 (écartement et regroupement), **inclus dans le candidat
  `0c144291`** : à revérifier aux répétitions. Cas résiduels (7 engins serrés ou plus au zoom maximal, bouton de groupe sous
  les commandes de zoom, liste accessible des engins d'un groupe) corrigés dans #1033 sur `main`, **hors candidat**.
- Valeurs fictives (limite de 40 km/h, tarifs à la tonne) : à présenter comme telles, oralement.
- Les répétitions des 20 et 21 décembre restent à faire ; aucune étape « non vérifiée » ne doit être montrée sans
  avoir été rejouée à ces répétitions.
