# P13-12 — Matrice écrans × rôles × formats : constat du 22-12-2026

Matrice détaillée, régénérable : `docs/qa/MATRICE_ECRANS_ROLES_FORMATS.md`
(`python scripts/generate_screen_coverage_matrix.py`, `--check` pour savoir si elle est périmée).
Elle ne compte que les specs que la CI exécute réellement.

## Ce qui est prouvé (CI, données fictives)

- **63 écrans sur 63** sont ouverts par au moins un test exécuté : la galerie, ou un parcours fonctionnel.
- **Galerie** : 5 formats (390, 768, 1024, 1440, 1920 px), avec axe WCAG 2.2 A/AA, contrôle de débordement et
  d'erreurs de console ; sous-ensemble en thème sombre.
- **Accès direct par URL** : 13 rôles, plus PLATFORM_ADMIN sur ses pages. Jamais « Page introuvable. » ni
  « Erreur inattendue. ».
- **Cockpits** : 7 rôles affichent exactement les cartes calculées par le serveur ; HR et TENANT_ADMIN sont
  refusés sans lecture (#1124).
- **Parcours terrain hors ligne** : bureau, Android et iPhone émulés.

## Écarts trouvés et traités

| Écart | Traitement |
|---|---|
| `objectifs-sites.spec.ts` (lot 17) jamais exécuté en CI | ajouté aux tests métier (#1125) |
| `iot-history.spec.ts` jamais exécuté, et ne pouvait pas passer (mauvais espace de travail) | corrigé et ajouté à l'étape IoT (#1125) |
| Contrôle téléphone/tablette (360/768, cibles tactiles, axe) limité à 4 rôles, sans direction ni rôle de terrain | ajout de DIRECTION, DISPATCHER (site), et de 13 écrans vus jusqu'ici par la galerie seule (cette PR) |

## Écarts restants (non traités ici)

| Écart | Raison / action |
|---|---|
| Pages publiques et plateforme sans contrôle 360 dédié | vues à 390 px par la galerie ; la connexion a sa capture mobile (browser-smoke). Risque faible. |
| `/mon-suivi` (conducteur) sans contrôle téléphone | le seed de test ne crée pas de compte DRIVER ; seuls les comptes de démo en ont (accès direct). À traiter avec un compte DRIVER fictif dans le seed (fichier de seed partagé). |
| DRIVER, MECHANIC, STOREKEEPER, FUEL_MANAGER : vus seulement par l'accès direct (démo) | même cause : absents du seed de test. |
| `/atelier/:workOrderId` et `/missions/:missionId` au téléphone | vues par la galerie (5 formats). Pas de contrôle 360 dédié : la liste `/atelier` peut d'abord pointer vers `/atelier/fiabilite`, et la liste des missions dépend de missions créées par d'autres tests (essai CI du 22-12 : liste vide, donc test sensible à l'ordre, retiré). |
| `premium-login*.spec.ts` hors CI | doublons plus anciens de `e2e-smoke/premium-login-capture.spec.ts`, qui est exécuté. À supprimer par le coordinateur. |
| Usage au doigt sur vrai téléphone | **action propriétaire** (audit P13) : l'émulation ne le remplace pas. |

Aucune note de score n'est modifiée par ce constat : 89/100 reste officiel et le NO-GO commercial demeure.
