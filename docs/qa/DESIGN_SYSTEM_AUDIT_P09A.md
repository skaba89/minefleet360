# Audit du design system (P09-A)

Relevé du 13 décembre 2026 sur `1a3f0a34`, application `frontend/` seulement. Sources : lecture de
`frontend/src/styles.css` et des écrans, captures de la galerie CI de `main`. Règles de référence :
`docs/DESIGN_SYSTEM.md`. « Corrigé » = corrigé par la PR P09-B ; le reste est constaté, pas traité.

## Synthèse

| Domaine | Constat mesuré | État |
|---|---|---|
| Typographie | pile `Inter, system-ui…` sans fichier de police embarqué : le rendu dépend du poste. 34 tailles distinctes dans `styles.css` | constaté |
| Couleurs | plus de 85 valeurs hexadécimales distinctes dans `styles.css`, hors jetons pour la plupart | 4 valeurs répétées passées en jetons |
| Espacements | 37 valeurs `rem` distinctes (marges, espacements), pas d'échelle | constaté |
| Rayons | 13 valeurs distinctes (`5px`, `6px`, `7px`, `8px`, `--enterprise-radius`…) | constaté |
| Emojis | un seul écran : `✓` et `…` dans `TenantOnboardingPage` | corrigé |

## Écarts par composant

| Composant | Fichier | Écart | État |
|---|---|---|---|
| Onglets | `styles.css` (`.tabs`), `AdminPages.tsx` | défilement horizontal sans indice : « Journal d'audit » coupé à 768 px, trois onglets hors écran à 390 px | corrigé, testé |
| Onglets | `LegalRegistriesPage.tsx` | Contrats / Assurances sans aucune marque visuelle du choix actif (seul `aria-pressed`) | corrigé (`.tabs`) |
| Onglets | `PartsPage.tsx` | vues du magasin habillées en cadre de filtres et boutons principaux | corrigé (`.tabs`) |
| Boutons | `AdminPages.tsx`, `PartsPage.tsx`, `IoTRegistryPage.tsx` | bouton collé au tableau, à la carte ou au cadre voisin | corrigé (feuille de style) |
| Titres | fiches véhicule, conducteur, mission, incident, inspection, pneu, ordre de travail | aucun `h1` pendant le chargement ni en cas d'erreur | corrigé |
| États vides | `common.tsx` (`DataState`) | simple texte gris, collé sous les filtres, confondu avec une aide | corrigé (`.empty-state`) |
| États vides | `ContractRevenue.tsx` | tableau réduit à son en-tête | corrigé |
| États vides | `TenantSubscriptionPage.tsx` | société sans abonnement : « Élément introuvable ou hors de votre périmètre » | corrigé |
| États vides | `GpsHistory.tsx`, `MiningReadinessPage.tsx`, `HsePages.tsx` (photos) | courts textes écrits à la main dans une fiche | constaté |
| Fiches | `TenantSubscriptionPage.tsx` | `dl` en carte, une seule colonne, au lieu de la grille `.facts` | corrigé |
| Erreurs | `TenantSubscriptionPage`, `ContractDocumentsPanel`, `PreventiveCompletionPanel`, `OfflineWorkOrderDrafts`, `FleetDashboard` | `role="alert"` sans style d'erreur | corrigé, testé |
| Erreurs | `IoTRegistryPage.tsx` | même écart (historique, observations, décisions) | **restant** : fichier réservé à P01/P04 |
| Chargement | `TodoPanel`, `VehicleGpsPanel`, `Evidence` | texte seul au lieu de `DataState` | constaté |
| Classes | `sr-only` et `table-wrap` (`SessionsPage`), `inline-form` (`GpsAlertsPage`, `GeofenceDrawMap`), `container` (`HseOffline`) | classes jamais définies : légende censée être masquée affichée, formulaires et page hors ligne sans mise en page | corrigé, testé |
| Tableaux | `styles.css` | ≤ 700 px : fond transparent, seule la première colonne blanche | corrigé |
| Tableaux | `styles.css` | ≤ 1180 px : l'en-tête ne remplit pas la largeur si le contenu est court (`display:block`) | constaté |
| Tableaux | `FuelPage` (64), `PartsPage` (29), `LegalRegistriesPage` (18), autres (22) | `<th>` sans `scope` ; axe ne le signale pas | constaté |
| Formulaires | `PartsPage`, `LegalRegistriesPage`, `VehiclePreventivePlans`, `VehiclePreventiveStatus`, `PreventiveCompletionPanel`, `ContractDocumentsPanel` | 12 formulaires sans `ActionForm` ni classe de mise en page | constaté |
| Icônes | `Layout.tsx` | calendrier par défaut pour IoT, contrats, factures, abonnement, démarrage | corrigé (4 tracés dans `Icon.tsx`) |
| Accueil | `HomePage.tsx` | tuile « Équipements IoT » collée au titre, au-dessus du `h1`, et redondante avec la carte du tableau de bord | marge corrigée, redondance constatée |
| En-tête mobile | `Layout.tsx`, `styles.css` | 190 à 210 px de bandeau avant le contenu à 390 et 768 px | constaté |

## Garde-fous ajoutés

- `frontend/src/styles.test.ts` : classe utilisée mais absente de la feuille, message `role="alert"` sans style,
  emoji ou pictogramme Unicode dans un écran.
- `frontend/e2e/admin-tabs.spec.ts` : onglets entiers, clavier et focus à 390, 768 et 1440 px, y compris avec
  l'espacement de texte de WCAG 1.4.12 (le résultat ne dépend pas de la police du poste).

## Suites proposées (P09-C)

1. Échelle de tailles, d'espacements et de rayons en jetons, migrée écran par écran avec la galerie comme témoin.
2. Passage des 12 formulaires à `ActionForm` et ajout de `scope` aux en-têtes de tableau.
3. Bandeau mobile compact.
