# Scénarios de démonstration

Chaque scénario indique les données initiales (créées par `minefleet demo seed --profile small`), les actions à
exécuter à l'écran et le résultat attendu. Comptes : fichier d'identifiants produit par `seed` ou
`reset-credentials` (voir DEMO_USER_GUIDE.md). Société par défaut : `demo-bauxite`.

Les scénarios marqués « à venir » dépendent de données non générées dans ce lot.

| # | Scénario | Compte | Données initiales | Actions | Résultat attendu |
|---|---|---|---|---|---|
| S0 | Activité du jour | dispatcher.boke-mine | missions du jour J | Missions (« En cours seulement ») | Engins en chargement, route chargée, déchargement ; une mission planifiée |
| S1 | Consulter le parc | ops-manager | 12 engins `DEMO-*` | Parc → filtrer « Immobilisé » | Un tombereau immobilisé par la panne ouverte du dernier jour |
| S2 | Affecter un conducteur | dispatcher.boke-mine | conducteur au permis expiré | Affectations → nouvelle affectation avec ce conducteur | Refus motivé `DRIVER_LICENSE_EXPIRED` |
| S3 | Suivre une mission et ses rotations | dispatcher.boke-mine | missions des 14 derniers jours | Missions → ouvrir une mission terminée | Chronologie départ / chargement / déchargement, 2 à 4 rotations pesées |
| S4 | Mission bloquée | dispatcher.boffa-port | mission suspendue `ROAD_BLOCKED` de DEMO-CAM-002 (dernier jour, site de Boffa) | Reprendre la mission | Passage SUSPENDED → reprise de l'état antérieur, événement tracé |
| S5 | Pesée en mode dégradé | ops-manager | pesée manuelle `WEIGHBRIDGE_DOWN` en attente | Pesées → approuver | Le tonnage passe de « en attente » à « mesuré » dans les indicateurs |
| S6 | Indicateurs de production | direction | ≈550 pesées | Indicateurs, période 7 jours | Tonnage mesuré identique à `demo verify` |
| S7 | Ravitaillement carburant | fuel-manager.boke-mine puis ops-manager | cuve `CUVE-GO-1` | Demander une distribution, l'approuver avec l'autre compte | Solde de cuve diminué ; le demandeur ne peut pas approuver sa propre demande |
| S8 | Panne et ordre de travail | workshop-chief, mechanic.boffa-port | OT ouvert sur DEMO-CAM-006, immobilisé (site de Boffa) | Approuver, assigner, démarrer, saisir le temps, soumettre, contrôle qualité | OT clôturé, engin remis en service, coût main-d'œuvre visible |
| S9 | Incident HSE et action corrective | dispatcher.boke-mine puis hse | l'incident critique du jeu est déclaré par le compte HSE, qui ne peut donc pas le clore | Déclarer un incident (dispatcher), ouvrir l'enquête, ajouter une action, la réaliser (ops-manager), la vérifier, clore | Clôture impossible tant que l'action n'est pas vérifiée (`HSE_ACTIONS_PENDING`) |
| S10 | Rôles et permissions | driver.boke-mine | — | Tenter d'ouvrir le parc | Accès refusé (403) |
| S11 | Isolation entre sociétés | ops-manager de demo-bauxite | — | Se connecter sur l'espace `demo-tlm` | Connexion refusée |
| S12 | Coût complet par engin | finance | carburant acheté sur commande, pièces, main-d'œuvre, pneus | Coût complet, 30 jours | Carburant « Estimé » sur chaque camion ; pièces et main-d'œuvre sur l'engin réparé ; pneus « Données insuffisantes » (reprise d'inventaire sans prix), sauf l'engin au pneu neuf acheté (voir le constat de méthode, DEMO_DATA_ARCHITECTURE §7) ; coûts par km, heure, tonne |
| S19 | Revenus et marges | finance | un contrat fictif par site, tarif à la tonne | Coût complet, bas de page | Revenu = tonnes pesées × tarif ; marge « maximum » (coût des pneus incomplet) ; à Boffa, revenu « partiel » tant que la pesée manuelle n'est pas approuvée |
| S15 | Achat de carburant | fuel-manager.boke-mine puis finance | fournisseur fictif | Créer un bon de commande, l'approuver (finance), réceptionner | Stock de cuve augmenté ; le prix alimente le coût carburant estimé |
| S16 | Pneus | workshop-chief, mechanic.boke-mine | 6 pneus par camion, un pneu réformé | Pneus → filtrer « Mis au rebut » ; inspecter un pneu monté | Historique de pose/dépose ; usure et pression enregistrées |
| S17 | Inspection avant poste non conforme | dispatcher.boke-mine | checklist « avant poste » ; inspection freins non conforme (jour 5) | HSE → Inspections → filtrer « Non conforme » | Point critique en défaut, engin désigné |
| S13 | Géolocalisation et zones | auditor (ou ops-manager) | traceurs, zones, positions des rotations | Véhicules → DEMO-CAM-002 → Historique de trajet, finalité « Analyse d'exploitation », veille | Tracé, distance, entrée/sortie de l'aire de chargement puis entrée en aire de déchargement et arrêt du signal (mission bloquée) ; consultation journalisée |
| S18 | Flotte en mouvement | auditor | `demo live-feed` lancé ; balise `DEMO-BAL-…` à l'arrêt au parc pour chaque engin sans mission | Flotte GPS | Camions « En mouvement » (≈ 31 km/h chargés, ≈ 36 km/h à vide) ou « À l'arrêt » sur les aires ; pelles, chargeuses, bouteurs, citernes, bus et véhicules légers à l'arrêt au parc, chacun avec sa silhouette ; engin immobilisé sans signal ; mention « émetteur simulé » |
| S20 | Excès de vitesse | ops-manager (ou auditor) | limite fictive de 40 km/h posée sur chaque site ; `demo live-feed` lancé : un camion sur trois rentre à vide à ≈ 48 km/h pendant 9 min par cycle de 40 min (deux engins sur trois en mouvement à tout instant) | Alertes GPS, filtre « Excès de vitesse » | Alerte ouverte avec vitesse maximale et limite, refermée quand le camion repasse sous la limite ; aucune alerte dans l'historique chargé ; aucune décision automatique (pas de sanction, pas d'immobilisation) |
| S21 | Temps de rotation | ops-manager | rotations pesées des 14 derniers jours | Indicateurs, section « Temps de rotation par trajet » | Durée habituelle (médiane) par trajet et nombre de rotations inhabituelles |
| S22 | Contrat fictif | direction | un contrat fictif par site, « approbation simulée » | Contrats & assurances | Contrat `DEMO-CT-…` « APPROVED », titre « contrat fictif, approbation simulée », aucun justificatif déposé (aucune analyse prétendue) |
| S23 | Tour de contrôle | ops-manager | `demo live-feed` lancé | Tour de contrôle | L'excès de vitesse en cours apparaît (source GPS, engin désigné) ; il en sort une fois pris en compte |
| S14 | Hors ligne, préventif | — | à venir | — | — |

