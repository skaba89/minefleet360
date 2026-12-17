# Audit de design de toutes les routes aux 5 largeurs (P8-18)

État au 17 décembre 2026. Objet : relire **toutes** les routes déclarées dans `frontend/src/App.tsx` à 390, 768,
1024, 1440 et 1920 px, sur des captures Playwright réelles produites en CI (données fictives), et corriger les
défauts nets et localisés. Complète `UI_GALLERY.md` (galerie P09-D, outillage) et `DESIGN_SYSTEM_AUDIT_P09A.md`
(écarts du design system) ; ne les remplace pas.

## Outillage

- Galerie existante étendue, pas de galerie concurrente : `frontend/e2e/ui-gallery.spec.ts`, configuration
  `frontend/playwright.gallery.config.ts`, étape « UI gallery (all routes, 390/768/1024/1440/1920 px) » du job
  `tenant-isolation` (`.github/workflows/e2e-isolation.yml`, délai porté de 25 à 35 min).
- Artefact CI `ui-gallery-captures` (rétention 14 jours, accès réservé au dépôt) : PNG, `index.html`,
  `report-<largeur>.json`. Aucune capture n'est commitée.
- Contrôles bloquants inchangés (retour à la connexion, accès refusé, h1 absent, débordement horizontal, erreurs de
  console, axe WCAG 2.0/2.1/2.2 A et AA sans règle désactivée), plus : « Page introuvable » interdite sauf sur la
  route attrape-tout, où elle est exigée.
