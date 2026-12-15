# Contrat de recette — opérations terrain en réseau faible

> Statut : spécification de tests et de livraison. Ce document ne signifie **pas** que les écritures offline sont déjà opérationnelles.

## État de référence

- Le shell PWA est disponible hors ligne et ne doit pas cacher les réponses `/api/`, les tokens ou les secrets.
- La synchronisation d'écritures métier n'est pas encore livrée. Une opération hors ligne doit donc être signalée comme indisponible tant que l'outbox n'est pas activée pour le parcours choisi.
- Le premier parcours doit être append-only (constat terrain non financier), sans modification concurrente d'un objet existant.

## Lots et critères d'acceptation

### A. Idempotence côté serveur (pré-requis)

1. Recevoir une clé d'idempotence opaque, générée par opération, associée au tenant, à l'utilisateur, à la méthode, à la route et au hash canonique du corps.
2. Première requête : exécuter l'effet métier et enregistrer atomiquement le résultat et son état.
3. Même clé, même portée et même corps : renvoyer le résultat convenu sans créer de deuxième écriture.
4. Même clé avec un corps différent : répondre 409 sans exécuter d'effet.
5. Même clé utilisée dans un autre tenant/utilisateur : ne jamais exposer l'opération originale. L'autorisation reste vérifiée à chaque requête.
6. Deux requêtes concurrentes avec même clé : au plus un effet métier, y compris sous deux workers.
7. Définir et tester la durée de rétention et le nettoyage des clés ; aucune clé ou donnée personnelle dans les logs.
8. Tester le rollback (erreur DB/crash) : pas de résultat idempotent marqué réussi si l'effet métier est annulé.

### B. Cache de lecture

- IndexedDB pour les seules données explicitement autorisées, avec cloisonnement tenant + compte + site et version de schéma.
- Purge à la déconnexion, révocation de session et changement de compte ; ne pas conserver access token, refresh token ni secrets GPS.
- Interdire le cache HTTP des réponses API privées ; documenter une politique de rétention et de capacité locale.
- Les contenus historiques affichés hors ligne montrent clairement leur date de dernière synchronisation.

### C. Première outbox terrain

- Créer une entrée stable `operation_id` et une clé d'idempotence par action explicite.
- États distincts : `en_attente`, `en_cours`, `synchronisee`, `rejetee`, avec cause lisible en français.
- Rejouer les opérations FIFO pour un même périmètre, avec verrouillage pour éviter deux synchroniseurs simultanés.
- Réseau indisponible/5xx/429 : nouvelle tentative avec backoff borné, sans duplication.
- 401 : suspendre et exiger une réauthentification ; 403 : rejeter, sans changer le périmètre ; 409/422 : bloquer l'opération et proposer une correction humaine, pas de réécriture silencieuse.
- Afficher nombre d'actions en attente et statut par action ; ne jamais afficher « synchronisée » avant acquittement serveur.
- Déconnexion/changement de compte : ne jamais rejouer les opérations sous une autre identité ; conserver ou purger la file selon une politique explicite et sécurisée.
- GPS et opérations sensibles : aucun envoi en arrière-plan sans autorisation et consentement adaptés.

## Tests exigés avant activation

| ID | Scénario | Attendu |
| --- | --- | --- |
| OFF-01 | Création hors ligne, reconnexion | exactement une opération serveur, état synchronisé |
| OFF-02 | Réponse serveur perdue puis rejeu | aucun doublon |
| OFF-03 | Deux onglets synchronisent simultanément | un seul effet et statut cohérent |
| OFF-04 | Même clé, corps différent | 409, aucune nouvelle écriture |
| OFF-05 | Changement de compte/tenant avant reconnexion | aucune fuite ni écriture inter-tenant |
| OFF-06 | Expiration de session au rejeu | suspension 401, réauthentification |
| OFF-07 | Permissions retirées avant rejeu | refus 403, aucune écriture |
| OFF-08 | Payload invalide ou conflit métier | 422/409 visible, sans boucle infinie |
| OFF-09 | Fermeture/rechargement du navigateur | reprise sans perte ni duplication |
| OFF-10 | Réseau oscillant/latence forte | backoff, état honnête, aucune opération fantôme |
| OFF-11 | Déconnexion + purge cache | absence de secrets et de données d'un autre compte |
| OFF-12 | Test RLS multi-site sous charge | aucune fuite inter-site |
| OFF-13 | Échec après début transaction | rollback et rejeu sûr |
| OFF-14 | PWA offline et contrôle réseau | aucune réponse `/api/` mise en cache par service worker |

