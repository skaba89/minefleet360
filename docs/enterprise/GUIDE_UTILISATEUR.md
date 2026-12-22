# Guide utilisateur par rôle — MineFleet 360

Rédigé le 19 décembre 2026 (lot FINAL99 P12-20), sur la base `main@02f6dbc8`. Le guide décrit ce que le code
permet aujourd'hui. **Il ne prouve pas que le produit fonctionne sur le terrain** : le verdict reste « NO-GO
commercial, GO conditionnel pour préparer un pilote fermé »
([GO_NO_GO.md](../qa/GO_NO_GO.md), [qualification P9-30](../audit/QUALIFICATION_FINAL99_P9-30_2026-12-18.md)).

## Comment lire ce guide

- **Source des droits.** Les écrans cités pour chaque rôle viennent de la matrice générée
  [ROLE_PAGE_ACTION_MATRIX.md](../qa/ROLE_PAGE_ACTION_MATRIX.md). Elle est produite à partir de
  `backend/app/authz/authz_matrix.yaml`, `frontend/src/App.tsx` et du menu. Elle indique ce que le code
  *autorise*, pas ce qui a été *validé* par des utilisateurs réels. En cas d'écart, la matrice générée fait foi.
- **Portée.** Un rôle est attribué pour toute la société (portée `TENANT`) ou pour un seul site (portée `SITE`).
  Avec une portée site, l'utilisateur ne voit que les données de ce site. Une ressource hors de sa portée est
  traitée comme inexistante (404). Une action sans la permission requise est refusée (403). Voir
  [MATRICE_RBAC.md §1.1](../MATRICE_RBAC.md) et la section 1 de la matrice générée.
- **Pages ouvertes à tous les comptes.** Accueil (`/`), « Mon compte · sécurité » (`/mon-compte/securite`,
  double authentification), « Mes sessions » (`/mon-compte/sessions`) et déconnexion
  ([ROLE_PAGE_ACTION_MATRIX.md §2](../qa/ROLE_PAGE_ACTION_MATRIX.md)).
- **Double authentification obligatoire** pour `PLATFORM_ADMIN`, `TENANT_ADMIN`, `DIRECTION`, `OPS_MANAGER`,
  `HR` et `FINANCE` (valeur par défaut `mfa_required_roles` dans `backend/app/core/config.py`). Sans second
  facteur, ces comptes n'accèdent qu'à leur propre compte jusqu'à l'enrôlement (`MF_MFA_ENFORCEMENT=enroll`,
  [DEPLOIEMENT_OVH.md §5](../DEPLOIEMENT_OVH.md)).

## Correspondance entre fonctions et rôles du produit

Le produit compte 14 rôles techniques ([ROLE_PAGE_ACTION_MATRIX.md §1](../qa/ROLE_PAGE_ACTION_MATRIX.md)). Il
n'y a pas de rôle « responsable flotte » ni « directeur d'exploitation » sous ce nom : le tableau ci-dessous est
une **proposition de correspondance** à confirmer avec chaque client.

| Fonction dans l'entreprise | Rôle(s) MineFleet proposé(s) | Portée possible |
|---|---|---|
| Direction générale | `DIRECTION` | société |
| Directeur d'exploitation | `OPS_MANAGER` | société ou site |
| Responsable flotte | `OPS_MANAGER` (portée site) ; `FUEL_MANAGER` pour le carburant | société ou site |
| Atelier et maintenance | `WORKSHOP_CHIEF`, `MECHANIC`, `STOREKEEPER` (magasin de pièces) | société ou site |
| Dispatching | `DISPATCHER` | site uniquement |
| Conducteur | `DRIVER` | site uniquement |
| HSE | `HSE` | société ou site |
| Finance | `FINANCE` | société ou site |
| Auditeur | `AUDITOR` (lecture seule, rôle optionnel) | société |
| Administrateur de la société | `TENANT_ADMIN` ; `HR` pour les conducteurs et leurs permis | société (HR : société ou site) |
| Exploitant de la plateforme | `PLATFORM_ADMIN` (aucun accès aux données métier) | plateforme |

## Ce qui n'est pas disponible (à dire avant toute démonstration)

