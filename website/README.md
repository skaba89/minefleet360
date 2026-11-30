# Site vitrine MineFleet360

Site statique français/anglais. Décisions : `docs/adr/ADR-006-site-vitrine.md`. Node 22.23 ou plus.

```bash
npm ci
npm run dev
npm run check && npm run build && npm test   # npm test lit dist/
npm run e2e                                  # parcours et accessibilité (axe)
npm run check:publication                    # échoue tant que les décisions humaines manquent
```

| Contenu | Fichier (`src/content/`) |
|---|---|
| Modules, statut, preuves, limites | `modules.json` |
| Secteurs, offres, équipements | `sectors.json`, `offers.json`, `equipment.json` |
| Articles, questions fréquentes | `articles.json`, `faq.json` |
| Coordonnées, immatriculation, accord juridique | `site.json` |

Variables de build : `PUBLIC_SITE_INDEXABLE`, `PUBLIC_LEADS_ENABLED` (`true` pour activer), `SITE_URL`.
Avec l'une des deux premières, la construction de l'image exécute la barrière de publication.

## Mesures du 1er décembre 2026

Lighthouse 12.8.2, Chrome headless, profil mobile simulé par défaut, image Docker locale servie par Caddy :
accueil, offres et gestion du carburant à 100 en performance, accessibilité et bonnes pratiques ;
LCP 1,4 à 1,5 s, CLS 0,001. SEO 69 : seul `is-crawlable` échoue, à cause du `noindex` volontaire.
Mesure locale : elle ne vaut pas pour le VPS. L'INP se mesure en conditions réelles et n'est pas mesuré.
