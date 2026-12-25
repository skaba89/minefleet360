# Galerie des écrans authentifiés (P09-D)

> **P8-18 (17 décembre 2026)** : galerie étendue à toutes les routes du routeur (écrans publics, fiches, console
> plateforme) et à 5 largeurs (390, 768, 1024, 1440, 1920 px) ; couverture, défauts et corrections dans
> `PREMIUM_UI_AUDIT.md`. Les tableaux ci-dessous décrivent l'état P09-D.

État au 13 décembre 2026. Objet : montrer les **vraies** interfaces authentifiées de MineFleet360, sur des
données exclusivement fictives, à trois largeurs, et y appliquer des contrôles responsive et d'accessibilité.
Ce n'est ni une démonstration publique, ni une validation fonctionnelle des modules.

## Fichiers

| Fichier | Rôle |
|---|---|
| `frontend/e2e/ui-gallery.spec.ts` | parcours, contrôles, expurgation, captures, rapports |
| `frontend/playwright.gallery.config.ts` | configuration dédiée (port Vite paramétrable, traces désactivées) |
| `.github/workflows/e2e-isolation.yml` | job `tenant-suite (galerie)` : étapes « UI gallery » et « Publish UI gallery captures » |

## Garde-fous

- Comptes lus dans la sortie de `minefleet seed-fictif` (`MF_E2E_ACCOUNTS`), jamais commités ; espace de travail
  `fictif-transport` ; toute connexion hors d'un espace `fictif-…` est refusée par le test.
- API locale uniquement (`MF_API_URL` vérifiée par la configuration).
- Expurgation avant capture (option `mask` de Playwright) : nom et initiale du compte connecté, code de l'espace,
  champs e-mail, téléphone et mot de passe, liens `mailto:`/`tel:`, tout texte ressemblant à une adresse e-mail,
  à un numéro international (`+224…`) ou à un jeton JWT, noms des conducteurs (liens vers la fiche).
- Pas de trace Playwright (elle contiendrait des jetons et des images non masquées).
- Images écrites dans `frontend/artifacts/ui-gallery/` (ignoré par Git) ; en CI, artefact `ui-gallery-captures`,
  **rétention 14 jours**, accès réservé aux personnes ayant accès au dépôt. Ne jamais les publier sur un site
  ni les joindre à une PR ou une issue.

## Écrans couverts et rôle utilisé

Chaque écran est ouvert avec le rôle fictif qui détient réellement sa permission de lecture (comme
`responsive.spec.ts`) : `TENANT_ADMIN` n'a pas les lectures d'exploitation et l'ancienne galerie capturait, pour
plusieurs écrans, « Vous n'avez pas accès à cette page. ». Ce message fait désormais échouer la galerie.