| Sujet | État réel | Source |
|---|---|---|
| Intelligence artificielle | **Non activée.** La passerelle IA est coupée par défaut (`MF_AI_GATEWAY_ENABLED=false`) et aucun échange réel n'a eu lieu. Le « copilote » est un socle déterministe en lecture seule, sans écran livré : ce n'est pas de l'IA. | [AI_GATEWAY.md](../AI_GATEWAY.md), [AI_COPILOT.md](../AI_COPILOT.md) |
| Distance routière et heure d'arrivée estimée (ETA) | **Absentes, volontairement** : aucune cartographie des pistes en vigueur. La distance affichée est une distance mesurée entre positions GPS, qui sous-estime le parcours réel. | [LIVRAISON_GPS_AVANCE.md](../LIVRAISON_GPS_AVANCE.md) (tableau des capacités, P12-14) |
| Rentabilité ou marge par contrat | **Non validée.** Le moteur de répartition existe, mais aucune méthode n'est activée. Le copilote répond « méthode non validée », sans chiffre. | [REPARTITION_COUTS_CONTRATS.md](../REPARTITION_COUTS_CONTRATS.md), [AI_COPILOT.md §3](../AI_COPILOT.md) |
| Maintenance prédictive | **Non réalisée** : aucun modèle entraîné, aucune donnée étiquetée. | [C1_PREDICTIVE_DATA_READINESS.md](../ops/C1_PREDICTIVE_DATA_READINESS.md) |
| Traceurs GPS et capteurs de pneus | **Aucun modèle qualifié.** Un seul format d'entrée (`minefleet-json-v1`), non certifié matériellement. | [GPS_FOURNISSEUR_CAHIER.md](../GPS_FOURNISSEUR_CAHIER.md), [P09_DEVICE_ACCEPTANCE.md](../ops/P09_DEVICE_ACCEPTANCE.md) |
| Trajets inhabituels et écarts de parcours | Non réalisés : aucune référence de parcours exploitable. | [LIVRAISON_GPS_AVANCE.md, P9-15](../LIVRAISON_GPS_AVANCE.md) |
| Suivi GPS en arrière-plan sur téléphone | Non promis : le partage depuis le navigateur n'est pas un suivi continu. Les interruptions sont affichées telles quelles. | [LIVRAISON_GPS_AVANCE.md](../LIVRAISON_GPS_AVANCE.md), [OFFLINE_FIELD_ACCEPTANCE.md](../OFFLINE_FIELD_ACCEPTANCE.md) |
| Encaissement et moyens de paiement | Aucun : la facturation interne ne fait pas d'encaissement. | [PROTOCOLE_PILOTE.md §1](../ops/PROTOCOLE_PILOTE.md) |
| Seuils métier GPS (arrêt, trou de réception, vitesse, précision) | Valeurs de travail **NON QUALIFIÉES**, à valider par l'exploitation. | [LIVRAISON_GPS_AVANCE.md](../LIVRAISON_GPS_AVANCE.md) |

## Analyse jour par jour et export (phase 13)

Les écrans **Indicateurs** (production, rotations), **Carburant** et **Fiabilité du parc** (maintenance,
disponibilité) proposent un panneau « Afficher l'analyse jour par jour », fermé par défaut. Il lit les mêmes
chiffres que l'écran d'origine (rapprochement prouvé par les tests `test_analytics_api.py` et
`test_mart_rotation.py`), sur une période choisie, avec la provenance et la fraîcheur des données. Les heures sont
affichées dans le fuseau du site. L'export CSV est limité à 5 000 lignes, au périmètre de sites du compte, et
réservé aux rôles qui ont le droit d'export ([#1123](https://github.com/skaba89/minefleet360/pull/1123)).

## Saisies hors ligne : ce qu'elles garantissent réellement

**Saisies concernées** : déclaration d'incident HSE, inspection HSE, relevé de compteur, signalement de panne,
demande de sortie de carburant, ticket de pesée et étapes de mission (fonctions `queue*` de `frontend/src/lib`,
[LIVRAISON_OFFLINE_HSE.md](../LIVRAISON_OFFLINE_HSE.md), [OFFLINE_FIELD_ACCEPTANCE.md, P12-04](../OFFLINE_FIELD_ACCEPTANCE.md)).

**Garanties prouvées par des tests automatisés, en émulation**
([OFFLINE_FIELD_ACCEPTANCE.md](../OFFLINE_FIELD_ACCEPTANCE.md), sections lot 14, lot 15 et P12-04) :

- la saisie est enregistrée sur l'appareil avant l'envoi. Elle est renvoyée avec la même clé d'idempotence : un
  renvoi ne crée pas de doublon ;
- l'état « synchronisée » ne s'affiche qu'après l'accusé de réception du serveur. L'écran « Mes saisies » montre
  les saisies en attente et les saisies refusées, avec le motif du refus ;