État de vérification :

- **Automatisés dans le navigateur** (`frontend/e2e-demo/parcours-demo.spec.ts`, job CI `demo-journeys` sur le
  profil `qa`) : tableau de bord et point critique (S0/S9), missions en cours et détail d'une mission terminée
  avec pesées valides (S0, S3), indicateurs et coût complet en GNF (S6, S12), trajet GPS avec entrée en aire de
  chargement (S13), panne ouverte à l'atelier (S1/S8), incident critique et inspection non conforme (S9, S17),
  conducteur sans accès au parc (S10), refus inter-sociétés (S11) ;
- **Saisies automatisées dans le navigateur** (`frontend/e2e-demo/saisies-demo.spec.ts`, même job, après les parcours
  en lecture seule) : mission suspendue reprise (S4), pesée dégradée approuvée par le responsable des opérations
  après enrôlement de la double authentification (S5), panne jusqu'à la remise en service sans auto-validation (S8),
  refus du permis expiré sur un camion (S2), carburant à quatre yeux (S7), incident HSE jusqu'à la clôture avec refus
  `HSE_ACTIONS_PENDING` tant que l'action n'est pas vérifiée (S9) ;
- vérifiés par `demo verify` et `tests/test_demo_seed.py` : S7 (quatre yeux), S9 (`HSE_ACTIONS_PENDING`), S10, S11 ;
- S18, S20, S22, S23 : vérifiés le 15 décembre 2026 par `tests/test_demo_seed.py` (API réelle, profil `qa`) :
  vitesses de piste, limite posée sur les seuls sites DEMO, ouverture, présence dans la tour de contrôle, fermeture,
  prise en compte et historique de l'alerte, aucune action automatique, historique chargé sans excès ; approbation
  simulée impossible pour une société réelle, en production et pour l'auteur du brouillon. Écrans capturés à 390,
  768 et 1440 px par `frontend/e2e-demo/demo-gallery.spec.ts` (voir `docs/qa/UI_GALLERY.md`, dont l'écart
  d'accessibilité des marqueurs superposés sur la flotte GPS) ;
- S2, S4, S5, S7, S8, S9, S15, S16 : saisies rejouées dans un navigateur le 14 décembre 2026 sur une instance
  DEMO (société `demo-or-hg`, version `86301f86`) ; répétition ponctuelle, hors CI (les parcours de la CI
  restent en lecture seule).
