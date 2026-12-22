# Dossier de livraison du pilote fermé — MineFleet 360 (FINAL99 P13-15)

**État au 22 décembre 2026.** Ce dossier rassemble ce qu'il faut remettre et vérifier avant un pilote fermé. Il
ne crée aucune nouvelle règle : il renvoie aux documents de référence et donne l'état de chaque point, avec sa
preuve. **Il ne vaut ni décision GO, ni conformité, ni engagement contractuel.** Le verdict officiel reste
**NO-GO commercial**, avec un GO conditionnel limité à la préparation d'un pilote fermé
([GO_NO_GO.md](../qa/GO_NO_GO.md)). Le score officiel reste **89/100**.

Légende : **PROUVÉ** = preuve datée existante ; **PARTIEL** = une partie prouvée ; **NON PROUVÉ** = rien de daté ;
**NOT_RUN** = bloqué par un matériel, un accès ou une décision humaine ; **À DÉCIDER** = décision humaine.

## 1. Pièces remises au client pilote

| Pièce | Document | Réconcilié avec la phase 13 |
|---|---|---|
| Guide utilisateur par rôle, avec la liste de ce qui n'est **pas** disponible | [GUIDE_UTILISATEUR.md](GUIDE_UTILISATEUR.md) | oui (22-12) : analyse jour par jour et export, règles de tablette partagée |
| Guide administrateur (société, sites, comptes, MFA, sauvegardes, mises à jour, retour arrière, secrets) | [GUIDE_ADMINISTRATEUR.md](GUIDE_ADMINISTRATEUR.md) | oui (22-12) : SBOM signé et contrôle au déploiement |
| Mise en service et support (étapes, outils, canaux, modèle de SLA **à valider**) | [ONBOARDING_ET_SUPPORT.md](ONBOARDING_ET_SUPPORT.md) | inchangé, toujours exact |
| Protocole de pilote fermé (périmètre, scénarios, données, RACI, critères de succès et d'arrêt, fin de pilote) | [PROTOCOLE_PILOTE.md](../ops/PROTOCOLE_PILOTE.md) | inchangé |
| Critères de sortie avant pilote minier | [CRITERES_GO_PILOTE.md](../CRITERES_GO_PILOTE.md) | inchangé |
| Saisies hors ligne : garanties et limites | [OFFLINE_FIELD_ACCEPTANCE.md](../OFFLINE_FIELD_ACCEPTANCE.md) | profil terrain limité à 7 jours (#1120) |

Une seule liste des fonctionnalités indisponibles fait foi : celle du guide utilisateur (« Ce qui n'est pas
disponible »). Elle doit être lue au client **avant** toute démonstration. Résumé : pas d'IA activée, pas de
distance routière ni d'ETA, pas de marge par contrat validée, pas de maintenance prédictive, aucun traceur GPS ni
capteur de pneu qualifié, pas de détection de trajets inhabituels, pas de suivi GPS en arrière-plan sur téléphone,
pas d'encaissement, seuils GPS non qualifiés.

## 2. Conditions préalables du protocole (§2) : état au 22-12

| # | Condition | État | Preuve ou cause | Responsable de la levée |
|---|---|---|---|---|
| 1 | Recette isolée, déploiement reproductible | **PARTIEL** | recette `11fff2b4` mise à jour le 19-12 par `staging-release.sh` (audit, plan, sauvegarde, apply, smoke) ([RELEASE_STAGING_2026-12-19_11fff2b4.md](../audit/preuves/staging/RELEASE_STAGING_2026-12-19_11fff2b4.md)). Elle a 2 migrations et ~60 commits de retard sur `main`. Retour arrière jamais exercé en recette. | propriétaire : accord de mise à jour après la démo du 22-12 |
| 2 | Sauvegarde et restauration | **PROUVÉ** (même hôte) / **NOT_RUN** (second hôte) | restauration isolée 23,2 s (16-12) et 26 s (19-12) ; sauvegarde chiffrée hors site chaque nuit ; RPO 24 h ([P13-14](../audit/final99-phase13/P13-14_EXPLOITATION_2026-12-21.md) §3) | propriétaire : second hôte = dépense |
| 3 | Isolation A/B en recette | **PARTIEL** | sonde du 19-12 : 164 lectures croisées, **0 fuite** ; en CI, 13 rôles en accès direct et suite tenant-isolation. Manque la suite croisée avec la **société pilote** réelle. | à rejouer avec la société pilote créée |
| 4 | Juridique Guinée (GPS, salariés, conservation, consentement) | **NOT_RUN** | aucune revue juridique | propriétaire : juriste guinéen |
| 5 | Traceur GPS physique | **NOT_RUN** | aucun boîtier ; adaptateur unique `minefleet-json-v1` | propriétaire et fournisseur ([PROTOCOLE_ESSAI_GPS_PHYSIQUE.md](../qa/PROTOCOLE_ESSAI_GPS_PHYSIQUE.md)) |
| 6 | Android et iPhone réels | **NOT_RUN** | émulation seulement en CI (Pixel 7, iPhone 15) ; essai iPhone du 18-12 non concluant | propriétaire : 2 Android + 1 iPhone ([PROTOCOLE_ESSAI_ANDROID_REEL.md](../qa/PROTOCOLE_ESSAI_ANDROID_REEL.md)) |
| 7 | SLO GPS p95/p99 | **NOT_RUN** | mesure disponible (`/gps/metrics`), aucun banc : hôte partagé saturé en mémoire | propriétaire : hôte de banc ; direction : seuils |
| 8 | Supervision : incident injecté, alerte reçue et acquittée | **NON PROUVÉ** | minuteries de supervision actives sur la recette (P13-14 §3) ; aucun exercice consigné | à exécuter sur la recette, destinataire d'alerte à fournir |

**Prérequis produit (à revérifier le jour J0)** : CI verte sur le commit déployé (9/9 sur `main`),
`alembic upgrade head` rejoué sur une copie, compte `PLATFORM_ADMIN` opérationnel, plan SaaS pilote créé.

## 3. Recette réelle sur deux sociétés fictives : plan

**Préalable** : recette mise à jour vers `main`, avec l'accord du propriétaire. Rien n'est exécuté avant. La
démonstration gelée (`0c144291`) n'est pas utilisée.

| Étape | Société | Sites et rôles | Contrôle attendu |
|---|---|---|---|
| R1 | `fictif-minier` | 2 sites (`MINE-A`, `PORT-B` à fuseau décalé) ; comptes du seed : DIRECTION, OPS_MANAGER, DISPATCHER (site), HR, WORKSHOP_CHIEF, HSE, FINANCE, AUDITOR ; **à créer par TENANT_ADMIN pendant la recette** : DRIVER, MECHANIC, STOREKEEPER, FUEL_MANAGER (site) | chaque rôle se connecte avec MFA, voit ses menus et seulement ses sites ; cockpits = cartes du serveur ; heures affichées dans le fuseau du site |
| R2 | `fictif-transport` | 2 sites (`DEPOT-1`, `ATELIER-2`) ; TENANT_ADMIN, OPS_MANAGER, DISPATCHER | mêmes contrôles ; IoT à activer pour cette société seulement (`minefleet iot-entitlement`), puis vérifier qu'il reste fermé pour `fictif-minier` |
| R3 | croisé | comptes de R1 contre identifiants de R2, et l'inverse | 404 neutre ou 403 sur toute lecture et écriture croisées (`isolation-probe.py`) |
| R4 | `fictif-minier` | DISPATCHER au téléphone | mission, pesée, carburant, panne, incident HSE saisis hors ligne puis synchronisés sans doublon |
| R5 | les deux | FINANCE, OPS_MANAGER | analyse jour par jour : chiffres égaux à l'écran d'origine ; export CSV limité aux sites du compte |
| R6 | recette | exploitation | sauvegarde, restauration isolée, retour arrière applicatif exercé une fois |

Chaque étape produit une preuve datée (capture, sortie de commande, SHA en service) dans
`docs/audit/preuves/staging/`. Un échec est classé P0 à P3, corrigé, puis rejoué.

## 4. Propositions à valider (aucun engagement)

> **PROPOSITIONS À VALIDER par la direction.** Aucun chiffre, prix, délai ni signature n'est fixé ici. Rien de ce
> qui suit ne peut être présenté au client comme une offre.

| Sujet | Ce qui existe | Décision attendue |
|---|---|---|
| SLA | modèle de rubriques ([ONBOARDING_ET_SUPPORT.md §5](ONBOARDING_ET_SUPPORT.md)), objectifs internes RPO 24 h / RTO 4 h (objectifs, pas engagement) | disponibilité visée, horaires de support, délais de prise en charge par gravité, exclusions |
| Tarifs | plans SaaS sans prix ([LIVRAISON_SAAS_PLANS.md](../LIVRAISON_SAAS_PLANS.md)) ; facturation interne sans encaissement | prix par véhicule ou par site, monnaie (GNF ou autre), taxes, durée du pilote, gratuité ou non |
| Contrat pilote | rien | durée, périmètre, données collectées, propriété et restitution des données, suppression en fin de pilote ([PROTOCOLE_PILOTE.md §9](../ops/PROTOCOLE_PILOTE.md)), responsabilités, droit applicable |
| Seuils métier | seuils GPS de travail non qualifiés ; délais hors ligne (24 h carburant, 7 jours autres) | validation par l'exploitation du client |
| Méthode de marge par contrat | moteur présent, aucune méthode active | méthode validée par la direction financière |
| IA | passerelle coupée par défaut | activation, fournisseur, coût et données envoyées |

## 5. Écarts restants avant présentation et pilote

| Écart | Bloque | Action |
|---|---|---|
| Conditions 4 à 7 du §2 | le pilote | actions humaines ou matérielles listées ci-dessus |
| Recette en retard sur `main` | toute preuve REC de la phase 13 | mise à jour avec accord, puis `MF_SIGNED_SBOM=require` |
| Comptes de test sans DRIVER, MECHANIC, STOREKEEPER, FUEL_MANAGER | le contrôle téléphone de ces rôles en CI | ajouter des comptes fictifs au seed (fichier partagé) |
| Supervision jamais éprouvée | condition 8 | exercice d'alerte sur la recette |
| Registre FINAL99 non réconcilié pour la phase 13 | le suivi | fichier réservé au coordinateur (#1110) |

## 6. Décisions humaines à consigner

Chaque décision est notée ici avec la date, le nom de la personne qui décide et la référence du document signé
hors application. Aucune n'est prise à ce jour.

| Décision | Qui | Date | Référence |
|---|---|---|---|
| Avis juridique GPS, salariés, conservation | — | — | — |
| Déclenchement de la purge de fin de pilote | — | — | — |
| Client et site pilote, volumétrie | — | — | — |
| Matériel (traceur, téléphones) | — | — | — |
| Règles financières (tarifs, marge) | — | — | — |
| SLA et contrat | — | — | — |
| Audit de sécurité externe | — | — | — |
| GO pilote | — | — | — |