- les saisies sont isolées par société et par compte. Sur une tablette partagée, une saisie n'est envoyée que
  sous la session de son auteur, et un autre compte ne voit que leur nombre ;
- le serveur revérifie les droits et la portée de site à chaque envoi. Un refus (403, 409, 422) n'est jamais
  rejoué en boucle ;
- aucune réponse de l'API n'est conservée par le service worker.

**Ce qui n'est PAS garanti**

- **Aucune qualification sur appareil réel.** L'essai iPhone du 18 décembre n'est pas concluant et l'incident
  reste ouvert. Android réel n'a été testé que sur un seul appareil
  ([OFFLINE_FIELD_ACCEPTANCE.md, P11-02 et P12-04](../OFFLINE_FIELD_ACCEPTANCE.md),
  [qualification P9-30 §2](../audit/QUALIFICATION_FINAL99_P9-30_2026-12-18.md)).
- **Pas d'envoi en arrière-plan** : la file part seulement quand une page de l'application est ouverte, avec le
  réseau et la session de l'auteur.
- **Délais de validité côté serveur** : une demande de carburant en attente depuis plus de 24 h est refusée à la
  reprise. Les autres saisies acceptent jusqu'à 7 jours. Ces valeurs de développement ne sont pas validées par le
  métier ([OFFLINE_FIELD_ACCEPTANCE.md, P12-04](../OFFLINE_FIELD_ACCEPTANCE.md)).
- **Purge locale** : à l'expiration de la session, une saisie non enregistrée de plus de 7 jours (selon l'heure de
  l'appareil) est supprimée. Une déconnexion volontaire supprime les saisies de ce compte, après confirmation.
- Android peut effacer le stockage local (stockage plein, application peu utilisée).
- **Tablette partagée (phase 13, 21-12)** : le profil terrain (nom affiché, rôle, site) gardé pour l'usage hors
  ligne expire après **7 jours** ([#1120](https://github.com/skaba89/minefleet360/pull/1120)). Les saisies en
  attente restent sur l'appareil **sans chiffrement applicatif** : la règle de terrain est un appareil verrouillé
  par code, le chiffrement du système activé, aucun compte personnel sur la tablette, et une déconnexion volontaire
  en fin de poste ([revue P13-13](../audit/final99-phase13/P13-13_REVUE_SECURITE_2026-12-21.md)).
- Hors périmètre : modification de stocks quantifiés hors ligne, mutations financières, résolution automatique
  des conflits.

## Parcours par rôle

Chaque parcours liste les menus visibles d'après la matrice générée, puis les tâches principales. Un menu visible
peut répondre par une erreur métier légitime (403/404) selon la portée et les données.

### Direction (`DIRECTION`)

- **Écrans** : tour de contrôle, véhicules, échéances documents, flotte GPS, zones et alertes GPS, conducteurs,
  affectations, missions, atelier, fiabilité du parc, préventif, carburant, équipements IoT, pneus, pièces, HSE et
  inspections, pesées, revue minière, contrats et assurances, coût complet, cockpits, rapports, indicateurs,
  qualité des données, administration (sous-traitants).
- **Tâches principales** : consulter les cockpits et rapports périodiques ([COCKPITS.md](../COCKPITS.md),
  [REPORTS.md](../REPORTS.md)) ; suivre les coûts, les budgets et le chiffre d'affaires par tarif de contrat
  (`finance.revenue.read`) ; publier un rapport de préparation minière (`dispatch.readiness.publish`) ;
  valider les contrats et vérifier leurs justificatifs (`legal.contract.review`) ; fixer les taux de main-d'œuvre,
  les tarifs de contrat et les budgets.
- **Limites** : pas d'historique de trajet GPS (`fleet.gps.history` réservé à `OPS_MANAGER`, `HSE`, `AUDITOR`,
  [LIVRAISON_GPS_AVANCE.md](../LIVRAISON_GPS_AVANCE.md)) ; pas de marge par contrat (voir plus haut).

### Directeur d'exploitation (`OPS_MANAGER`)

- **Écrans** : le rôle le plus large côté métier (113 permissions, 263 routes API,
  [matrice §5](../qa/ROLE_PAGE_ACTION_MATRIX.md)) : tous les menus métier, sauf les checklists HSE ; dans
  l'administration, lieux et matières, et sous-traitants.
- **Tâches principales** : créer et mettre à jour les véhicules ; planifier missions et affectations ; approuver
  et corriger les pesées (`dispatch.weighing.approve`, `dispatch.weighing.correct`) ; décider des ordres de travail
  et du préventif ; gérer le carburant (cuves, sorties, achats, inventaires) ; lier un traceur GPS à un véhicule
  (`fleet.gps.manage`) ; consulter l'historique de trajet, avec une **finalité obligatoire** et une trace dans le
  journal d'audit ([LIVRAISON_GPS_AVANCE.md](../LIVRAISON_GPS_AVANCE.md)) ; lancer les contrôles de qualité
  des données ; fixer les objectifs de site.
- **Limites** : les seuils d'analyse GPS sont des valeurs de travail non qualifiées. Les suggestions de dispatching
  n'utilisent qu'une distance à vol d'oiseau, sans ETA ([LIVRAISON_GPS_AVANCE.md](../LIVRAISON_GPS_AVANCE.md),
  [DISPATCH_STATISTIQUES_ET_RECOMMANDATIONS.md](../DISPATCH_STATISTIQUES_ET_RECOMMANDATIONS.md)).

