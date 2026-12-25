# Protocole d'essai sur appareils réels (Android et iPhone) — usage terrain et réseau dégradé

> **Statut au 25-12-2026 : NOT_RUN.** Aucun scénario de ce protocole n'a été exécuté sur un appareil réel.
> Campagne demandée : **les 10 scénarios S1–S10 (§ 1 ter) sur 1 iPhone et 2 Android**, soit 30 résultats.

- **Objet** : protocole d'exécution des essais sur **appareils Android physiques** pour produire la preuve
  « Android physique / connectivité faible » exigée par `docs/qa/GO_NO_GO.md` (condition n° 6) et le
  protocole de pilote (`docs/ops/PROTOCOLE_PILOTE.md`, prérequis 6). L'émulation Playwright (Pixel 7 émulé,
  offline HSE éprouvé en build de production) reste une preuve logicielle : elle ne vaut pas validation
  terrain.
- **Périmètre honnête** : l'application est une PWA navigateur. Aucun suivi GPS persistant en arrière-plan
  n'est promis tant que non validé (`docs/GPS_PHONE_VOLATILE_OFFLINE.md` le documente) ; le protocole
  mesure ce qui existe et consigne les limites constatées.

## 0. Matrice d'appareils (minimum requis pour lever la condition)

| # | Appareil | Android | Navigateur | Réseau de test | Rôle |
|---|---|---|---|---|---|
| A1 | appareil bas de gamme récent (≥ Android 12, RAM ≤ 4 Go) | 【…】 | Chrome stable | réseau mobile réel (opérateur du site) | profil « terrain » |
| A2 | appareil milieu de gamme | 【…】 | Chrome stable | Wi-Fi puis bascule mobile | profil « encadrement » |
| IP1 | iPhone (iOS à jour), application **installée sur l'écran d'accueil** | sans objet (iOS 【…】) | Safari | réseau mobile réel | profil « terrain » |

L'iPhone est obligatoire : les incidents P9-02 et P11-02 (`docs/OFFLINE_FIELD_ACCEPTANCE.md`) y ont été constatés et
n'ont jamais été rejoués. Dans ce document, « A1 » et « A2 » désignent les appareils ; les scénarios généraux du § 1
portent les mêmes numéros : écrire « scénario A1 » ou « appareil A1 » dans le rapport.

Un appareil de plus (tablette, ancien Android 10) est bienvenu ; chaque ligne ajoutée doit être exécutée
pour prétendre à un résultat sur cette classe d'appareil.

## 1. Scénarios obligatoires (par appareil, données fictives, société de démonstration)