- Relevés **indicatifs** ajoutés aux rapports (n'échouent pas) : commandes de moins de 44 px de haut aux formats
  tactiles (`smallTargets`) et textes coupés (`clipped`, hors textes réservés aux lecteurs d'écran).
- Densité : 2 à 390 et 768 px, 1 à 1024, 1440 et 1920 px (poids de l'artefact ; 1440 px était à 2).

## Couverture

Avant : 23 routes distinctes du routeur (28 écrans avec les états), 3 largeurs.
Après : 61 routes distinctes, soit toutes les routes du routeur (66 écrans avec les états), 5 largeurs,
330 captures.

| Groupe | Routes ajoutées | Compte |
|---|---|---|
| Publiques | `/connexion`, `/mot-de-passe-oublie`, `/activation`, `/reinitialisation` (sans jeton : « lien incomplet ») | aucun |
| Exploitation | `/flotte-gps/zones`, `/flotte-gps/alertes`, `/mon-suivi`, `/vehicules/echeances`, `/atelier/fiabilite`, `/pneus`, `/hse/inspections`, `/mine`, `/objectifs-sites`, `/mes-saisies`, `/mon-compte/securite`, `/mon-compte/sessions`, `*` (page introuvable) | OPS_MANAGER (fictif-transport) |
| HSE | `/hse/checklists` | HSE |
| Administration | `/administration/sites`, `utilisateurs`, `journal`, `lieux-matieres`, `documents-exiges`, `sous-traitants` | TENANT_ADMIN |
| Fiches | `/vehicules/:id`, `/conducteurs/:id` (nom masqué), `/missions/:id`, `/atelier/:id`, `/hse/:id`, `/hse/inspections/:id`, `/pneus/:id` : premier lien de la liste, aucun identifiant inventé | OPS_MANAGER (fictif-minier, où les parcours CI créent les données) |
| Plateforme | `/plateforme/societes`, `nouvelle-societe`, `plans`, `abonnements`, `facturation`, `support`, `etat` | PLATFORM_ADMIN de la base éphémère CI |

Console plateforme : P09-D l'avait écartée (garde-fou `fictif-…`). Elle est désormais capturée avec le compte
plateforme créé par `minefleet create-platform-admin` dans la base éphémère de la CI (`MF_PLATFORM_ACCOUNT`), API
locale imposée ; les sociétés affichées sont celles du seed fictif et des parcours E2E. Le garde-fou `fictif-…`
reste appliqué à tous les comptes de société.

## Défauts constatés

Exécution CI n° 1 : run 50012004315 (commit `ba19a32c`), 66 écrans × 5 largeurs mesurés et capturés.
Captures relues à l'œil : `mes-saisies-1024`, `plateforme-societes-1024`, `accueil-1920`, `hse-checklists-1920`,
`fiche-mission-390`, `fiche-ordre-travail-768`, `admin-journal-768`, `objectifs-sites-390`, `gps-zones-390`,
`revue-miniere-390`, `plateforme-etat-390`, `connexion-1024`.

| # | Route | Largeur | Défaut | Gravité | Capture | Corrigé |
|---|---|---|---|---|---|---|
| 1 | toutes les routes authentifiées | 1024 | La barre supérieure déborde de 3 px (`scrollWidth` 1027) : « Se déconnecter » coupé au bord droit, « Mes sessions » sur deux lignes ; en console plateforme, nom de l'espace tronqué (« Platefo… »). Plage touchée : 901 à 1180 px. | sérieuse | `mes-saisies-1024.png`, `plateforme-societes-1024.png` | oui : `styles.css`, la barre passe à la ligne de 901 à 1180 px, liens du compte sans césure |
| 2 | `/missions/:id` (et toute fiche à valeur composée) | toutes | « Échéance » affichée sans valeur : `Fact` ne mettait « — » que si le contenu était nul, pas une liste de parties vides | moyenne (état vide manquant) | `fiche-mission-390.png` | oui : `components/forms.tsx` (`Fact`), test `components/forms.test.tsx` |
| 3 | listes paginées (`/vehicules`, `/conducteurs`, `/hse`, `/pieces`, `/iot`, `/tour-de-controle`, administration, plateforme) | 768 | Boutons « Précédent » / « Suivant » à 30 px de haut sur tablette tactile (44 px seulement sous 700 px) | moyenne (cible tactile) | `vehicules-768.png`, rapport `report-768.json` | oui : `styles.css`, 44 px en `pointer:coarse` au-delà de 700 px |
| 4 | `/administration/journal` | 768 | Bouton-lien « Voir » à 18 px de haut | moyenne (cible tactile) | `admin-journal-768.png` | oui : même règle `pointer:coarse` (`button.link`) |
| 5 | `/connexion`, `/mot-de-passe-oublie`, `/activation`, `/reinitialisation` | toutes | Erreur de console « 401 » au chargement : l'application tente de restaurer la session (`/api/v1/auth/refresh`) sans cookie | faible (bruit console, pas d'effet visible) | rapports | non : comportement d'authentification hors périmètre ; seule cette réponse est tolérée par la galerie sur ces 4 écrans |
| 6 | toutes les routes authentifiées | 901–1180 | Les tableaux passent en `display:block` (défilement interne) et ne remplissent plus la largeur de la carte : bande blanche à droite des tableaux courts | faible (esthétique) | `plateforme-societes-1024.png` | non : la correction demande un conteneur de défilement autour de chaque tableau (balisage de nombreux écrans) |
| 7 | toutes les routes authentifiées | 390 | En-tête mobile haut d'environ 210 px CSS (site, thème, liens du compte) : le titre de page commence vers la moitié de l'écran | moyenne (ergonomie) | `objectifs-sites-390.png`, `gps-zones-390.png` | non : relève de `Layout.tsx`, hors périmètre de ce lot |
| 8 | `/` | 1440, 1920 | Tuile « Équipements IoT » pleine largeur au-dessus du titre « Tableau de bord » : ressemble à une carte vide, doublon du bloc IoT plus bas | faible | `accueil-1920.png` | non : choix de contenu de la page d'accueil, à arbitrer |
| 9 | toutes | 1920 | Contenu sans largeur maximale : bandeau et lignes de texte de plus de 1 600 px | faible | `hse-checklists-1920.png`, `accueil-1920.png` | non : décision de mise en page globale |
| 10 | `/mine` | toutes | État « aucun site choisi » en texte orange, pas dans le cadre en pointillés des autres états vides | faible (cohérence) | `revue-miniere-390.png` | non |
| 11 | `/plateforme/*` | toutes | Sélecteur « Site : Tous mes sites » affiché au compte plateforme, sans objet | faible | `plateforme-etat-390.png` | non : `Layout.tsx` |
| 12 | filtres de date (`/administration/journal`, autres) | toutes | Champs date au format du navigateur (« mm/dd/yyyy » sur le Chromium de la CI) | faible | `admin-journal-768.png` | non : dépend de la langue du navigateur, pas de l'application |
| 13 | champs et listes déroulantes | 768 | 36 px de haut sur tablette tactile (conforme WCAG 2.5.8, sous les 44 px recommandés) | faible | `report-768.json` (`smallTargets`) | non : changement de densité global des formulaires |

Aucun écart axe, aucune page sans h1, aucun débordement hors du n° 1, aucun texte coupé (hors textes réservés aux
lecteurs d'écran) sur les 330 captures de l'exécution n° 1.

## Vérification des corrections

Exécution CI 50016656669 (tête `69d18fbb`, PR #1038), artefact `ui-gallery-captures` relu : 0 débordement horizontal
aux 5 largeurs (390, 768, 1024, 1440, 1920) sur les 66 écrans ; contrôles axe, console et HTTP passés.
À 1024 px, « Se déconnecter » est visible (barre du haut sur deux lignes).

Nouvelles observations sur la capture de l'accueil à 1024 px, à traiter :

- carré sombre et vide à gauche du lien « Sécurité » dans la barre du haut ;
- barre latérale coupée dans la capture pleine page (probablement un effet de la capture d'un élément fixe ; à confirmer dans un navigateur).

## Thème sombre complet (lot P8-18 « thème sombre »)

### Avant / après

- **Avant** : « Thème : Sombre » ne changeait que la barre du haut (bloc « Opt-in dark workspace frame » de
  `styles.css`) ; tout le contenu restait clair, la préférence était perdue à chaque rechargement et « Automatique »
  n'était pas mémorisé.
- **Après** : toute l'application authentifiée passe en sombre (barre du haut, contenu, cartes, tableaux,
  formulaires, onglets, badges d'état, bannières, état hors ligne, fenêtre de déconnexion, graphiques du tableau de
  bord et du carburant, liste des engins regroupés de la carte). La barre latérale, déjà sombre, est inchangée.
  L'écran de connexion a sa propre maquette sombre (« nuit minière ») et n'est pas concerné.

### Mise en œuvre

- `frontend/src/styles.css` : bloc `[data-enterprise-theme=dark] { … }` en fin de feuille qui redéfinit **tous** les
  jetons de couleur de `:root` (sauf `--nav-muted`, barre latérale) et pose `color-scheme:dark` (listes déroulantes,
  cases à cocher, barres de défilement natives). 16 couleurs écrites en dur dans les règles du thème clair sont
  devenues des jetons (`--link`, `--accent-hover`, `--on-danger`, `--hover-bg`, `--hover-border`, `--marker-stopped`,
  `--field-bg-soft`, `--table-head-bg`, `--table-head-text`, `--row-hover`, `--badge-neutral`, `--chart-axis`,
  `--chart-grid`, `--chart-track`, `--skeleton`, `--bg-glow`) **avec la même valeur en clair** ; les autres
  remplacements utilisent des jetons existants de même valeur (`#fff` → `--surface`, `#132338` → `--text`). Une
  comparaison automatique (jetons remplacés par leur valeur claire) ne montre aucune différence de règle claire hors du
  bloc « Opt-in » supprimé, qui ne s'appliquait qu'en sombre.
- Le reste (barre du haut, avatars, tuiles d'indicateurs, pastilles GPS, tracé des positions, bandeau hors ligne,
  ombres, fond de `<dialog>` modal) est surchargé uniquement sous l'attribut.
- `frontend/src/components/Layout.tsx` (changement minimal) : préférence lue avant le premier rendu (pas de flash du
  thème clair dans le cadre), mémorisée à chaque choix, attribut posé aussi sur `<html>` (fond de page, contrôles natifs,
  fenêtres modales) et retiré à la déconnexion ; l'option « Automatique » s'appelle désormais « Système » et suit
  `prefers-color-scheme` en direct.
- `frontend/src/lib/enterpriseTheme.ts` : clé dédiée `minefleet-theme-v1` (préférence d'appareil, aucune donnée
  personnelle), valeur validée (`light`, `dark`, `system`) ; valeur invalide → thème clair et clé effacée ; stockage
  refusé → thème clair sans erreur. Thème clair par défaut (aucun changement pour les utilisateurs existants).
- `frontend/src/pages/FleetDashboard.tsx` : classe `chart-track` sur les deux pistes des graphiques (attribut SVG
  `#edf3fa` conservé en clair, piste sombre en thème sombre).

### Contrastes mesurés (thème sombre)

Calculés par `frontend/src/styles.test.ts` sur la vraie feuille de style (formule WCAG 2.x) ; le test échoue si un
jeton sombre descend sous le seuil.

| Paire | Rapport | Seuil |
|---|---|---|
| texte `#eef4fa` / fond `#0d1828` | 16,09 | 4,5 |
| texte / surface `#16263a` | 13,81 | 4,5 |
| texte secondaire `#b8c9dd` / surface | 9,06 | 4,5 |
| texte secondaire / en-tête de tableau `#1c2f46` | 8,05 | 4,5 |
| en-tête de tableau `#d3e0ee` / `#1c2f46` | 10,14 | 4,5 |
| badge neutre `#c9d6e5` / `#24384f` | 8,12 | 4,5 |
| ok `#77e3ac` / `#133a2b` | 8,02 | 4,5 |
| attention `#ffd080` / `#3b2c10` | 9,39 | 4,5 |
| danger `#ff9fa9` / `#401d25` | 7,59 | 4,5 |
| bouton principal `#0d1828` / `#8bc4ff` | 9,71 | 4,5 |
| bouton danger `#0d1828` / `#ff9fa9` | 9,15 | 4,5 |
| lien et accent `#8bc4ff` / surface | 8,33 | 4,5 |
| texte indicatif `#a3b6cc` / surface | 7,37 | 4,5 |
| axes des graphiques `#a9bbd0` / surface | 7,80 | 4,5 |
| contour de champ `#8aa3bf` / surface | 5,88 | 3 |
| focus `#e8c17a` / fond | 10,47 | 3 |
| engin en mouvement `#77e3ac` / surface | 9,74 | 3 |
| engin à l'état inconnu `#8bc4ff` / surface | 8,33 | 3 |
| signal ancien (hors ligne) `#ff9fa9` / surface | 7,86 | 3 |
| engin à l'arrêt `#ffc35c` / surface | 9,63 | 3 |
| courbes `#5fb0ff` et `#3fd08a` / surface | 6,66 et 7,72 | 3 |
| plus faible couleur de graphique écrite dans un `.tsx` (`#6685ad`, répartition des états) / surface | 4,02 | 3 |

Couleurs de sécurité : quatre teintes distinctes (vert, bleu, rouge rosé, ambre) ; le signal ancien garde en plus son
contour pointillé, la couleur n'est jamais le seul indice (libellés dans les titres et la liste).

Axe (WCAG 2.0/2.1/2.2 A et AA, aucune règle désactivée) : exécuté par la galerie en CI sur les écrans sombres
ci-dessous ; résultat dans la section « Résultats CI » plus bas.

### Routes couvertes par la galerie en thème sombre

`frontend/e2e/ui-gallery.spec.ts`, liste `DARK_PAGES`, aux 5 largeurs (390, 768, 1024, 1440, 1920 px), mêmes contrôles
bloquants que le thème clair (h1, débordement, console, HTTP, axe) et en plus : attribut `data-enterprise-theme=dark`
vérifié sur le cadre et sur `<html>`. Captures `<écran>-sombre-<largeur>.png`, rapports `report-sombre-<largeur>.json`.

Tableau de bord (`/`), tour de contrôle, véhicules, carte GPS (`/flotte-gps`), zones GPS, atelier, carburant, HSE,
indicateurs, formulaire « nouvelle mission », état d'erreur (fiche véhicule introuvable), Smart Wheel (capteur simulé,
graphique), administration des utilisateurs, ordre de travail (fiche), **fenêtre de déconnexion hors ligne** (brouillon
local fictif conservé sur l'appareil, réseau coupé : bandeau hors ligne et fenêtre modale ; rien n'est envoyé au
serveur). 15 écrans × 5 largeurs = 75 captures.

### Défaut révélé par la galerie sombre et corrigé (thème clair et sombre)

Première exécution CI (run 50145048088, tête `95147002`) : à 1024 px, la galerie sombre a bloqué 7,5 min sur le clic
« Se déconnecter » de l'écran « fenêtre de déconnexion ». Cause, visible sur la capture `fiche-ordre-travail-sombre-1024`
: entre 901 et 1180 px, la barre du haut passe sur deux lignes (correction P8-18 précédente) mais sa rangée de grille
restait fixée à 66 px ; la 2e ligne (« Sécurité », « Mes sessions », « Se déconnecter ») débordait sous le contenu, qui
interceptait le clic. Ce défaut existait aussi en thème clair (la galerie claire vérifie la visibilité du bouton, pas
le clic). Correction : `grid-template-rows:minmax(66px,auto) …` dans cette seule plage ; hauteur inchangée quand la
barre tient sur une ligne. C'est le **seul** changement de rendu du thème clair de ce lot, et il corrige un défaut.
Les actions de l'écran ont désormais un délai de 10 s (échec lisible au lieu d'un blocage).

### Résultats CI

Exécution 50151946708 (tête `1119d6f9`, PR #1044), artefact `ui-gallery-captures` relu : 405 captures, dont 75 en
thème sombre (15 écrans × 5 largeurs). Thème sombre : 0 écart axe, 0 erreur de console, 0 débordement horizontal,
0 texte coupé aux 5 largeurs. Thème clair : mêmes résultats sur les 66 écrans (330 captures). Relevé indicatif inchangé
: cibles de moins de 44 px à 768 px (78 en sombre, 213 en clair ; champs de 36 px sur tablette, n° 13 ci-dessus).
Étape galerie : 11 min 22 s (job `tenant-isolation` : 22 min, délai 35 min).

Captures relues : tableau de bord 1440 et clair 1024 (barre sur deux lignes, « Se déconnecter » dégagé), véhicules
768, carte GPS 1440, HSE 1920, formulaire mission 390, Smart Wheel 1440, ordre de travail 1024, fenêtre de déconnexion
390 et 1440. Défauts encore visibles :

- fenêtre de déconnexion : la case « Je comprends… » est un grand carré isolé au-dessus de son texte (`label` en
  colonne, contrôle de 36 px) ; présent aussi en thème clair, non corrigé ici (changerait le rendu clair) ;
- carte GPS : panneau clair dans la page sombre (limite ci-dessous) ;
- tableaux à 768 px : le fond d'en-tête s'arrête à la dernière colonne (tableau en `display:block`), plus visible en
  sombre qu'en clair ;
- artefacts de capture pleine page déjà connus : barre latérale collante coupée ou décalée, masques d'expurgation.

### Limites

- **Fond de carte MapLibre clair** : le fond auto-hébergé n'a pas de style sombre validé. Dans la carte, marqueurs,
  contours d'état, focus et fenêtres gardent la palette claire mesurée sur ce fond (bloc `.maplibregl-map`) ; la carte
  apparaît donc comme un panneau clair dans une page sombre. Un fond sombre demande un style de tuiles dédié et une
  nouvelle mesure des marqueurs.
- Couleurs des tracés de cartes (géofences, relecture de trajet) inchangées pour la même raison.
- Pas de script dans `index.html` (CSP, fichier hors périmètre) : avant le montage de l'application (écran de
  chargement, connexion), la page reste claire ; le cadre authentifié est sombre dès son premier rendu.
- Thème clair par défaut ; « Système » doit être choisi une fois pour suivre le système.
- Les pages publiques (connexion, mot de passe oublié, activation) ne suivent pas la préférence.
- Contraste des bordures décoratives des cartes (`#40556d` / surface : 2,0) : non requis par WCAG 1.4.11 (la carte
  n'est pas une commande) ; les contours de champs sont, eux, à 5,88.