## Conditions de fusion des PR d'implémentation

- PRs ciblées : serveur idempotent → tests concurrence/tenant → cache lecture → outbox premier parcours → UI états → E2E réseau réel.
- Tests backend Ruff, mypy, pytest avec seuil de couverture, migrations PostgreSQL/PostGIS et tests RLS.
- Typecheck, Vitest, build React et Playwright sur parcours connecté/déconnecté.
- Essai sur téléphone Android d'entrée de gamme avec réseau intermittent, sans promesse de synchronisation tant que le parcours n'est pas validé.
- Validation humaine requise avant fusion ; ne jamais fusionner sur la seule présence de tests verts.

## Tablettes partagées : isolation des données locales (lot 14, FINAL99 phase 7)

Défaut corrigé (transmission du 14 décembre 2026, décision n° 12) : sur un appareil partagé, l'expiration de la
session d'un compte effaçait les saisies en attente des **autres** comptes, et la déconnexion volontaire vidait toute
la file de l'appareil. Reproduit sur `cedd11c` par `frontend/src/lib/offlineSharedDevice.test.ts` (6 tests en échec
sur 7) et par `frontend/e2e-field/shared-device-offline.spec.ts`.

### Politique

| Événement | Saisies du compte concerné | Saisies des autres comptes | Quarantaine |
| --- | --- | --- | --- |
| Expiration de session (401 puis rafraîchissement refusé) | non enregistrées (en attente, refusées) conservées pour sa reconnexion ; acquittées et plus vieilles que 7 jours (date annoncée à l'écran) supprimées | jamais touchées | jamais touchée |
| Déconnexion volontaire (après avertissement) | toutes supprimées, avec ses brouillons, et son profil terrain et son kit d'inspection s'ils sont les siens | jamais touchées | jamais touchée |
| Connexion d'un autre compte | invisibles pour lui | seul leur **nombre** lui est indiqué dans « Mes saisies » | voir plus bas |

- **Cloisonnement** : chaque saisie porte la société (code d'espace), le compte (UUID) et le site. Lecture, envoi,
  retrait et purge filtrent sur la société **et** le compte ; la file par site reste distincte (`listPending`).
- **Rejeu sous la seule session de l'auteur** : chaque envoi de la file porte `asUser` = compte de l'auteur. Le client
  API refuse localement, sans appel réseau, d'émettre une requête si le jeton en mémoire appartient à un autre compte
  (claim `sub`, lu sans vérification de signature : le serveur reste seul juge). La passe de synchronisation s'arrête
  aussi avant chaque envoi si la session a changé.
- **Rafraîchissement venu d'un autre onglet** : si le cookie de rafraîchissement appartient désormais à un autre compte
  (connexion dans un autre onglet), l'onglet ne rejoue **aucune** requête sous ce compte : sa session est terminée
  (traitement d'expiration). Vaut pour les appels JSON, binaires et le flux GPS.
- **Plusieurs onglets** : un seul synchroniseur par compte (Web Locks, refus fermé sans Web Locks) ; deux comptes ne
  se bloquent pas entre eux.
- **Refus serveur** (403 droit retiré, 409, 422…) : la saisie est marquée refusée, conservée et relisible par son seul
  auteur ; l'expiration ne l'efface pas. 401 : suspension et reconnexion. 429/5xx/réseau : nouvelle tentative avec
  backoff borné et `Retry-After` respecté (secondes ou date HTTP).
- **Effacement explicite** : une saisie refusée ou acquittée n'est retirée que par son auteur, après confirmation
  pour une saisie refusée. Aucune saisie non enregistrée n'est retirée par un autre compte.
- **Mode hors ligne non authentifié** (démarrage sans réseau avec un profil terrain) : l'appareil ne peut pas vérifier
  qui le tient. La file n'y montre que la nature, la catégorie, la date et l'état des saisies, jamais leur contenu ni
  leur motif de refus, et rien n'y est envoyé. Le contenu redevient lisible après reconnexion de l'auteur.
- **Aucune synchronisation en arrière-plan n'est promise** : la file part seulement quand une page de l'application
  est ouverte avec le réseau et la session de son auteur.

### Anciennes données sans propriétaire certain : quarantaine

À la montée de version de la base locale (`minefleet-field-outbox-v1`, version 1 → 2, transaction atomique), toute
saisie dont le compte n'est pas un UUID, dont la société manque, ou qui est incomplète (route non autorisée hors ligne,
site, état ou date illisibles) quitte la file et passe dans le magasin `quarantine`, tel quel. Une saisie au
propriétaire certain reste attribuée à son auteur enregistré ; aucun compte n'est deviné ni complété.

- Une saisie en quarantaine n'est **jamais montrée** (ni contenu, ni titre), **jamais envoyée** et **jamais effacée**
  par une expiration ou une déconnexion.
- « Mes saisies » liste, pour le compte connecté : nature, date, motif, et si l'original désigne ce compte.
- **Reprise** : seulement par l'auteur reconnu (même compte UUID, même société si elle est indiquée) et si la saisie
  est complète et sans champ sensible ; elle rejoint alors sa file, avec la même clé d'idempotence, et ne part
  qu'avec sa session.
- **Effacement explicite avec confirmation** : par l'auteur reconnu, ou par tout compte connecté quand l'original
  n'indique aucun compte (personne ne peut alors la reprendre). Refusé pour la saisie d'un autre auteur indiqué.

### Limites et décisions pour le propriétaire

- **Aucun essai sur un Android physique.** Les parcours ont tourné dans Chromium (bureau et émulation « Pixel 7 » de
  Playwright), sur une pile locale fictive. L'émulation ne remplace pas un essai sur appareil réel.
- Le mode hors ligne non authentifié reste ouvert au dernier profil terrain enregistré : une autre personne peut y
  **ajouter** des saisies attribuées à ce compte (elles ne partiront qu'avec sa session). Seule une authentification
  locale (code PIN par compte, par exemple) l'empêcherait : décision produit à prendre.
- Le profil terrain et le kit d'inspection restent à emplacement unique : la connexion d'un compte remplace ceux du
  précédent (aucune saisie perdue, mais le précédent perd le démarrage hors ligne jusqu'à sa prochaine connexion).
- Les saisies d'un compte qui ne revient jamais restent sur l'appareil (aucune perte silencieuse) ; il n'existe pas
  encore d'effacement « administrateur de l'appareil ». Même chose pour une quarantaine dont l'auteur indiqué ne
  revient pas.
- Côté serveur, aucune route ni migration n'a changé. Le serveur attribue déjà chaque création au compte du jeton et
  lie la clé d'idempotence au tenant et à l'utilisateur ; la garantie « le jeton d'un compte ne sert jamais à envoyer
  la saisie d'un autre » repose donc sur le navigateur. Proposition : accepter un en-tête facultatif
  `X-Offline-Author` (UUID de l'auteur enregistré localement) sur les routes hors ligne et répondre 409
  `OFFLINE_AUTHOR_MISMATCH` s'il diffère du compte du jeton, pour une défense en profondeur côté serveur.
- Message de confirmation de la déconnexion (`frontend/src/components/Layout.tsx`) : il disait « Tout sera supprimé
  de cet appareil », ce qui surestimait l'effacement. Corrigé (FINAL99 phase 7, démonstration UX) : « Vos saisies et
  brouillons seront supprimés de cet appareil ; celles des autres comptes y restent. » Test :
  `frontend/src/components/Layout.test.tsx`.

## Hors périmètre

La synchronisation GPS en arrière-plan, les mutations financières, la modification hors ligne de stocks quantifiés et les résolutions automatiques de conflits ne font pas partie de ce premier lot.