### Responsable flotte (`OPS_MANAGER` sur un site, `FUEL_MANAGER`)

- **Avec `OPS_MANAGER` en portée site** : mêmes écrans que ci-dessus, limités au site.
- **Avec `FUEL_MANAGER`** : tour de contrôle, véhicules, échéances, flotte GPS, conducteurs, affectations,
  carburant, HSE et inspections, cockpits, rapports. Tâches : réceptions et sorties de carburant, inventaires
  physiques, seuils et alertes de cuve, fournisseurs et commandes, dossiers d'anomalie de pompe
  ([FUEL_INVENTORY.md](../FUEL_INVENTORY.md)).
- **Limite** : la décision d'achat de carburant revient à `FINANCE`, `OPS_MANAGER` ou `TENANT_ADMIN`
  (`fuel.purchase.decide`).

### Atelier et maintenance (`WORKSHOP_CHIEF`, `MECHANIC`, `STOREKEEPER`)

- **`WORKSHOP_CHIEF`** : atelier, fiabilité du parc, préventif, équipements IoT, pneus, pièces, coût complet,
  cockpits, rapports, missions, conducteurs, affectations. Tâches : décider des ordres de travail, affecter les
  mécaniciens, gérer les plans préventifs, réserver et consommer les pièces, monter et démonter les pneus.
- **`MECHANIC`** : atelier, préventif, équipements IoT, pneus, HSE. Tâches : exécuter un ordre de travail
  (avancement, main-d'œuvre), signaler une panne (y compris hors ligne), relever un compteur, inspecter un pneu.
- **`STOREKEEPER`** : pièces, pneus, véhicules. Tâches : réceptions et sorties de pièces valorisées,
  réapprovisionnements, commandes de pièces ([VALORISATION_STOCKS.md](../VALORISATION_STOCKS.md)).
- **Limites** : les mesures de pression et de température des pneus (Smart Wheel) n'ont pas de seuils
  constructeur qualifiés et aucun capteur n'est qualifié ([qualification P9-30 §1](../audit/QUALIFICATION_FINAL99_P9-30_2026-12-18.md),
  [IOT_HTTP_INGESTION.md](../ops/IOT_HTTP_INGESTION.md)). Pas de maintenance prédictive.

### Dispatching (`DISPATCHER`, portée site uniquement)

- **Écrans** : tour de contrôle, véhicules, échéances, flotte GPS (temps réel), zones et alertes GPS, mon
  partage GPS, conducteurs, affectations, missions, atelier, préventif, HSE et inspections, pesées, revue minière,
  cockpits, rapports, indicateurs.
- **Tâches principales** : créer les missions et faire avancer leurs étapes ; saisir les pesées ; gérer les
  affectations véhicule-conducteur ; acquitter les alertes GPS ; changer le statut d'un véhicule ; signaler une
  panne ou un incident HSE.
- **Limites** : pas d'historique de trajet (temps réel seulement) ; pas d'approbation de pesée ; pas d'ETA.

### Conducteur (`DRIVER`, portée site uniquement)

- **Écrans** : « Mon partage GPS » (`/mon-suivi`), HSE et inspections HSE (5 permissions,
  [matrice §5](../qa/ROLE_PAGE_ACTION_MATRIX.md)).
- **Tâches principales** : partager volontairement sa position depuis le navigateur pendant une période, puis
  l'arrêter ; réaliser une inspection HSE, y compris hors ligne.
