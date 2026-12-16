# Essai sur un téléphone Android réel — protocole

- **Objet** : produire la première preuve sur appareil réel pour la condition « Android physique » de
  `docs/qa/GO_NO_GO.md`, en déroulant la liste « À vérifier sur un Android réel » de
  `docs/OFFLINE_FIELD_ACCEPTANCE.md`. Jusqu'ici, tous les parcours hors ligne ont tourné en émulation (Chromium,
  « Pixel 7 » de Playwright).
- **Accord du propriétaire** : 16 décembre 2026 (un téléphone Android, aucun traceur GPS).
- **Ce que l'essai ne prouve pas** : un réseau de mine réel, plusieurs appareils, une flotte, un traceur GPS. Il ne
  remplace pas le pilote terrain.
- **Périmètre hors ligne de l'application** : sans réseau, l'application n'ouvre qu'un mode restreint — déclaration
  d'incident HSE, et inspection HSE si un kit a été préparé en ligne. Ce mode exige un profil terrain mémorisé
  automatiquement lors d'une utilisation en ligne du même compte depuis moins de 7 jours. Les autres écrans
  demandent le réseau.
- **Règle** : n'inscrire dans le tableau que ce qui a été observé pendant l'essai, avec l'heure. Une étape non faite
  reste vide. Aucun résultat d'émulation n'est recopié ici.

## 1. Préparation

| # | Élément | Détail |
|---|---|---|
| P1 | Téléphone | Android, Chrome à jour. Noter : modèle, version d'Android, version de Chrome, espace de stockage libre |
| P2 | Instance | la recette `https://minefleet.51-75-248-4.sslip.io`, mise à jour sur la version à tester. Jamais la démonstration du 22 décembre, jamais une production |
| P3 | Compte | un compte **fictif** autorisé à déclarer un incident HSE (régulateur de site, par exemple) d'une société fictive de la recette, remis au testeur hors de ce document |
| P4 | Données | sociétés fictives uniquement ; aucune donnée de personne réelle dans les saisies (texte « essai » suffisant) |
| P5 | Témoin | l'opérateur suit côté serveur les saisies reçues, avec l'heure, et ne les modifie pas |

## 2. Parcours

| # | Étape | Geste | Attendu |
|---|---|---|---|
| 1 | Installation | ouvrir l'instance dans Chrome, se connecter, parcourir quelques écrans en ligne (le profil terrain se mémorise), « Ajouter à l'écran d'accueil » | icône installée ; l'application s'ouvre en plein écran |
| 2 | Démarrage hors ligne | mode avion, fermer l'application, la rouvrir depuis l'icône | l'application s'affiche (shell hors ligne) et signale l'absence de réseau ; aucune donnée d'un autre compte |
| 3 | Saisie hors ligne | toujours en mode avion, déclarer un incident HSE « essai » | la saisie est conservée sur l'appareil et visible « en attente d'envoi » ; noter le résultat affiché de la demande de stockage persistant (accordée ou non) |
| 4 | Veille prolongée | écran éteint au moins 15 min, toujours hors ligne | la saisie est toujours en attente après le réveil |
| 5 | Redémarrage | redémarrer le téléphone, rouvrir l'application hors ligne | la saisie est toujours en attente |
| 6 | Retour du réseau | désactiver le mode avion, application au premier plan | envoi automatique ; le témoin voit **une seule** saisie arriver ; noter le délai observé |
| 7 | Arrière-plan | nouvelle saisie hors ligne, réactiver le réseau avec l'application en arrière-plan, la ramener au premier plan après 2 min | l'envoi part au retour au premier plan (au plus 15 s attendues) ; aucun doublon |
| 8 | Heure corrigée | hors ligne, avancer manuellement l'heure du téléphone d'une heure, saisir, remettre l'heure automatique, réactiver le réseau | la saisie part, sans blocage de la file ; heure enregistrée côté serveur notée |
| 9 | Réseau instable | alterner mode avion activé et désactivé toutes les 10 s pendant l'envoi de trois déclarations saisies hors ligne | aucune perte, aucun doublon ; l'agent voit l'état réel |
| 10 | Mise à jour | si une nouvelle version est déployée pendant l'essai : rouvrir l'application en ligne puis hors ligne | la nouvelle version s'affiche ; une saisie en attente traverse la mise à jour |
| 11 | Stockage presque plein (facultatif) | uniquement sur un téléphone de test : remplir le stockage jusqu'à moins de 200 Mo libres, saisir hors ligne | un refus d'enregistrer est visible pour l'agent, jamais une perte silencieuse |
| 12 | Déconnexion | se déconnecter alors qu'une saisie attend | le message annonce ce qui sera supprimé de l'appareil ; vérifier qu'il correspond à ce qui se passe |

## 3. Résultats (à remplir pendant l'essai)

Appareil : modèle ……, Android ……, Chrome ……, stockage libre …… · Instance et version : …… · Date : ……

| # | Heure UTC | Observé | Conforme (oui / non / non fait) | Preuve (capture sans donnée personnelle) |
|---|---|---|---|---|
| 1 | | | | |
| 2 | | | | |
| 3 | | | | |
| 4 | | | | |
| 5 | | | | |
| 6 | | | | |
| 7 | | | | |
| 8 | | | | |
| 9 | | | | |
| 10 | | | | |
| 11 | | | | |
| 12 | | | | |

## 4. Après l'essai

- Tout écart est ouvert en ticket avec l'étape, l'appareil et la capture ; il n'est jamais requalifié en succès.
- Le compte fictif utilisé reçoit un nouveau mot de passe.
- La condition « Android physique » de `docs/qa/GO_NO_GO.md` ne passe à « prouvée » qu'avec ce tableau rempli et
  sans écart bloquant ; un seul modèle de téléphone reste une limite à écrire dans le rapport.
