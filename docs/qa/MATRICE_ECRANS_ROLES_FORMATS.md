# Matrice de preuve écrans × rôles × formats (FINAL99 P13-12)

Document **généré** par `python scripts/generate_screen_coverage_matrix.py` (`--check` : périmé ou non).
Il ne dit que ce qu'un test **exécuté en CI** prouve ; une spec présente mais absente des workflows ne compte pas.
Les droits par rôle (menus, permissions) sont dans `docs/qa/ROLE_PAGE_ACTION_MATRIX.md`.

## Ce que prouve chaque colonne

- **Galerie** (`ui-gallery.spec.ts`, étape « UI gallery ») : la page s'ouvre aux 5 formats (390, 768, 1024, 1440, 1920 px), sans retour à la connexion, sans page introuvable, avec un titre h1, sans débordement horizontal de la page, sans erreur de console, et passe axe (WCAG 2.2 A/AA, aucune règle désactivée). La colonne donne le rôle utilisé.
- **Sombre** : même contrôle en thème sombre, aux 5 formats.
- **360/768** (`responsive.spec.ts`) : téléphone 360 px et tablette 768 px, aucun débordement, aucun élément interactif hors écran, cibles tactiles ≥ 32 px, axe.
- **URL directe** (`direct-url-access.spec.ts`, job demo-journeys) : pour chaque rôle listé, l'accès direct par l'adresse donne un contenu autorisé ou un refus propre, jamais « Page introuvable. » ni « Erreur inattendue. » (13 rôles + PLATFORM_ADMIN sur ses pages ; format de bureau).
- **Parcours** : specs fonctionnelles exécutées en CI qui ouvrent la page, avec les rôles qu'elles connectent. Les parcours `terrain/…` (`e2e-field`, hors ligne) sont joués en bureau, en Android émulé (Pixel 7) et en iPhone émulé (WebKit, sauf coupures réseau simulées).

Abréviations : PLAT = PLATFORM_ADMIN, ADM = TENANT_ADMIN, DIR = DIRECTION, OPS = OPS_MANAGER, DSP = DISPATCHER, RH = HR, CHF = DRIVER, ATL = WORKSHOP_CHIEF, MEC = MECHANIC, MAG = STOREKEEPER, CAR = FUEL_MANAGER, HSE = HSE, FIN = FINANCE, AUD = AUDITOR, anonyme = PUBLIC.

