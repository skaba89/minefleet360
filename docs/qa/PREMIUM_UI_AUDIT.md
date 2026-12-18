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
| 6 | toutes les routes authentifiées | 901–1180 | Les tableaux passent en `display:block` (défilement interne) et ne remplissent plus la largeur de la carte : bande blanche à droite des tableaux courts | faible (esthétique) | `plateforme-societes-1024.png` | oui (P9-24) : classe `table-fits` posée par `lib/scrollable.ts` sur un tableau qui tient, affichage tableau pleine largeur |
| 7 | toutes les routes authentifiées | 390 | En-tête mobile haut d'environ 210 px CSS (site, thème, liens du compte) : le titre de page commence vers la moitié de l'écran | moyenne (ergonomie) | `objectifs-sites-390.png`, `gps-zones-390.png` | oui (P9-24) : trois rangées au lieu de quatre, voir section P9-24 |
| 8 | `/` | 1440, 1920 | Tuile « Équipements IoT » pleine largeur au-dessus du titre « Tableau de bord » : ressemble à une carte vide, doublon du bloc IoT plus bas | faible | `accueil-1920.png` | en partie (P9-24) : tuile de lien compacte avec chevron ; le doublon avec le bloc IoT reste à arbitrer |
| 9 | toutes | 1920 | Contenu sans largeur maximale : bandeau et lignes de texte de plus de 1 600 px | faible | `hse-checklists-1920.png`, `accueil-1920.png` | oui (P9-24) : contenu borné à 1560 px et centré au-delà de 1700 px, descriptions à 130 caractères |
| 10 | `/mine` | toutes | État « aucun site choisi » en texte orange, pas dans le cadre en pointillés des autres états vides | faible (cohérence) | `revue-miniere-390.png` | oui (P9-24) : classe `empty-state` |
| 11 | `/plateforme/*` | toutes | Sélecteur « Site : Tous mes sites » affiché au compte plateforme, sans objet | faible | `plateforme-etat-390.png` | oui (P9-24) : masqué sans lecture des sites (`organization.site.read`) |
| 12 | filtres de date (`/administration/journal`, autres) | toutes | Champs date au format du navigateur (« mm/dd/yyyy » sur le Chromium de la CI) | faible | `admin-journal-768.png` | non : dépend de la langue du navigateur, pas de l'application |
| 13 | champs et listes déroulantes | 768 | 36 px de haut sur tablette tactile (conforme WCAG 2.5.8, sous les 44 px recommandés) | faible | `report-768.json` (`smallTargets`) | oui (P9-24) : 44 px sur écran tactile (`pointer:coarse`) au-delà de 700 px |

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

## Corrections résiduelles (lot P9-24)

Présentation et accessibilité seulement : aucun texte métier, aucun comportement, aucun droit modifié. Nouveaux styles
en fin de `frontend/src/styles.css` (bloc « P9-24 »), **jetons uniquement** (aucune couleur écrite en dur, contrôlé par
`styles.test.ts`) : même règle en thème clair et sombre, contrastes des jetons inchangés.

Référence « avant » : artefact `ui-gallery-captures` de main, exécution 50164845561 (`3965c691`).
« Après » : exécutions 50251174840 (`76a57b9f`) et 50255529843 (`176378ef`), PR #1051 (section « Résultats CI P9-24 »
ci-dessous). Captures relues à l'œil, avant et après, aux mêmes cadrages.

