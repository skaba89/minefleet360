# Design system

État constaté dans le code le 1er décembre 2026. Deux surfaces, deux feuilles de style volontairement distinctes : l'application
(`frontend/src/styles.css`) et le site vitrine (`website/src/styles/site.css`). Aucune bibliothèque de composants.

## Application : jetons

La valeur fait foi dans `:root` ; ne pas la recopier ailleurs.

| Jeton | Usage |
|---|---|
| `--bg`, `--surface`, `--border` | fond de page, cartes, séparateurs |
| `--field-border` | contour des champs (≥ 3:1, un champ doit se voir) |
| `--text`, `--muted`, `--placeholder` | texte, texte secondaire, exemple de saisie |
| `--accent`, `--accent-text`, `--focus` | action principale, son texte, contour de focus |
| `--ok`, `--warn`, `--bad` (et `-bg`) | états, toujours par paire texte / fond |
| `--line-soft`, `--nav-muted`, `--chart-blue`, `--chart-green` | lignes de tableau, texte secondaire du menu, séries des graphiques |
| `--marker-moving`, `--marker-unknown`, `--marker-offline` | fond des marqueurs de carte, texte blanc |

## Application : composants partagés

| Composant | Fichier | Règle |
|---|---|---|
| `DataState` | `components/common.tsx` | chargement, erreur et vide de toute zone de données |
| `ErrorMessage` | `components/common.tsx` | 403, 404 et motifs de refus ; jamais d'erreur brute |
| `AccessDenied` | `components/common.tsx` | refus d'une page entière |
| `Badge` | `components/common.tsx` | état : `ok`, `warn`, `bad`, `neutral` ; le texte porte le sens |
| `Pager` | `components/common.tsx` | pagination serveur |
| `ActionForm`, `Fact`, `Options` | `components/forms.tsx` | envoi unique, fiche, options d'un select |
| `.tabs` | `styles.css` | onglets : liens `NavLink` ou boutons `aria-pressed` ; passent à la ligne, jamais de défilement masqué |
| `.empty-state` | `styles.css` | état vide ; posé par `DataState`, à reprendre si la liste est écrite à la main |
| `Icon` | `components/Icon.tsx` | icônes décoratives accompagnées d'un libellé |

Mise en page téléphone et tablette : voir `RESPONSIVE.md`.

## Site vitrine

Jetons dans `:root` de `site.css` : `--night`, `--steel`, `--blue`, `--cyan`, `--safety`, `--pale`, `--ink`, `--muted`, `--line`.
Police Archivo auto-hébergée. Les statuts de module (`Status.astro`) affichent toujours leur libellé.
Le focus est bleu sur fond clair, blanc sur fond sombre.

## Règles

- La couleur ne porte jamais seule une information.
- Texte ≥ 4,5:1 ; contour de champ et focus ≥ 3:1.
- Un nouvel état utilise une paire de jetons existante. Un nouveau jeton entre dans `:root` et dans le test de contraste.
- Une zone à défilement horizontal doit rester atteignable au clavier (`lib/scrollable.ts`, posé par `Layout`).
- Une mesure absente s'affiche « — », jamais 0.

## Contrôles

- Application : `frontend/src/styles.test.ts` calcule les contrastes des paires **listées** et refuse un jeton non défini.
- Application : `frontend/e2e/responsive.spec.ts` exécute axe (WCAG 2.2 A et AA, aucune règle désactivée) à 360 et 768 px
  sur les écrans parcourus. Le format poste, la connexion et les écrans non parcourus n'y passent pas.
- Site : axe (WCAG 2.2 AA) dans `website/e2e/site.spec.ts`, plus Playwright. Axe ne mesure pas le contraste du focus.

## Limites connues

- Des couleurs restent écrites en dur (graphiques, cartes), hors du test. Écarts détaillés : `qa/DESIGN_SYSTEM_AUDIT_P09A.md`.
- Pas de thème sombre dans l'application.
- Lecture en plein soleil, lecteur d'écran et appareils réels : non testés.