| Écran | Galerie | Sombre | 360/768 | URL directe | Parcours (spec : rôles) |
|---|---|---|---|---|---|
| `/` | OPS | oui | DIR OPS DSP CHF MEC MAG CAR | 14 rôles | `terrain/hse-offline` : DSP HSE |
| `/connexion` | anonyme | oui | anonyme | — | — |
| `/activation` | anonyme | — | anonyme | — | `saas-lifecycle` : comptes créés par le test |
| `/reinitialisation` | anonyme | — | anonyme | — | — |
| `/mot-de-passe-oublie` | anonyme | oui | anonyme | — | — |
| `/plateforme/societes` | PLAT | — | PLAT | 14 rôles | — |
| `/plateforme/plans` | PLAT | — | PLAT | — | `saas-lifecycle` : comptes créés par le test |
| `/plateforme/abonnements` | PLAT | — | PLAT | — | `saas-lifecycle` : comptes créés par le test |
| `/plateforme/facturation` | PLAT | — | PLAT | — | `saas-lifecycle` : comptes créés par le test |
| `/plateforme/support` | PLAT | — | PLAT | — | `saas-lifecycle` : comptes créés par le test |
| `/abonnement` | ADM | — | — | — | `saas-lifecycle` : comptes créés par le test |
| `/factures` | ADM | — | — | — | `saas-lifecycle` : comptes créés par le test |
| `/demarrage` | ADM | — | — | — | `saas-lifecycle` : comptes créés par le test |
| `/plateforme/nouvelle-societe` | PLAT | — | PLAT | 14 rôles | `platform-tenants` : comptes créés par le test<br>`saas-lifecycle` : comptes créés par le test |
| `/plateforme/etat` | PLAT | — | PLAT | 14 rôles | — |
| `/tour-de-controle` | OPS | oui | OPS MEC MAG CAR | 13 rôles | — |
| `/cockpits` | OPS | oui | DIR OPS DSP CAR | — | `costs-reconciliation` : ADM DIR OPS DSP RH CHF ATL MEC MAG CAR HSE FIN AUD |
| `/rapports` | OPS | oui | DIR OPS CAR | — | — |
| `/copilote` | OPS | oui | OPS CAR | 13 rôles | — |
| `/pilotage-ia` | ADM | oui | ADM | 13 rôles | — |
| `/vehicules` | OPS | oui | OPS MEC MAG CAR | 13 rôles | `terrain/meter-offline` : ADM DSP<br>`atelier` : OPS DSP ATL<br>`pneus` : ATL<br>`saas-lifecycle` : comptes créés par le test<br>`saisie` : ADM RH AUD<br>`vehicule-documents` : ADM OPS DSP |
| `/flotte-gps` | OPS | oui | OPS MEC MAG CAR | 13 rôles | — |
| `/flotte-gps/zones` | OPS | oui | OPS | 13 rôles | `gps-zones-policy` : OPS DSP |
| `/flotte-gps/alertes` | OPS | — | OPS | 13 rôles | `gps-alerts` : OPS DSP<br>`gps-zones-policy` : OPS DSP |
| `/mon-suivi` | OPS | — | CHF | 13 rôles | — |
| `/vehicules/echeances` | OPS | — | OPS MEC MAG CAR | 13 rôles | `vehicule-documents` : ADM OPS DSP |
| `/vehicules/:vehicleId` | OPS | oui | OPS | — | `terrain/meter-offline` : ADM DSP<br>`atelier` : OPS DSP ATL<br>`pneus` : ATL<br>`vehicule-documents` : ADM OPS DSP |
| `/conducteurs` | OPS | — | OPS CAR | 13 rôles | `saisie` : ADM RH AUD |
| `/conducteurs/:driverId` | OPS | — | OPS | — | — |
| `/affectations` | OPS | — | OPS DSP CAR | 13 rôles | `affectations` : OPS DSP |
| `/missions` | OPS | oui | OPS DSP | 13 rôles | `terrain/mission-offline` : ADM OPS DSP<br>`missions` : ADM OPS DSP AUD<br>`pesees` : ADM OPS DSP RH |
| `/missions/:missionId` | OPS | — | OPS | — | `terrain/mission-offline` : ADM OPS DSP<br>`pesees` : ADM OPS DSP RH |
| `/atelier` | OPS | oui | OPS DSP MEC | 13 rôles | `terrain/breakdown-offline` : ADM OPS DSP |
| `/maintenance` | OPS | — | OPS MEC | 13 rôles | `preventive` : OPS DSP ATL |
| `/carburant` | OPS | oui | OPS DSP CAR | 13 rôles | `carburant` : ADM OPS DSP RH |
| `/pieces` | OPS | — | OPS MAG | 13 rôles | `parts-purchase-orders` : OPS DSP ATL<br>`parts-replenishment` : OPS DSP ATL |
| `/juridique` | ADM | — | ADM | 13 rôles | `costs-reconciliation` : ADM DIR OPS DSP RH CHF ATL MEC MAG CAR HSE FIN AUD<br>`insurance-policies` : DSP FIN AUD<br>`legal-contracts` : ADM DSP<br>`legal-document-cycle` : ADM DIR DSP |
| `/atelier/fiabilite` | OPS | — | OPS | 13 rôles | `reliability` : OPS DSP ATL |
| `/atelier/:workOrderId` | OPS | oui | OPS | — | — |
| `/hse` | OPS | oui | OPS DSP CHF MEC CAR HSE | 13 rôles | `terrain/hse-offline` : DSP HSE<br>`hse-corrective-actions` : DSP ATL HSE |
| `/hse/inspections` | OPS | — | OPS CHF MEC CAR HSE | 13 rôles | `hse-inspections` : DSP HSE |
| `/hse/inspections/:inspectionId` | OPS | — | HSE | — | — |
| `/hse/checklists` | HSE | — | HSE | 13 rôles | — |
| `/hse/:incidentId` | OPS | — | OPS | — | `hse-corrective-actions` : DSP ATL HSE |
| `/iot` | OPS | oui | OPS MEC | — | `iot-anomaly-journey` : ADM ATL<br>`iot-history` : ADM |
| `/pneus` | OPS | — | OPS MEC MAG | 13 rôles | `pneus` : ATL |
| `/pneus/:tyreId` | OPS | — | OPS | — | — |
| `/couts` | FIN | — | DIR OPS FIN | 13 rôles | `costs-reconciliation` : ADM DIR OPS DSP RH CHF ATL MEC MAG CAR HSE FIN AUD |
| `/pesees` | OPS | — | OPS | 13 rôles | `pesees-actions` : ADM OPS DSP |
| `/mine` | OPS | — | OPS | — | — |
| `/indicateurs` | OPS | oui | DIR OPS | 13 rôles | — |
| `/qualite-donnees` | OPS | oui | OPS | 13 rôles | — |
| `/objectifs-sites` | OPS | — | OPS | — | — |
| `/mes-saisies` | OPS | — | OPS DSP CHF MEC CAR | — | `terrain/mission-offline` : ADM OPS DSP<br>`terrain/shared-device-offline` : DSP HSE |
| `/mon-compte/securite` | OPS | — | OPS | 13 rôles | — |
| `/mon-compte/sessions` | OPS | — | ADM OPS | 13 rôles | — |
| `/administration` | ADM | — | ADM | 13 rôles | `administration` : ADM DSP AUD |
| `/administration/sites` | ADM | — | ADM | 13 rôles | `admin-tabs` : ADM<br>`administration` : ADM DSP AUD<br>`saas-lifecycle` : comptes créés par le test |
| `/administration/utilisateurs` | ADM | oui | ADM | 13 rôles | `saas-lifecycle` : comptes créés par le test |
| `/administration/journal` | ADM | — | ADM | 13 rôles | — |
| `/administration/lieux-matieres` | ADM | — | ADM | 13 rôles | `missions` : ADM OPS DSP AUD |
| `/administration/documents-exiges` | ADM | — | ADM | 13 rôles | `vehicule-documents` : ADM OPS DSP |
| `/administration/sous-traitants` | ADM | — | ADM | 13 rôles | — |

## Écrans sans capture ni parcours

Aucun.

## Specs présentes mais non exécutées en CI

- `e2e/premium-login-responsive.spec.ts`
- `e2e/premium-login.spec.ts`

## Limites

- Les rôles d'un parcours sont lus dans le texte de la spec (`account("…")`, `demo("…")`, boucles de rôles) : une spec qui connecte plusieurs rôles les liste tous pour chacune de ses pages.
- Un chemin construit dynamiquement autrement que par `goto(`/préfixe/${…}`)` n'est pas vu ; un clic de menu non plus. La colonne peut donc sous-estimer, jamais surestimer.
- La galerie et 360/768 ne prouvent que le rendu et l'accessibilité automatique, pas l'usage au doigt sur un vrai téléphone (action du propriétaire, voir l'audit P13).