| Défaut | Avant (capture) | Correction | Après (capture) |
|---|---|---|---|
| En-tête mobile trop haut (n° 7) | `accueil-390` : 4 rangées (menu ; site ; thème ; compte), environ 210 px CSS, titre vers la moitié de l'écran | jusqu'à 900 px : 3 rangées (menu et état ; site **et** thème ; compte), retour à la ligne forcé par `.topbar::before`, marges au lieu d'écart de rangée | `accueil-390`, `revue-miniere-390`, `vehicules-sombre-768` : environ 155 px ; contrôle de galerie ≤ 170 px à 390 px |
| Carré sombre près de « Sécurité » (901–1180 px) | `accueil-1024`, `plateforme-societes-1024` | c'était le masque d'expurgation de la galerie posé sur l'**initiale** du compte, affichée seule quand le nom est masqué (≤ 1180 px). L'initiale est masquée sur la même plage que le nom | `accueil-1024`, `plateforme-societes-1024` : plus de carré ; contrôle de galerie « pas d'initiale sans le nom » |
| Tableaux à 768 et 1024 px (n° 6, et fond d'en-tête de la section sombre) | `plateforme-societes-1024` : bande blanche à droite ; `vehicules-sombre-768` : fond d'en-tête et séparateurs arrêtés à la dernière colonne | `lib/scrollable.ts` (`fitTables`, déjà appelé par le cadre) mesure chaque tableau en affichage bloc ; s'il tient, classe `table-fits` → affichage tableau pleine largeur ; sinon défilement interne inchangé (classe retirée à chaque mesure, donc dès qu'il ne tient plus) | `plateforme-societes-1024`, `vehicules-sombre-768` : tableaux pleine largeur, en-tête jusqu'au bord |
| Mise en page à 1920 px (n° 9) | `accueil-1920`, `vehicules-1920` : contenu de 1 640 px de large | au-delà de 1700 px, contenu borné à 1 560 px et centré ; descriptions d'en-tête et de carte limitées à 130 caractères au-delà de 1440 px | `accueil-1920` : marges latérales, cartes moins étirées |
| Tuile « Équipements IoT » (n° 8) | `accueil-390`, `accueil-1024` : carte pleine largeur avec un seul mot, lue comme un bloc vide | tuile de lien compacte (grille `auto-fill`), couleur de lien, chevron dessiné en CSS (aucun texte ajouté) | `accueil-390`, `accueil-1024`, `accueil-1920` |
| État vide de `/mine` (n° 10) | `revue-miniere-390` : texte orange | même cadre pointillé que les autres états vides (`empty-state`), texte inchangé | `revue-miniere-390` |
| Sélecteur de site en console plateforme (n° 11) | `plateforme-etat-390`, `plateforme-societes-1024` | masqué quand le compte ne lit pas les sites (`organization.site.read`) : la liste n'est alors jamais chargée et le sélecteur ne proposait que « Tous mes sites ». Un site déjà choisi le garde affiché. Concerne la console plateforme (et le rôle conducteur, sans lecture des sites) ; aucun droit modifié | `plateforme-societes-1024` ; test `Layout.test.tsx`, contrôle de galerie sur les écrans plateforme |
| Cibles tactiles (n° 13) | rapports `report-768.json` : 213 commandes de moins de 44 px (clair), 78 (sombre) | sur écran tactile au-delà de 700 px : champs, listes, boutons à 44 px ; menu, cloche, liens du compte et liens du menu à 44 px sur tout écran tactile ; bouton menu et cloche à 44 px jusqu'à 900 px | 0 commande de moins de 44 px à 768 px, clair et sombre |
| Case « Je comprends… » de la fenêtre de déconnexion | `dialogue-deconnexion-hors-ligne-sombre-390/1440` : grand carré isolé au-dessus du texte ; fenêtre très large à 1440 px | case de 22 px sur la ligne de son texte (zone cliquable de 44 px de haut), fenêtre limitée à 44 rem, actions alignées avec un écart | `dialogue-deconnexion-hors-ligne-sombre-390/1440` |

Relevés des rapports, avant → après (405 écrans mesurés, 66 en clair et 15 en sombre × 5 largeurs) : débordements
0 → 0, écarts axe 0 → 0, erreurs de console 0 → 0, textes coupés 0 → 0, commandes de moins de 44 px aux formats
tactiles 291 → 0.

### Défaut révélé par la première exécution après correction, et corrigé

