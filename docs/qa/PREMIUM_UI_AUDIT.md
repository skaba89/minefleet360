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