Chaque scénario est exécuté sur les parcours **offline-first livrés** (déclaration HSE, **inspection HSE** depuis
#457–#459, notes d'OT) et sur les consultations classiques. Résultat consigné : réussi / partiel / échec + capture
ou enregistrement.

| # | Scénario | Procédure | Critère de réussite |
|---|---|---|---|
| A1 | Réseau 4G stable | parcours nominal complet (connexion, inspection HSE, OT) | aucune erreur, saisies enregistrées |
| A2 | Réseau faible | activon throtting côté opérateur ou zone à faible couverture ; temps de chargement consignés | UI utilisable, états de chargement explicites, pas d'erreur inexpliquée |
| A3 | Coupure complète | mode avion pendant la saisie d'une inspection HSE | l'application reste utilisable, la saisie locale est conservée (IndexedDB/outbox) |
| A4 | Reprise de synchronisation | sortie du mode avion | synchronisation automatique, aucune double écriture (idempotence), états cohérents |
| A5 | Fermeture du navigateur | fermer Chrome pendant qu'une écriture est en attente dans l'outbox, rouvrir | le brouillon local est retrouvé ; aucune donnée perdue ni dupliquée |
| A6 | Batterie faible | < 15 % (ou mode économie d'énergie actif) | l'application reste fonctionnelle en usage actif ; comportement constaté consigné |
| A7 | Changement de compte | déconnexion, connexion d'un autre utilisateur (autre rôle) | aucune donnée du compte précédent accessible ; purge locale sécurisée |
| A8 | Changement de société | connexion d'un compte d'une autre société (fictive B) | aucune donnée de la société A visible (UI **et** API : 404 neutre) |
| A9 | Indicateur d'état de connexion | couper/rétablir le réseau et observer la bannière d'état | l'état affiché correspond au réel, sans blocage persistant |
| A10 | Habilitations hors ligne | parcourir uniquement des données déjà synchronisées | aucune donnée non autorisée rendue accessible hors ligne |

### 1 bis. Inspections HSE hors ligne (#457–#459) — à exécuter sur A1 et A2

Ces scénarios reproduisent sur appareil réel ce que la CI ne prouve qu'en émulation (`e2e-field/
hse-inspection-offline.spec.ts`). Compte de terrain fictif ayant le droit de déclarer **et** d'inspecter ; checklist
fictive créée au préalable par le compte HSE ; comptage côté serveur par le compte HSE (liste des inspections).

| # | Scénario | Procédure | Critère de réussite |
|---|---|---|---|
| I1 | Coupure en cours de saisie | en ligne, ouvrir « Réaliser une inspection » et choisir la checklist ; mode avion ; renseigner une note unique ; « Enregistrer sur l'appareil » | l'inspection apparaît dans la file « En attente de synchronisation », libellée avec la checklist ; **0** inspection côté serveur |
| I2 | Retour du réseau | sortie du mode avion, rester sur l'écran Inspections | « Synchronisé — INS-000xxx » sans action ; **exactement 1** inspection côté serveur |
| I3 | Ouverture de l'application sans réseau | en ligne, ouvrir la page Inspections (préparation du kit) ; fermer Chrome ; mode avion ; rouvrir l'application | écran « mode hors ligne » avec « Réaliser une inspection » ; checklists et engins du site proposés ; mise en file sans erreur |
| I4 | Reconnexion après I3 | sortie du mode avion ; laisser la session se rétablir ; ouvrir Inspections | synchronisation unique (1 inspection serveur) ; aucune ressaisie demandée |
| I5 | Réponse perdue (réseau très instable) | enregistrer une inspection en ligne au moment précis d'une coupure (zone limite ou bascule Wi-Fi → mobile), répéter 5 fois | aucune inspection en double côté serveur ; chaque saisie aboutit à « Synchronisé » une seule fois |
| I6 | Kit périmé | avancer l'horloge de l'appareil de 8 jours (ou attendre) puis ouvrir sans réseau | « Réaliser une inspection » **n'est plus proposé** (kit ignoré au-delà de 7 jours) ; le profil terrain a la même durée (7 jours, #1120) : le mode hors ligne n'est plus proposé non plus. Les saisies déjà en file restent sur l'appareil et réapparaissent à la reconnexion de leur auteur |
| I7 | Déconnexion volontaire | « Se déconnecter », puis ouvrir sans réseau | ni profil terrain ni kit d'inspection : aucune donnée de checklist ou d'engin accessible |
| I8 | Modèle désactivé pendant l'attente | saisir hors ligne (I1) ; faire désactiver la checklist par le compte HSE ; rétablir le réseau | refus définitif affiché pour cette inspection (« Refusé par le serveur »), jamais renvoyé ; rien créé côté serveur |
| I9 | Photos | après synchronisation, ajouter une photo de preuve à l'inspection | l'ajout est proposé **en ligne seulement** (limite assumée), sans erreur |

### 1 ter. Hors ligne et appareil partagé — 10 scénarios, sur A1, A2 et IP1 (P14-06)

Comptes et données fictifs, instance de recette seulement. Un témoin compte côté serveur les enregistrements reçus.
Un scénario non joué reste « NOT_RUN » ; un résultat d'émulation n'est jamais recopié ici.

| # | Scénario | Procédure | Critère de réussite |
|---|---|---|---|
| S1 | Saisie hors ligne puis fermeture | mode avion ; une déclaration HSE ; fermer l'application, redémarrer le téléphone, rouvrir sans réseau | la saisie est toujours « en attente » ; 0 enregistrement serveur |
| S2 | Retour du réseau | quitter le mode avion, application au premier plan, session rétablie | envoi sans action ; **exactement 1** enregistrement ; noter le délai |
| S3 | Réponse perdue | 5 envois en coupant le réseau juste après « Enregistrer » | 5 enregistrements, aucun doublon, aucune saisie disparue |
| S4 | Étapes de mission dans l'ordre | fiche mission ouverte en ligne ; mode avion ; départ, arrivée au chargement, chargement terminé ; retour du réseau | 3 étapes appliquées dans l'ordre, une seule fois, aux heures de saisie |
| S5 | Deux onglets (iPhone : application installée et Safari, stockages séparés) | deux onglets du même compte avec 3 saisies en attente ; retour du réseau | 3 enregistrements, aucun doublon ; l'état affiché devient le même après rechargement |
| S6 | Changement de compte | A laisse une saisie en attente et sa session expire ; B se connecte sur le même appareil | B voit seulement un nombre, jamais le contenu ; rien ne part sous B ; la saisie part à la reconnexion de A |
| S7 | Droit retiré pendant l'attente | saisie hors ligne ; un administrateur retire le droit ; retour du réseau | « Refusé par le serveur » avec motif, contenu relisible, aucun renvoi en boucle |
| S8 | Horloge décalée | avancer l'heure d'une heure, saisir, remettre l'heure automatique, retour du réseau ; refaire avec une heure de retard | la file n'est jamais figée ; envoi ou refus motivé (heure hors tolérance) ; noter le résultat de chaque sens |
| S9 | Stockage plein | téléphone d'essai seulement : remplir le stockage, saisir une déclaration puis une étape de mission sans réseau | message d'échec visible, formulaire conservé, aucune annonce « enregistré » ; les saisies précédentes sont intactes |
| S10 | Déconnexion volontaire | une saisie et une note d'atelier en attente ; « Se déconnecter » | la fenêtre annonce ce qui sera supprimé ; après confirmation, rien n'est accessible sans réseau |

| Résultat | A1 (Android) | A2 (Android) | IP1 (iPhone) |
|---|---|---|---|
| S1 | NOT_RUN | NOT_RUN | NOT_RUN |
| S2 | NOT_RUN | NOT_RUN | NOT_RUN |
| S3 | NOT_RUN | NOT_RUN | NOT_RUN |
| S4 | NOT_RUN | NOT_RUN | NOT_RUN |
| S5 | NOT_RUN | NOT_RUN | NOT_RUN |
| S6 | NOT_RUN | NOT_RUN | NOT_RUN |
| S7 | NOT_RUN | NOT_RUN | NOT_RUN |
| S8 | NOT_RUN | NOT_RUN | NOT_RUN |
| S9 | NOT_RUN | NOT_RUN | NOT_RUN |
| S10 | NOT_RUN | NOT_RUN | NOT_RUN |

## 2. Points de mesure à consigner

- Temps de chargement à froid / à chaud par écran principal (mesure chronométrée, 3 essais).
- Taille des données locales (IndexedDB) après une journée de saisies — pas de croissance anormale.
- Comportement du partage GPS téléphone (« Mon suivi ») : actif **uniquement** application ouverte
  (volatilité assumée) — le constater et le documenter, ne pas promettre mieux.
- Consommation batterie approximative pour 1 h d'usage actif.
- Version d'Android, version de Chrome, espace disponible — à chaque campagne.
- Pour I1–I5 : délai entre retour du réseau et « Synchronisé » (secondes), et nombre d'inspections côté serveur
  après chaque scénario (doit valoir le nombre de saisies, jamais plus).

## 3. Résultats et limites (modèle de rapport)

| Champ | A1 | A2 | IP1 |
|---|---|---|---|
| Appareil / système / navigateur | … | … | … |
| Scénarios réussis (A1–A10, S1–S10) | … | … | … |
| Échecs / partiels et analyse | … | … | … |
| Données locales après campagne | … | … | … |
| Limites constatées (GPS arrière-plan, notifications, etc.) | … | … | … |
| Décision : classe d'appareil validée pour le pilote | … | … | … |

**Règles de restitution** : les captures contiennent des données fictives uniquement ; aucun identifiant
d'appareil réel (IMEI, GAID) n'est consigné ; le rapport est référencé dans
`docs/audit/COMMERCIAL_READINESS_CURRENT.md` (§ inconnues n° 4) lorsque complet. Un scénario échoué
bloque la levée de la condition jusqu'à correction testée (PR + re-campagne sur l'appareil concerné).