`dialogue-deconnexion-hors-ligne-sombre-1440` (après, exécution 50251174840) : « Mes sessions » et « Se déconnecter »
coupés sur deux lignes. Cause : au-delà de 1180 px, la barre ne passait pas à la ligne ; avec un nom de société long et
des sites créés par les parcours E2E aux noms de longueur variable, la liste « Site » s'élargit et la ligne est pleine
(défaut préexistant, dépendant des données : il n'apparaissait pas dans l'exécution de main). Correction : la règle
« passer à la ligne plutôt que couper » (P8-18, 901–1180 px) s'applique désormais à toute largeur au-delà de 900 px,
liens du compte sans césure ; au-delà de 1180 px, une barre qui tient garde sa disposition sur une ligne, et le
compte passé à la ligne est aligné à droite.

### Résultats CI P9-24

Exécution 50255529843 (tête `176378ef`), artefact `ui-gallery-captures` relu, 405 écrans mesurés : 0 débordement,
0 écart axe, 0 erreur de console, 0 texte coupé, 0 commande de moins de 44 px aux formats tactiles ; nouveaux
contrôles de galerie (en-tête à 390 px, initiale seule, sélecteur de site en console plateforme) passés. Barre du haut
relue à 1440 px (`dialogue-deconnexion-hors-ligne-sombre-1440` : une ligne, liens entiers ; `accueil-1440`) et à
1920 px (`accueil-1920` : disposition inchangée). Les 9 contrôles de la PR sont verts.

### Tests ajoutés

- `frontend/src/styles.test.ts` : aucune couleur écrite en dur dans le bloc P9-24 ; en-tête en trois rangées
  (ordre et retour à la ligne) ; cibles de 44 px ; tableaux `table-fits` ; initiale masquée sur la plage du nom ;
  barre qui passe à la ligne au-delà de 900 px.
- `frontend/src/lib/scrollable.test.ts` : classe `table-fits` posée quand le tableau tient, retirée dès qu'il déborde
  (défilement et arrêt clavier rétablis).
- `frontend/src/components/Layout.test.tsx` : sélecteur de site absent pour un compte plateforme, présent pour un
  compte qui lit les sites.
- `frontend/e2e/ui-gallery.spec.ts` (contrôles bloquants relevés sans interrompre la galerie) : hauteur de la barre du
  haut ≤ 170 px à 390 px, pas d'initiale visible sans le nom, pas de sélecteur de site sur les écrans plateforme.

### Défauts restants

- **Doublon IoT de l'accueil** : la tuile « Équipements IoT » et le bloc « Équipements IoT » du tableau de bord
  (affiché sans site choisi) mènent au même module. Supprimer l'un change le contenu : à arbitrer par le propriétaire.
