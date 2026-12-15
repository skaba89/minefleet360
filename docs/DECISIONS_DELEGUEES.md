# Décisions prises par délégation (2 novembre 2026)

Le propriétaire a délégué les arbitrages en attente (« je te laisse faire en respectant l'ordre de priorité »).
Chaque décision retient l'option la plus prudente, est réversible et est livrée dans une PR distincte pour revue.

| Réf. | Sujet | Décision | Pourquoi | Livraison |
|---|---|---|---|---|
| D-DEL-01 | Notifications (MATRICE_RBAC §6 point 3) | Récapitulatif HSE **quotidien par e-mail**, seulement s'il y a une action due, sans texte libre ni nom ; pas de SMS ni d'alerte instantanée | utile sans exposer de données sensibles par messagerie ; volume maîtrisé ; réutilise le canal e-mail existant | `LIVRAISON_NOTIFICATIONS.md` |
| D-DEL-02 | Portée du responsable carburant (MATRICE_RBAC §6 point 4) | **Rôle de site uniquement** ; attributions société existantes conservées, nouvelles refusées ; `/roles` aligné | toutes ses permissions carburant étaient déjà de portée site ; élargir le carburant à la société aurait accru les droits | PR #316 |
| D-DEL-03 | Pneus et stock de pièces | **Le registre individuel des pneus fait foi pour leur stock** ; aucun mouvement automatique dans le magasin ; article du catalogue « à l'unité » ; synthèse de stock | évite double comptage et valorisation divergente ; pas de second référentiel | PR #317, `LIVRAISON_PNEUS.md` |
| D-DEL-04 | Saisie hors ligne des inspections | **Reportée** jusqu'à l'essai terrain réussi du premier parcours hors ligne sur téléphone Android réel | condition explicite de la mission ; une inspection hors ligne multiplie les cas de conflit (modèle archivé, photos) | — |
| D-DEL-05 | Immobilisation après inspection non conforme | **Pas d'immobilisation automatique** ; avertissement et signalement de panne bloquante pré-rempli, confirmé par l'utilisateur, via le circuit atelier (D-44) | un faux positif ou une erreur de saisie ne doit pas arrêter un engin ; l'immobilisation garde ses règles et son audit | `LIVRAISON_HSE2.md` |
| D-DEL-06 | Fournisseur de traceurs GPS | **Aucun adaptateur sans spécification réelle** ; cahier des éléments à obtenir | un adaptateur « à l'aveugle » produirait des positions fausses ou mal datées | `GPS_FOURNISSEUR_CAHIER.md` |

## Décisions prises par délégation (15 décembre 2026, FINAL99 phase 7)

Le propriétaire a délégué les décisions 1 à 25 des transmissions des 14 et 15 décembre (« je te laisse valider en prenant le meilleur choix possible »). Même règle que le 2 novembre : option la plus prudente, réversible, livrée dans une PR distincte pour revue. Aucune fusion, aucun déploiement et aucun réglage GitHub n'est décidé ici.

| Réf. | Décision d'origine | Décision | Pourquoi | Livraison |
|---|---|---|---|---|
| D-DEL-07 | 24 (et 15, 18 pour le texte et la carte) | Les retouches de démonstration de #1015 sont **retenues telles quelles** : texte de déconnexion par compte, mention « limite fictive (DEMO) » fondée sur `is_demo`, écartement des engins proches et regroupement au-delà de 8 | le texte décrit exactement la purge de #1004 ; la mention n'apparaît jamais sur des données physiques ; la position mesurée reste visible | #1015 |
| D-DEL-08 | 15 (contrôle serveur) | Contrôle serveur de l'auteur hors ligne (`X-Offline-Author`) **reporté** après la fusion de #1016 | la protection client de #1004 refuse déjà localement tout envoi au nom d'un autre compte ; le contrôle serveur touche les fichiers transversaux tenus par #1016 | — |
| D-DEL-09 | 20 | Délai d'exécution SQL **maintenu à 30 s** ; pool saturé et connexion impossible en **503 `SERVICE_BUSY`** ; événement `readiness_failed` sans détail ; `db_lock_timeout_ms` borné. `healthcheck` Docker **non décidé** (changement de déploiement) | une panne passagère doit être réessayable, pas une erreur interne ; aucune valeur n'est relâchée | PR à venir (`feature/final99-p7-busy-503`) |
| D-DEL-10 | 22 | **Rester à 2 processus API** ; sémaphore Argon2 à 2 ; `max_connections` et `mem_limit` inchangés ; plafond GPS de 1 000 points/min par IP **maintenu** jusqu'à une mesure avec de vrais traceurs | les mesures locales (#1012) montrent 0 erreur à 2 processus ; passer à 4 exige d'abord un budget de connexions et de mémoire mesuré sur recette | — |
| D-DEL-11 | 25 | Un objectif n'est lu ou fixé que par un compte qui **lit déjà l'indicateur** (aucun élargissement, TENANT_ADMIN compris) ; écart masqué si l'objectif change pendant la période ; lien de menu ajouté après fusion de #1015 et #1016 | une cible révèle l'ordre de grandeur de la mesure ; mieux vaut un écart absent qu'un écart calculé sur deux cibles | #1016 |
| D-DEL-12 | 21 | **Règle stricte** : coût par tonne absent tant qu'une rotation de la période n'a pas de pesée valide ; journée de main-d'œuvre rattachée à son minuit UTC | un coût par tonne surestimé sans signal est pire qu'un coût absent et expliqué | #1011 (fusionnée) |
| D-DEL-13 | 13 | Aucune méthode de répartition des coûts par contrat **n'est activée** (la route reste refusée, 409) | une méthode de répartition engage la présentation financière : elle relève du contrôle de gestion | #1003 (fusionnée) |
| D-DEL-14 | 16, 19 | Mesure de qualité des données lancée par TENANT_ADMIN et OPS_MANAGER, sans seuil par client ; seuils statistiques des rotations conservés (10 rotations, 1,5 × écart interquartile et 1,5 × médiane) | règles prudentes déjà testées ; aucune valeur métier inventée | #1005, #1008 (fusionnées) |
| D-DEL-15 | 23 | Une saisie hors ligne **jamais tentée n'est jamais supprimée** par l'expiration ; persistance du stockage demandée au navigateur ; règle de déploiement : jamais de version IndexedDB plus basse que celle des appareils | une horloge d'appareil fausse ne doit pas faire perdre une saisie de terrain | PR à venir (`feature/final99-p7-offline-retention`) |
| D-DEL-16 | 14 | PIN local par compte **reporté** jusqu'à confirmation de tablettes réellement partagées | #1004 empêche déjà l'envoi au nom d'un autre compte ; un PIN ajoute une friction terrain sans besoin établi | — |
| D-DEL-17 | 4, 5 | Valeurs actuelles **maintenues à titre provisoire** (pose antidatée de 7 jours au plus ; délais de rappel et d'escalade existants) | aucune donnée terrain ne justifie un changement | — |
| D-DEL-18 | — (constat de #1015) | `TrackReplay.tsx` : classes du marqueur modifiées une à une, comme `FleetMap` | même défaut latent que celui corrigé par #1015 | PR à venir (`feature/final99-p7-offline-retention`) |

**Non délégables, restent au propriétaire ou à un tiers** :
- 2 (seuils des roues) : le constructeur des pneus ;
- 3 (IoT d'une société suspendue) : un avis HSE ;
- 17 (durées de conservation, anonymisation) : un avis juridique en Guinée. Les correctifs de purge par migration attendent cet avis ;
- 8 (traceur et capteur d'essai) : un achat ;
- 6 (protections GitHub) : un réglage du dépôt par son propriétaire ;
- 7, 10, 11 (audit du serveur, restauration externe, activation de la passerelle IA) : un accès ou une autorisation d'infrastructure ;
- 9 (seuils de performance) : une mesure sur une recette à jour.

Les décisions 1 et 12 sont traitées par #1011 et #1004.