| Écran demandé | Route réelle | Rôle | Remarque |
|---|---|---|---|
| Tableau de bord | `/` | OPS_MANAGER | |
| Flottes / Véhicules | `/vehicules` | OPS_MANAGER | |
| Conducteurs | `/conducteurs` | OPS_MANAGER | noms masqués |
| GPS | `/flotte-gps` | OPS_MANAGER | |
| Dispatching | `/missions`, `/affectations` | OPS_MANAGER | **pas d'écran « Dispatching » distinct** : la fonction est portée par Missions et Affectations |
| Maintenance | `/maintenance`, `/atelier` | OPS_MANAGER | préventive et ordres de travail |
| Carburant | `/carburant` | OPS_MANAGER | |
| Smart Wheel Safety | `/iot` | OPS_MANAGER | **même écran que IoT** (titre « Smart Wheel Safety — équipements IoT ») |
| IoT | `/iot` | OPS_MANAGER | capturé une fois (`iot-smart-wheel-*.png`) |
| HSE | `/hse` | OPS_MANAGER | |
| Stocks / Pièces | `/pieces` | OPS_MANAGER | |
| Reporting / Indicateurs | `/indicateurs` | OPS_MANAGER | |
| Tour de contrôle | `/tour-de-controle` | OPS_MANAGER | |
| Qualité des données | `/qualite-donnees` | OPS_MANAGER | |
| Administration | `/administration` | TENANT_ADMIN | onglet Sites par défaut |
| (conservés de l'ancienne galerie) | `/pesees`, `/juridique` | OPS_MANAGER, TENANT_ADMIN | |

Ajouts P09-B (réponses du serveur réel, aucune réponse interceptée ni simulée côté navigateur) :

| Écran | Route | Rôle | Remarque |
|---|---|---|---|
| État vide | `/vehicules`, filtre « Réformé » | OPS_MANAGER | |
| État d'erreur | `/vehicules/<identifiant inexistant>` | OPS_MANAGER | 404 réel ; seule cette réponse est tolérée en console |
| Formulaire principal | `/missions`, « Nouvelle mission » | OPS_MANAGER | formulaire ouvert, non envoyé |
| Smart Wheel, capteur sélectionné | `/iot`, « Voir l'historique » | OPS_MANAGER | capteurs `SIMULATED`, voir ci-dessous |
| Rentabilité / Coûts | `/couts` | FINANCE | |
| Abonnement | `/abonnement` | TENANT_ADMIN | essai fictif « Business » |
| Factures | `/factures` | TENANT_ADMIN | |
| Démarrage | `/demarrage` | TENANT_ADMIN | |

L'écran plateforme `/plateforme/abonnements` n'est pas capturé : le garde-fou refuse tout compte hors d'un espace
`fictif-…` et n'a pas été assoupli.

26 écrans × 3 formats = 78 captures, plus `index.html` et `report-390.json`, `report-768.json`, `report-1440.json`.

## Capteurs simulés (Smart Wheel)

`minefleet seed-fictif-galerie`, à exécuter après `seed-fictif`, ajoute à `fictif-transport` un abonnement d'essai,
une passerelle et trois capteurs (pression, moyeu, serrage) avec 24 relevés chacun sur 12 heures.

- Provenance `SIMULATED` uniquement, identifiants `SIMULE-…` ; aucune donnée `PHYSICAL` n'est créée.
- Refusé hors `MF_ENV=local|test|ci`, sur une société non marquée fictive, et en réexécution.
- Registre créé par le service applicatif ; l'activation commerciale est ouverte puis refermée par la commande
  auditée `iot-entitlement` (d'où l'usage de `MF_OWNER_PASSWORD`).

**Blocage constaté, non contourné** : la revue des roues (anomalies, décisions, clôture) reste vide. L'évaluation
(`iot/review_evaluation.py`) et la lecture (`iot/review_read.py`) ne retiennent que les mesures `PHYSICAL`. La remplir
imposerait de déclarer physique un capteur fictif. La capture montre donc l'historique simulé et le message « Aucun
événement physique dans cet échantillon. » La capturer avec des anomalies relève de l'environnement de qualification
(P01/P04).

## Formats et contrôles

Formats : 390 × 844 et 768 × 1024 (émulation mobile, tactile), 1440 × 900 (poste) ; `deviceScaleFactor` 2,
capture pleine page.

Échecs réels (la galerie échoue, mais tous les écrans sont tout de même mesurés et capturés) :

- retour à `/connexion`, « Page introuvable. », « Vous n'avez pas accès à cette page. » (bloquants) ;
- titre `h1` visible absent ;
- débordement horizontal : `document.documentElement.scrollWidth > innerWidth` ;
- toute erreur de console ou exception de page ;
- tout écart axe (`@axe-core/playwright`, déjà dépendance du projet ; WCAG 2.0/2.1/2.2 A et AA, aucune règle
  désactivée). À 1440 px, c'est le premier contrôle axe du format poste (`responsive.spec.ts` couvre 360 et 768).

Les réponses HTTP ≥ 400 sont consignées (chemin seul) dans les rapports pour rattacher une erreur à son appel.

## Exécution

### CI

Job `tenant-suite (galerie)` du workflow `e2e-isolation` (P14-02 : base éphémère séparée des parcours ; le contrôle
requis `tenant-isolation` exige la réussite des deux parties) : étape « UI gallery » (`if: !cancelled()`), puis publication de `frontend/artifacts/ui-gallery/**` dans l'artefact
`ui-gallery-captures` (`actions/upload-artifact@v7`, `retention-days: 14`, publiée même si les contrôles
échouent). Les fichiers sont supprimés du runner à la fin du job.

### Manuelle (poste local)

Pile locale identique à la CI (`MF_ENV=ci`, `MF_MFA_ENFORCEMENT=off`, base éphémère, `minefleet
create-platform-admin`, `minefleet seed-fictif > <fichier temporaire>` puis `minefleet seed-fictif-galerie`), API démarrée, puis :

```bash
cd frontend
MF_E2E_ACCOUNTS=<fichier de comptes fictifs> MF_API_URL=http://localhost:8000 MF_UI_GALLERY=1 \
  npx playwright test --config=playwright.gallery.config.ts --trace off
```

Variables locales facultatives : `MF_UI_GALLERY_PORT` (port Vite, 5173 par défaut) et `MF_PW_CHROMIUM_PATH`
(Chromium déjà installé hors de Playwright). Ne pas les inscrire dans la CI. L'ancienne commande
`MF_UI_GALLERY=1 npm run e2e -- ui-gallery.spec.ts` reste possible (configuration par défaut, port 5173).
Ouvrir ensuite `frontend/artifacts/ui-gallery/index.html`. Supprimer le fichier de comptes après usage.

## Résultats de l'exécution locale du 13 décembre 2026

Pile locale : base éphémère chargée par `seed-fictif` uniquement (sans les données créées par les autres
parcours de la CI), API `:8090`, Vite `:5190`, Chromium 1243 (Playwright 1.65.2). 3 tests réussis sur 3.

| Écran | 390 | 768 | 1440 |
|---|---|---|---|
| Tableau de bord `/` | OK | OK | OK |
| Véhicules `/vehicules` | OK | OK | OK |
| Conducteurs `/conducteurs` | OK | OK | OK |
| GPS `/flotte-gps` | OK | OK | OK |
| Missions `/missions` | OK | OK | OK |
| Affectations `/affectations` | OK | OK | OK |
| Maintenance `/maintenance` | OK | OK | OK |
| Atelier `/atelier` | OK | OK | OK |
| Carburant `/carburant` | OK | OK | OK |
| Smart Wheel Safety — IoT `/iot` | OK | OK | OK |
| HSE `/hse` | OK | OK | OK |
| Pièces `/pieces` | OK | OK | OK |
| Indicateurs `/indicateurs` | OK | OK | OK |
| Pesées `/pesees` | OK | OK | OK |
| Administration `/administration` | OK | OK | OK |
| Contrats & assurances `/juridique` | OK | OK | OK |

OK = `h1` présent, aucun débordement horizontal, aucune erreur de console, aucun écart axe.
Captures relues visuellement (IoT à 390 px, Conducteurs à 1440 px, Administration à 768 px) : pages
authentifiées réelles, noms et identifiants masqués.

## Défauts et écarts constatés

- **Ancienne galerie** : avec `TENANT_ADMIN`, `/maintenance` (et d'autres écrans d'exploitation) affichait
  « Vous n'avez pas accès à cette page. » et des 403 en console ; corrigé dans la galerie par le choix du rôle.
- **Smart Wheel Safety** : historique capturé depuis P09-B sur des capteurs simulés ; la revue des roues reste
  vide (voir « Capteurs simulés »).
- **Dispatching** : pas d'écran dédié (voir tableau). Aucune route créée.
- **Administration à 768 px** : onglets tronqués, corrigé par P09-B (`e2e/admin-tabs.spec.ts`).
- Écarts du design system : `DESIGN_SYSTEM_AUDIT_P09A.md`.

## Limites

- Hors écrans ajoutés par P09-B, les contrôles portent sur la vue initiale (fiches et autres formulaires non
  ouverts, contrairement à `responsive.spec.ts`).
- En CI, la galerie a sa propre base : ses fiches (mission, ordre de travail, incident, inspection, pneu) sont créées
  par elle-même, par l'API, avec des valeurs fictives.
- axe ne remplace ni un essai au lecteur d'écran ni un appareil réel.

## Écrans de démonstration (P7, 15 décembre 2026)

Complément pour la présentation privée du 22 décembre : écrans des espaces `demo-…` (GPS, excès de vitesse,
rotations, contrats, marges) et Smart Wheel sur `fictif-transport`. Galerie **à la demande, hors CI**.

| Fichier | Rôle |
|---|---|
| `frontend/e2e-demo/demo-gallery.spec.ts` | parcours, contrôles (h1, débordement, console, axe), captures, rapports |
| `frontend/e2e/gallery-mask.ts` | expurgation partagée avec `ui-gallery.spec.ts` (déplacée, inchangée) |
| `frontend/playwright.demo.config.ts` | `MF_DEMO_PORT` (port Vite) et `MF_PW_CHROMIUM_PATH` facultatifs, locaux |

Garde-fous : mêmes règles que ci-dessus ; connexion refusée par le test hors d'un espace `demo-…` ou `fictif-…` ;
comptes lus dans les fichiers produits par `minefleet demo seed --credentials-out` (`MF_DEMO_ACCOUNTS`) et
`minefleet seed-fictif` (`MF_E2E_ACCOUNTS`), jamais commités ; traces désactivées ; images dans
`frontend/artifacts/demo-gallery/` (ignoré par Git), jamais jointes à une PR.

Préparation : base dédiée `minefleet_p7demo…`, `minefleet create-platform-admin`, `minefleet demo seed --profile
small --seed 42`, `minefleet seed-fictif`, `minefleet seed-fictif-galerie`, `minefleet demo verify` (41/41), API et
Vite démarrés, puis `minefleet demo live-feed` lancé **au moins 10 minutes** avant la galerie (premier excès de
vitesse vers la 9e minute). Exécution :

```bash
cd frontend
MF_DEMO_ACCOUNTS=<comptes demo> MF_E2E_ACCOUNTS=<comptes fictif> MF_API_URL=http://localhost:<port API> \
MF_DEMO_PORT=<port Vite> MF_DEMO_GALLERY=1 \
  npx playwright test --config=playwright.demo.config.ts --trace off demo-gallery.spec.ts
```

| Écran | Route | Rôle | 390 | 768 | 1440 |
|---|---|---|---|---|---|
| Flotte GPS, silhouettes | `/flotte-gps` | OPS_MANAGER (demo-bauxite) | OK (axe `target-size` avant correction) | OK | OK |
| Alerte excès de vitesse | `/flotte-gps/alertes` | OPS_MANAGER | OK | OK | OK |
| Tour de contrôle | `/tour-de-controle` | OPS_MANAGER | OK | OK | OK |
| Temps de rotation | `/indicateurs` | OPS_MANAGER | OK | OK | OK |
| Contrats fictifs | `/juridique` | DIRECTION | OK | OK | OK |
| Revenus et marges | `/couts` | FINANCE | OK | OK | OK |
| Qualité des données, synthèse sans IA | `/qualite-donnees` | OPS_MANAGER | OK | OK | OK |
| Flotte GPS, réseau coupé | `/flotte-gps` hors ligne | OPS_MANAGER | OK (axe `target-size` avant correction) | OK | OK (idem) |
| Smart Wheel, capteur simulé | `/iot` | OPS_MANAGER (fictif-transport) | OK | OK | OK |

Résultat local du 15 décembre 2026 (API `:8102`, Vite `:5202`, Chromium préinstallé) : 1 test réussi (768 px),
2 en échec (390 et 1440 px) sur le seul contrôle axe de `/flotte-gps`. Partout ailleurs : `h1` présent, aucun
débordement, aucune erreur de console, aucun écart axe. Relevés : 12 marqueurs, silhouettes benne, pelle,
niveleuse, chargeuse et véhicule léger ; alerte « DEMO-CAM-005 — 48.1 km/h au maximum pour 40.0 km/h
autorisés — En cours » ; signal présent dans la tour de contrôle ; message « dernière position connue » réseau
coupé. Captures relues : flotte GPS à 1440 px, alerte à 390 px, coûts et marges à 768 px.

Défauts constatés le 15 décembre (état de `6a7969ed`) ; les trois premiers sont corrigés par le flux
« démonstration UX » (voir « Corrections du 15 décembre » ci-dessous) :

- **Marqueurs superposés** (`/flotte-gps`, WCAG 2.5.8 « target-size », sérieux) : quand deux engins sont
  proches (camions sur la même aire), un marqueur en recouvre un autre et la cible restante fait moins de
  24 px. Défaut du composant de carte (pas de regroupement ni de décalage), visible aussi avec de vrais
  traceurs ; **non corrigé** (composant hors périmètre de ce lot). L'ancien recouvrement des engins garés
  (balises espacées de 90 m) est corrigé : balises espacées de 700 m et réémises par `demo live-feed`.
- À 1440 px, la carte cadre les deux sites de demo-bauxite et un marqueur peut passer sous les boutons de zoom.
- La page Alertes GPS ne rappelle pas, à côté de la limite de 40 km/h, qu'il s'agit d'une valeur fictive
  (seul le bandeau DEMO global le dit).
- Smart Wheel : l'écran de revue des roues reste vide sur des capteurs `SIMULATED` (comportement voulu) ; les
  espaces `demo-…` n'ont aucun capteur IoT, d'où la capture sur `fictif-transport`.

### Corrections du 15 décembre (flux « démonstration UX »)

- **Cause racine des marqueurs superposés** : `FleetMap.tsx` réécrivait `className` de chaque marqueur et retirait
  la classe `maplibregl-marker` (position absolue) posée par MapLibre. Les marqueurs suivaient alors le flux de la
  page : chacun était décalé de la largeur des précédents, n'était plus sur sa position mesurée et pouvait en
  recouvrir un autre. Corrigé (classes d'état modifiées une à une) ; la galerie vérifie désormais que chaque
  marqueur est en position absolue.
- **Engins réellement proches** (même aire) : disposition calculée à l'écran (`frontend/src/lib/markerLayout.ts`).
  La position géographique du marqueur reste la mesure ; seul un décalage en pixels est appliqué. Un marqueur
  écarté a un contour pointillé, un trait (sous les marqueurs) le relie à un point sur sa position mesurée, et son
  libellé accessible le dit. Au-delà de 8 engins qui se recouvrent, ou si l'écartement ne tient pas dans le cadre,
  un bouton rond porte le nombre d'engins et zoome sur eux ; au zoom maximal, les engins sont toujours écartés.
  Aucun marqueur écarté n'est laissé sous les boutons de zoom ni poussé hors du cadre. Mention sous la carte.
- **Limite fictive** : en espace `is_demo`, l'alerte d'excès de vitesse affiche « … km/h autorisés — limite
  fictive (DEMO) » et les réglages du site « (limite fictive, DEMO) » ; aucune mention hors espace DEMO.

Résultat local du 15 décembre (base dédiée, API `:8109`, Vite `:5209`, Chromium préinstallé, `demo live-feed`
lancé avant la galerie) : 3 tests réussis sur 3 (390, 768, 1440 px) ; 9 écrans par largeur, aucun écart axe,
aucun débordement, aucune erreur de console. Avant correction, sur la même base : `target-size` (1 nœud) à 390 px
sur `/flotte-gps`. Captures relues : flotte GPS à 390, 768 et 1440 px (engins de chaque site disposés en cercle
autour de leur position mesurée, boutons de zoom dégagés), alerte à 390 et 1440 px. Galerie P09-D
(`ui-gallery.spec.ts`) : 3 tests réussis sur 3 sur la même pile.


## Thème sombre (P8-18)

La même spécification rejoue, après le thème clair, la liste `DARK_PAGES` (15 écrans, dont la fenêtre de déconnexion
hors ligne) aux 5 largeurs avec la préférence « Sombre » mémorisée (`minefleet-theme-v1`), mêmes contrôles bloquants.
Captures `<écran>-sombre-<largeur>.png`, rapports `report-sombre-<largeur>.json`, dans le même `index.html` et le même
artefact. Détail et contrastes : `PREMIUM_UI_AUDIT.md`, section « Thème sombre complet ».

P11-20 : la liste claire gagne `/cockpits` et `/rapports` (68 écrans) ; `DARK_PAGES` passe à 20 écrans avec la
connexion, le mot de passe oublié (mesurés avant connexion ; attribut sombre exigé sur `<html>` dès le démarrage),
la qualité des données, les cockpits et les rapports. Total : 88 écrans × 5 largeurs = 440 captures. Détail :
`PREMIUM_UI_AUDIT.md`, section « Finalisation du design premium (P11-20) ».