- **Carte GPS** : panneau clair dans la page sombre (limite du fond de carte, inchangée).
- **Champs date** au format du navigateur (n° 12) et **401 au chargement des pages publiques** (n° 5) : hors présentation.
- **Masques de la galerie** : le nom du compte reste un rectangle sombre aux grandes largeurs (expurgation voulue,
  pas un défaut de l'application) ; barre latérale collante coupée dans les captures pleine page (effet de capture).
- **Tableaux** : un tableau mesuré pendant un changement de contenu non signalé au DOM (police chargée plus tard)
  garde sa disposition jusqu'à la mesure suivante (redimensionnement ou changement de contenu).
- Le format 1440 px n'a qu'une marge réduite pour la barre du haut avec un nom de société long : elle passe désormais
  sur deux lignes au lieu de couper les liens (hauteur de 66 px dépassée dans ce cas).

## Finalisation du design premium (P11-20)

Présentation et accessibilité seulement : aucun texte métier, aucun droit, aucune route, aucune entrée de menu
modifiés. Thème clair des écrans authentifiés inchangé hors cibles tactiles (écrans tactiles seulement) et colonne
« Définition » des rapports. Référence « avant » : artefact `ui-gallery-captures` de main, exécution 50319068019
(`7018ade6`). « Après » : section « Résultats CI P11-20 » ci-dessous.

### Défauts fermés

| Défaut (registre, limites P8-18 et P9-24) | Avant (capture) | Correction | Après (capture) |
|---|---|---|---|
| **Fond de carte sombre** : panneau clair dans la page sombre | `gps-sombre-1440` : rectangle `#eef1f4` éblouissant | `lib/basemap.ts` : en sombre, **mêmes tuiles locales** (PMTiles auto-hébergées, aucune tuile ni service ajouté) avec la variante de couleurs `dark` déjà livrée par `@protomaps/basemaps` 5.7.2 (mêmes couches, mêmes identifiants) ; fond neutre (pas de fichier de tuiles, carte hors ligne) à la couleur `earth` de cette variante (`#1f1f1f`). `lib/maplibre.ts` : la carte est créée dans le thème courant et repeinte au changement de thème (propriétés de peinture seulement : sources, marqueurs et tracés conservés, carte non recréée) | `gps-sombre-*` (fond neutre sombre : la CI ne sert pas de tuiles ; `gps-zones-sombre-*` n'affiche pas de carte sans zone) |
| Tracés des cartes (zones, traits des engins écartés, relecture de trajet) écrits en dur pour le fond clair | `#132338` (trait des engins écartés) quasi invisible sur un fond sombre | `MAP_OVERLAY_COLORS` (clair : valeurs historiques ; sombre : jetons du thème sombre), utilisé par `FleetMap`, `GeofenceOverviewMap`, `GeofenceDrawMap`, `TrackReplay` ; contraste ≥ 3:1 de chaque tracé sur chaque surface étendue de la variante sombre (terre, eau, routes, bâtiments, couverts végétaux), vérifié par `basemap.test.ts` | idem |
| **Écran de chargement** clair (restauration de la session) | « Chargement… » en haut de page, toujours clair | `enterpriseTheme.applyStoredThemeToDocument` appelé par `main.tsx` avant le premier rendu : thème sombre mémorisé (ou « Système » sur un système sombre) posé sur `<html>` ; thème clair : aucun attribut (rendu inchangé). `styles.css` : écran centré, indicateur circulaire aux jetons (`--skeleton`, `--accent`), immobile si l'utilisateur limite les animations | non capturable par la galerie (état transitoire) ; test `enterpriseTheme.test.ts` |
| **Pages publiques incohérentes** : connexion « nuit minière » sombre, mot de passe oublié / activation / réinitialisation sur fond clair uni | `connexion-1440` puis `mot-de-passe-oublie-1440` | `.login` reçoit les jetons sombres mesurés (bloc P8-18) et la photo de la connexion voilée (`login-mine.webp`, déjà servie), dans les deux thèmes comme la connexion ; carte du formulaire sur la surface sombre | `mot-de-passe-oublie-*`, `mot-de-passe-oublie-sombre-*`, `activation-sans-jeton-*`, `reinitialisation-sans-jeton-*` |
| `/cockpits` : écart axe `target-size` (WCAG 2.5.8, 20 nœuds) à 1024, 1440 et 1920 px, clair et sombre — « Définition et source » et « Écran détaillé » d'une ligne de haut, collés (révélé par la galerie de cette PR, exécution 50344111532, `report-1024.json`) | `cockpits-1440` (exécution 50344111532) | 32 px de haut sur tout écran | `cockpits-1440` |
| Cibles tactiles des nouveaux écrans | `/cockpits` : « Définition et source » (résumé dépliable) et « Écran détaillé » à la hauteur d'une ligne ; `/qualite-donnees` : liens vers les engins à revoir à 28 px (`qualite-donnees-390`) | 44 px sur écran tactile (`pointer:coarse`) | `cockpits-390`, `qualite-donnees-390` |
| `/rapports` : colonne « Définition » sur une seule ligne (tableau étiré sur plusieurs écrans, défilement interne obligatoire pour lire l'indicateur) | — (route absente de la galerie) | la colonne passe à la ligne (16 à 32 rem) | `rapports-*` |
| Couverture : `/cockpits` et `/rapports` absents de la galerie ; qualité des données, cockpits, rapports et pages publiques absents de la galerie sombre | — | ajoutés (`ui-gallery.spec.ts`) ; pages publiques sombres : attribut sombre exigé sur `<html>` avant connexion, absent en clair | 440 captures |
| « Carré sombre près de Sécurité » à 1024 px | — | **déjà fermé par P9-24** (initiale masquée sur la plage du nom) ; contrôle de galerie « pas d'initiale sans le nom » toujours actif | `accueil-1024` |

### Résultats CI P11-20

- Exécution 50344111532 (tête `bca1718d`) : la galerie a bloqué sur `/cockpits` (axe `target-size`, 1024 à 1920 px,
  clair et sombre), défaut corrigé par le commit suivant (ligne dédiée ci-dessus).
- Exécution 50350135961 (tête `a1067448`), artefact `ui-gallery-captures` : 440 captures (68 écrans en clair, 20 en
  sombre, × 5 largeurs), 0 débordement horizontal, 0 écart axe, 0 erreur de console, 0 texte coupé, 0 commande de
  moins de 44 px aux formats tactiles. Les 9 contrôles de la PR #1072 sont verts sur cette tête.
- Captures relues : `gps-sombre-1440` (fond neutre sombre au lieu du panneau clair), `mot-de-passe-oublie-1440` et
  `-390` (photo voilée, carte sombre), `reinitialisation-sans-jeton-768`, `connexion-sombre-1440` (inchangée),
  `cockpits-1440`, `cockpits-390`, `rapports-1440` (définitions à la ligne, tableau dans la carte),
  `rapports-sombre-390`, `qualite-donnees-sombre-390`.

### Contrastes ajoutés

- Tracés sombres sur le fond sombre (≥ 3:1, `basemap.test.ts`) : zone de flotte et limite de site `#8bc4ff`, trait des
  engins écartés `#eef4fa`, contour de zone `#b8c9dd`, tracé de géofence `#77e3ac`, trajet prévu `#a9bbd0`, trajet
  parcouru `#8bc4ff`, arrêts `#ffc35c`, zones interdites `#ff9fa9`, autres zones `#77e3ac`.
- Pages publiques : mêmes paires que le thème sombre (texte, liens, erreurs, succès sur la surface de la carte).
- Écran de chargement : `--muted` sur `--bg` ≥ 4,5:1 dans les deux thèmes, indicateur `--accent` sur `--bg` ≥ 3:1.

### Défauts restants (P11-20)

- **Marqueurs de la carte** : pastilles claires (fond blanc) dans les deux thèmes, mesurées sur fond blanc ; contrôles
  de zoom et attribution MapLibre restent clairs. Choix assumé : les pastilles restent lisibles sur les deux fonds.
- **Fond sombre sur tuiles réelles non vu en CI** : la CI n'a pas de fichier PMTiles (fond neutre seul) ; la variante
  sombre des tuiles est celle du paquet (non modifiée), à relire sur une instance qui sert `/basemap/*.pmtiles`.
- **Premier affichage** : `index.html` sans script (CSP) ; la page reste blanche jusqu'à l'exécution du module
  principal (quelques dixièmes de seconde), puis passe au thème mémorisé.
- Après une déconnexion, le cadre retire l'attribut de `<html>` (comportement P8-18 inchangé) : les pages publiques
  sont toujours sombres de toute façon ; seul un écran de chargement ultérieur dans le même onglet serait clair.
- Restes antérieurs inchangés : doublon IoT de l'accueil (arbitrage), champs date au format du navigateur, 401 au
  chargement des pages publiques, masques et barre latérale coupée dans les captures pleine page.