- **Limites** : le partage n'est pas un suivi en arrière-plan. Le compte doit être lié à une fiche conducteur par
  l'administrateur (`workforce.driver.link_account`). Le consentement des conducteurs et la notice de
  confidentialité restent **à faire valider par un juriste** ([PROTOCOLE_PILOTE.md §5](../ops/PROTOCOLE_PILOTE.md),
  [NOTICE_CONFIDENTIALITE_GPS_BROUILLON.md](../audit/NOTICE_CONFIDENTIALITE_GPS_BROUILLON.md)).

### HSE (`HSE`)

- **Écrans** : tour de contrôle, véhicules, flotte GPS, zones et alertes GPS, conducteurs, affectations,
  missions, atelier, équipements IoT, HSE, inspections, **checklists HSE** (rôle exclusif), pesées, revue minière,
  contrats et assurances, cockpits, rapports, indicateurs, administration (sous-traitants).
- **Tâches principales** : instruire les incidents (transitions, actions correctives), créer les modèles de
  checklist, réaliser des inspections, gérer les zones GPS, approuver ou rejeter un rapport de préparation
  minière, consulter l'historique de trajet avec finalité ([LIVRAISON_HSE1.md](../LIVRAISON_HSE1.md),
  [LIVRAISON_HSE2.md](../LIVRAISON_HSE2.md)).

### Finance (`FINANCE`)

- **Écrans** : tour de contrôle, véhicules, échéances, flotte GPS, missions, fiabilité du parc, carburant, pneus,
  pesées, revue minière, contrats et assurances, coût complet, cockpits, rapports, indicateurs, administration
  (sous-traitants). Abonnement et factures de la société (`billing.subscription.read`, `billing.invoice.read`).
- **Tâches principales** : coût complet par engin ([LIVRAISON_COUT_COMPLET.md](../LIVRAISON_COUT_COMPLET.md)) ;
  budgets et écarts ; tarifs de contrat et chiffre d'affaires calculé ; décision des achats de carburant ; polices
  d'assurance ; exports analytiques ([CONTROLE_GESTION.md](../CONTROLE_GESTION.md)).
- **Limites** : la marge par contrat n'est pas disponible (méthode de répartition à choisir par le contrôle de
  gestion). Le suivi des règlements et l'export PDF des factures sont à arbitrer avec un expert-comptable
  ([GO_NO_GO.md](../qa/GO_NO_GO.md), conditions avant vente).

### Auditeur (`AUDITOR`, lecture seule)

- **Écrans** : presque tous les menus métier en lecture, y compris le journal d'audit et la liste des utilisateurs
  et rôles. Pas de checklists HSE ni de partage GPS.
- **Tâches principales** : relire le journal d'audit, l'historique GPS (avec finalité), la qualité des données et
  les exports. Aucune écriture.

### Administrateur de la société (`TENANT_ADMIN`, et `HR` pour les personnes)

Le parcours détaillé figure dans le [guide administrateur](GUIDE_ADMINISTRATEUR.md). En résumé :

- **`TENANT_ADMIN`** : configure la société (sites, utilisateurs, rôles, documents exigés, lieux et matières,
  équipements IoT, traceurs GPS) et exporte les données de réversibilité (`GET /tenant/export`). Par conception,
  il **ne lit pas les données personnelles des conducteurs** ([MATRICE_RBAC.md §1.1, point 8](../MATRICE_RBAC.md)).
- **`HR`** : gère les conducteurs, leurs permis et habilitations. Il ne gère ni les comptes ni les rôles.

## Aide et références

- Parcours détaillés testés en CI : [RECETTE_TERRAIN_LOTS_RECENTS.md](../qa/RECETTE_TERRAIN_LOTS_RECENTS.md),
  [INDUSTRIAL_ACCEPTANCE_TESTS.md](../qa/INDUSTRIAL_ACCEPTANCE_TESTS.md).
- Démonstration avec des données fictives : [DEMO_USER_GUIDE.md](../DEMO_USER_GUIDE.md).
- Indicateurs et définitions : [INDICATORS.md](../INDICATORS.md), [COCKPITS.md](../COCKPITS.md).
- Suivi GPS : [LIVE_LOCATION_AND_INTERFACE.md](../LIVE_LOCATION_AND_INTERFACE.md),
  [LIVRAISON_GPS_AVANCE.md](../LIVRAISON_GPS_AVANCE.md).
- Support : [ONBOARDING_ET_SUPPORT.md](ONBOARDING_ET_SUPPORT.md).
