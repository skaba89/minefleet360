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
| Déconnexion volontaire (après confirmation détaillée, voir « Déconnexion avec des saisies en attente ») | toutes supprimées, avec ses brouillons, et son profil terrain et son kit d'inspection s'ils sont les siens | jamais touchées | jamais touchée |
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
- Message de confirmation de la déconnexion : il disait « Tout sera supprimé de cet appareil », ce qui surestimait
  l'effacement. Remplacé par la fenêtre de confirmation décrite ci-dessous (P8-09).

## Déconnexion avec des saisies en attente (P8-09, FINAL99 phase 8)

Comportement **avant** (main `90a80ac`) : un `window.confirm` non accessible, affiché seulement s'il restait des
saisies en attente ou refusées ; il ne proposait pas d'envoyer, ne comptait pas les brouillons de note d'atelier (un
compte qui n'avait qu'un brouillon le perdait sans avertissement) et n'annonçait ni le profil terrain ni le kit
d'inspection effacés.

Comportement **après** :

- Au clic sur « Se déconnecter », l'appareil est relu (`inventoryBeforeLogout`, `frontend/src/lib/offlineLogout.ts`).
  S'il reste au moins une saisie en attente, une saisie refusée ou un brouillon de CE compte, ou si le stockage local
  est illisible, une fenêtre modale (`<dialog>` natif, rôle `alertdialog`, titre et résumé reliés, Échap = Annuler)
  s'ouvre (`frontend/src/components/LogoutConfirmDialog.tsx`). Sinon, la déconnexion est immédiate : un profil terrain
  ou un kit d'inspection seuls se retéléchargent à la connexion suivante.
- Elle annonce : le nombre de saisies en attente d'envoi et de saisies refusées conservées (et de brouillons) ; la
  liste « Supprimé de cet appareil » (saisies en attente, refusées, brouillons, trace locale des saisies déjà
  enregistrées, profil terrain, kit d'inspection — seulement ceux qui existent) ; la liste « Conservé » (nombre de
  saisies d'autres comptes, nombre de saisies en quarantaine, et ce que le serveur a déjà enregistré).
- Actions, dans cet ordre : **Envoyer maintenant** (seulement avec le réseau, s'il y a des saisies en attente et si
  l'enrôlement du second facteur n'est pas exigé ; il lance la synchronisation du compte puis recompte) ;
  **Annuler** (focus par défaut quand l'envoi n'est pas proposé) ; **Supprimer de l'appareil et se déconnecter**,
  désactivé tant que la case « Je comprends que ces saisies seront définitivement supprimées de cet appareil »
  n'est pas cochée. Quand plus rien n'est à perdre (tout est envoyé), le bouton devient « Se déconnecter », sans case.
- Juste avant de supprimer, l'appareil est relu : si le nombre de saisies à perdre a changé (autre onglet, envoi en
  arrière-plan), rien n'est supprimé, l'écran est mis à jour et la case est décochée.
- Sans réseau, l'écran le dit : la déconnexion doit être confirmée par le serveur (révocation de la session) ; tant
  qu'elle ne l'est pas, **rien n'est supprimé** et la session reste ouverte (comportement existant d'`AuthContext`).
- Le texte est dérivé du seul inventaire (`describeLogout`), et l'inventaire compte exactement ce que
  `purgeDraftsForSignedOutUser` efface ou laisse. Aucune règle de purge n'a changé.
- **Isolation** inchangée : un compte qui se connecte ensuite sur la tablette ne voit jamais les saisies du
  précédent (seulement leur nombre s'il a annulé), qu'il ait confirmé ou annulé.

Tests : `frontend/src/lib/offlineLogout.inventory.test.ts` (inventaire exact, annonce = effet réel de la purge sur la
file IndexedDB factice, isolation entre deux comptes), `frontend/src/components/LogoutConfirmDialog.test.tsx` (ce que
la fenêtre affiche est ce qui disparaît ou reste), `frontend/src/components/Layout.test.tsx` (ordre des actions,
annulation, Échap, envoi complet et partiel, hors ligne, situation changée, stockage illisible),
`frontend/e2e-field/hse-offline.spec.ts` (fenêtre dans Chromium, hors ligne).

Reste à faire, hors de ce chantier :

- **PIN local par compte** : non implémenté, décision produit nécessaire (voir les limites ci-dessus).
- La protection repose sur l'écran : une fermeture de l'onglet ou l'effacement des données du navigateur par
  l'utilisateur échappent à cette confirmation.
- Essai sur Android physique (protocole `docs/qa/ESSAI_ANDROID_PHYSIQUE.md`, étape 12) non réalisé.

## Synchronisation PWA : service worker, mise à jour de version, file d'envoi (lot 15, FINAL99 phase 7)

Qualification faite **en émulation uniquement** : Vitest (worker de production `public/sw.js` exécuté dans un
environnement simulé, file IndexedDB factice `offlineTestIndexedDb.ts`, client API réel avec `fetch` simulé) et
Playwright `e2e-field` (Chromium bureau et émulation « Pixel 7 », vrai service worker, build de production servi par
`vite preview`). Aucun Android physique n'a été utilisé.

### Défauts reproduits sur `6a7969ed` puis corrigés

| Défaut | Avant | Après | Preuve |
| --- | --- | --- | --- |
| Shell hors ligne jamais rafraîchi après la première installation | le worker clonait la réponse de navigation **après** l'avoir rendue à la page (corps déjà lu : `clone()` échoue en silence) et `sw.js` ne changeait jamais : un démarrage sans réseau exécutait le code de la **toute première** version installée sur l'appareil | une version complète ouverte en ligne devient le shell du prochain démarrage hors ligne ; `minefleet-shell-v2` purge l'ancien cache à l'activation | `serviceWorker.test.ts`, `e2e-field/sw-update-offline.spec.ts` (échouent sur `6a7969ed` dans Chromium réel) |
| Fichiers chargés par la page jamais gardés (images importées par le code) | même clone tardif | copie prise avant de rendre la réponse | `serviceWorker.test.ts` |
| Serveur indisponible (502/503/504, par exemple pendant un déploiement) | la page d'erreur était affichée : saisies locales inaccessibles | le shell en cache est servi ; une 404 reste la réponse du serveur | `serviceWorker.test.ts` |
| Horloge de l'appareil reculée (correction au retour du réseau, réglage manuel) | une échéance de rejeu calculée avec l'ancienne heure figeait **toute** la file du compte aussi longtemps que l'écart (un jour d'avance = un jour de blocage) | le délai accordé (`retryDelayMs`) est mémorisé avec l'échéance ; s'il reste plus que ce délai, l'heure a reculé : l'envoi est retenté tout de suite, avec la même clé | `hseOfflineSync.clock.test.ts`, `offlineSyncResilience.test.ts` |

Le shell n'est remplacé que par une version **complète** : un script de l'application et chacun de ses fichiers
téléchargés pour de bon (une page HTML servie en 200 à la place d'un fichier, ou une page qui n'est pas le shell, ne
compte pas). Une mise à jour interrompue garde donc le shell précédent.

### Garanties testées (émulation)

| Sujet | Garantie | Tests |
| --- | --- | --- |
| Données authentifiées | aucune requête `/api/` (lecture, preuve photo, mutation, navigation directe) n'est servie ni conservée par le worker ; le cache ne contient que le shell statique, donc rien de propre à un compte après une déconnexion ou un changement de compte ; l'API répond déjà `Cache-Control: no-store` par défaut | `serviceWorker.test.ts`, `e2e-smoke/login.spec.ts` |
| Cycle de vie | installation tout ou rien (shell ou fichier injoignable : l'ancien worker reste) ; activation immédiate et purge des caches précédents ; le worker n'accède jamais à IndexedDB (une saisie en attente traverse une mise à jour du worker) | `serviceWorker.test.ts` |
| Déclencheurs | retour du réseau : envoi immédiat sans attendre la minuterie ; puis vérification toutes les 15 s ; écran de saisie ouvert : il garde la main | `OfflineQueueStatus.test.tsx` |
| Idempotence | la même `Idempotency-Key` (= identifiant d'opération) part à chaque rejeu jusqu'à l'accusé de réception | `offlineSyncResilience.test.ts`, `hseOfflineSync.test.ts` |
| Délais | backoff borné (60 s) et `Retry-After` respectés quand l'horloge avance normalement ; délai mémorisé dans la file | `hseOfflineSync.clock.test.ts`, `offlineSyncResilience.test.ts`, `hseOfflineSync.test.ts` |
| Ordre | une erreur transitoire arrête la passe (ordre de saisie conservé) ; les saisies suivantes repartent dans l'ordre après correction de l'heure | `hseOfflineSync.clock.test.ts`, `hseOfflineSync.test.ts` |
| Plusieurs onglets | verrou Web Locks exclusif par compte ; sans Web Locks, aucun envoi | `hseOfflineSync.test.ts`, `e2e-field/hse-offline.spec.ts` |
| Stockage plein | une saisie qui ne peut pas être enregistrée est refusée (jamais avalée) et la file existante reste intacte ; un accusé reçu mais impossible à noter laisse la saisie à envoyer, rejouée ensuite avec la même clé (aucun doublon) | `offlineSyncResilience.test.ts` |
| Schéma IndexedDB | une saisie en attente traverse la réouverture par une nouvelle version du code ; une base ouverte par une version plus récente (retour arrière) refuse l'écriture au lieu de l'avaler ; montée v1 → v2 avec quarantaine | `offlineSyncResilience.test.ts`, `offlineSharedDevice.test.ts` |

### À vérifier sur un Android réel

- Démarrage hors ligne après une mise à jour : application installée (écran d'accueil), mise en veille prolongée,
  redémarrage du téléphone, puis ouverture sans réseau.
- Éviction du stockage par le système (stockage presque plein, application peu utilisée) : Cache Storage et
  IndexedDB peuvent être effacés par Android ; `navigator.storage.persist()` n'est pas demandé aujourd'hui.
- Quota réel de stockage plein : le refus d'enregistrer doit être visible pour l'agent.
- Correction d'heure réelle (réseau opérateur, réglage manuel) pendant qu'une saisie attend.
- Minuteries suspendues en arrière-plan : la reprise de l'envoi au retour au premier plan (au plus 15 s ici, en
  émulation).
- Portail captif ou réseau « lie-fi » : en HTTPS, un portail ne peut pas se faire passer pour l'origine ; le
  comportement réel du navigateur reste à observer.

### Limites et décisions pour le propriétaire

- **Rétention mesurée à l'horloge de l'appareil.** À l'expiration de session, une saisie non enregistrée dont la date
  de saisie (heure de l'appareil) dépasse 7 jours est supprimée. Un appareil dont l'heure était très en retard au
  moment de la saisie, puis corrigée, peut ainsi perdre une saisie récente. Non corrigé (règle de rétention #990) :
  décision à prendre (par exemple, ne jamais purger une saisie jamais tentée, ou mesurer l'âge depuis la dernière
  tentative).
- `Retry-After` en date HTTP est converti avec l'heure de l'appareil ; l'API envoie des secondes, seul un
  intermédiaire pourrait envoyer une date.
- Un onglet resté ouvert sur une version antérieure au lot 14 (IndexedDB v1) ne peut plus écrire une fois la base
  montée en v2 par un autre onglet : l'enregistrement échoue au lieu de réussir en apparence ; recharger l'onglet.
  Le défaut de shell corrigé ici faisait aussi démarrer hors ligne une version ancienne : les appareils restés hors
  ligne depuis le déploiement ne recevront le nouveau worker qu'à leur prochaine ouverture en ligne.
- Retour arrière d'un déploiement : ne jamais livrer un code dont la version IndexedDB est inférieure à celle déjà
  ouverte sur les appareils (la file deviendrait inaccessible jusqu'à une nouvelle mise à jour).
- Aucune route, aucun en-tête ni aucune migration serveur n'ont changé ; aucun n'est nécessaire pour ces garanties.

## Hors périmètre

La synchronisation GPS en arrière-plan, les mutations financières, la modification hors ligne de stocks quantifiés et les résolutions automatiques de conflits ne font pas partie de ce premier lot.

## P9-02 — Envoi bloqué sur iPhone réel après réouverture en ligne (17-12-2026)

**Constat sur appareil réel** (iPhone, iOS 27.0.1, application installée, recette `0c144291`, journal opérateur hors
dépôt) : une déclaration HSE saisie en mode hors ligne restreint a survécu à la veille et au redémarrage, mais une fois
l'application rouverte avec le réseau et authentifiée (requêtes de l'API en 200), aucun `POST /hse/incidents` n'est
parti pendant plus d'une heure.

**Ce que l'émulation a montré** (PR #1043) : sous WebKit émulé, le même parcours envoie la saisie en 3 s. Le défaut
n'est donc pas reproduit tel quel ; la cause n'est pas prouvée.

**Hypothèse retenue** : dans une application installée iOS, `navigator.onLine` peut rester faux après un passage en
mode avion, et la reprise au premier plan ne déclenche ni l'événement « online » ni la minuterie. L'application
attendait alors un retour du réseau qui n'arrivait jamais.

**Correction** (branche `fix/p9-02-iphone-sync-reprise`) :

- `lib/serverReachability.ts` : toute réponse HTTP reçue après la dernière coupure (événement « offline » ou requête
  échouée faute de réseau) prouve le réseau ; `isOnline()` = navigateur en ligne OU serveur joignable depuis la coupure.
- `lib/connectivity.ts` : état relu au premier plan (`visibilitychange`, `pageshow`, `focus`) ; `onForegroundOrReconnect`.
- L'envoi d'arrière-plan (`OfflineQueueStatus`), l'écran des saisies (`OfflineIncidentQueue`) et la reprise de session
  du mode hors ligne restreint (`AuthContext`) repartent au retour au premier plan, sans attendre « online ».
- L'idempotence est inchangée (`Idempotency-Key` = identifiant d'opération) : un envoi de plus ne crée pas de doublon.
- Écran « Mes saisies » : bloc repliable « Diagnostic de synchronisation » (réseau annoncé, réponse du serveur,
  application installée, service worker, verrou, états et codes des saisies, dix dernières tentatives avec leur
  déclencheur). Aucun titre, description, lieu ni identifiant de personne.

**Tests** : Vitest (joignabilité, déclenchement au premier plan) ; parcours terrain « saisie envoyée quand le
navigateur se croit hors ligne alors que le serveur répond » (Chromium, Android et WebKit émulés, `navigator.onLine`
forcé à faux). **Aucun de ces tests ne vaut preuve sur l'iPhone réel** : l'essai physique (étapes 5 à 12) reste à
refaire après déploiement de la correction en recette, avec lecture du diagnostic.

## P11-02 — Saisie iPhone ni reçue ni « en attente » après reconnexion (18-12-2026)

**Constat sur appareil réel** (iPhone, iOS 27.0.1, application installée) : après reconnexion, le serveur n'a reçu
aucun incident ni inspection, et aucun badge « en attente » n'est apparu. Deux déconnexions volontaires ont eu lieu le
matin. Le journal des tentatives (P9-02) était tenu en mémoire de l'onglet : après fermeture de l'application, rien ne
permettait de dire si la saisie avait été enregistrée, purgée ou jamais créée.

**L'incident physique n'est PAS déclaré résolu.** La cause exacte sur l'iPhone n'est pas prouvée ; les causes
ci-dessous sont des défauts réels du code, prouvés par des tests, qui expliquent chacun le symptôme observé.

### Causes établies (prouvées par test, classées par plausibilité pour l'incident)

1. **Saisie « en ligne » gardée en mémoire seulement jusqu'à la réponse** (cause la plus probable). Quand l'application
   se croit en ligne (`navigator.onLine` vrai, ou serveur joint depuis la dernière coupure connue : P9-02), le
   formulaire envoyait directement ; la saisie n'entrait dans la file qu'APRÈS une coupure constatée. Sur iPhone, une
   requête sur réseau faible peut rester pendante ; si l'application est alors suspendue ou fermée, la saisie
   disparaît : ni serveur, ni badge. Exactement le symptôme. Reproduit par Vitest (envoi jamais résolu) et par le
   parcours terrain « application fermée pendant un envoi en ligne resté pendant ».
2. **Coupure pendant le renouvellement de session traitée comme une session perdue.** Après un 401 (jeton d'accès
   expiré pendant la veille), le client renouvelait la session ; si ce renouvellement échouait FAUTE DE RÉSEAU, il
   déclarait quand même la session perdue : retour à l'écran de connexion, purge d'expiration, et la saisie du
   formulaire, encore en mémoire, était perdue. Reproduit par Vitest.
3. **Déconnexion volontaire** : elle efface, après avertissement chiffré (P8-09), la file de ce compte. Si une saisie
   était en attente lors d'une des deux déconnexions du matin, elle a été effacée comme annoncé. Non vérifiable a
   posteriori (aucune trace persistante avant P11-02) ; désormais journalisé.

### Échecs CI analysés

- **Android `hse-offline.spec.ts:161`** (run 50285931764, `ce3c353e`, 3 essais sur 3, vert sur toutes les autres
  exécutions) : la page rouverte présente **le cookie de la connexion, jamais renouvelé d'après la trace**, et reçoit
  401, environ 0,8 s après la connexion. Selon `auth_service.refresh()`, un cookie courant n'est refusé que si la
  session est révoquée/expirée, ou si ce cookie a DÉJÀ été échangé (rotation faite, réponse perdue : 401 sans
  révocation pendant la grâce). Hypothèse classée n° 1 : un rafraîchissement parti pendant le rechargement « hors
  ligne » est arrivé au serveur sans que sa réponse (nouveau cookie) soit reçue — l'émulation hors ligne de Playwright
  ne s'applique pas de façon atomique au service worker. Non prouvée : le diagnostic serveur de #1065 (motifs de
  révocation, nombre de 401 sur `/auth/refresh`) la tranchera à la prochaine occurrence. Ce cas « rotation faite,
  réponse perdue » est réaliste sur mobile ; il mène à une reconnexion, que les corrections ci-dessous rendent sans
  perte.
- **demo-journeys S9** (`saisies-demo.spec.ts:390`, run 50309866189, `42333af0`) : **cause prouvée par la trace, sans
  lien avec le hors ligne ni la session**. `GET /sites` a mis 702 ms ; le clic « Enregistrer la déclaration » est
  tombé 430 ms avant son arrivée. Le site obligatoire était vide : le navigateur a bloqué l'envoi sans message visible
  (aucun `POST`, aucune entrée de file), puis le site s'est rempli seul. Défaut d'ergonomie réel (clic muet sur réseau
  lent), corrigé par le coordinateur dans une PR séparée (branche `fix/hse-declaration-site-charge`), hors de ce lot.

### Corrections

- `lib/hseOfflineSync.ts` — `submitThroughOutbox` : la déclaration d'incident et l'inspection HSE faites en ligne sont
  enregistrées dans la file IndexedDB **avant** l'envoi, avec la clé d'idempotence de l'envoi, puis envoyées sous le
  verrou d'envoi du compte. Accusé reçu : la trace locale est retirée. Coupure, erreur serveur, session à renouveler :
  la saisie reste « en attente » et repart seule, sans doublon (même clé). Refus définitif (validation, droit) : elle
  est retirée et l'erreur s'affiche dans le formulaire encore ouvert. Stockage local indisponible : envoi direct seul
  (comportement antérieur). `IDEMPOTENCY_IN_PROGRESS` (rejeu pendant que le serveur traite encore la même clé) est
  désormais rejouable au lieu d'être marqué « refusé ».
- `api/client.ts` : un renouvellement qui échoue faute de réseau rend une erreur réseau (statut 0) — la saisie va dans
  la file — sans déclarer la session perdue ni lancer la purge d'expiration. Un refus réel du serveur termine toujours
  la session. Le rafraîchissement est **sérialisé entre onglets** (Web Locks `minefleet-auth-refresh`, attente bornée à
  30 s, puis traité comme une coupure) : deux onglets ne présentent plus le même cookie en même temps.
- **Serveur inchangé** : la période de grâce (30 s, refus sans révocation) et la révocation `REFRESH_REUSE` au-delà
  restent telles quelles (ADR-003) ; un test de non-régression le vérifie.
- Diagnostic sans contenu : « Journal de l'appareil (conservé après redémarrage) » dans le bloc « Diagnostic de
  synchronisation » de « Mes saisies ». Par compte (clé `minefleet-sync-journal-v1:<compte>`, 30 événements) : saisie
  enregistrée sur l'appareil, reçue par le serveur, envoi interrompu (code), refus (code), session renouvelée / refusée
  / injoignable, retour à la connexion, nombre de saisies conservées à l'expiration, nombre de saisies effacées à la
  déconnexion volontaire. Jamais de titre, description, lieu, jeton, cookie ni identifiant de personne affiché.

### Ce que la CI prouve, et ce qu'elle ne prouve pas

- Backend (`tests/test_refresh_concurrency.py`) : deux rafraîchissements simultanés avec le même cookie → un 200, un
  401, session non révoquée, cookie gagnant utilisable ; cookie périmé hors grâce → révocation `REFRESH_REUSE`.
- Vitest : verrou de rafraîchissement entre deux onglets (le second présente le cookie déjà renouvelé) ; coupure
  pendant le renouvellement → statut 0 sans perte de session ; refus réel → session terminée ; saisie présente dans la
  file pendant un envoi jamais terminé, puis rejouée une fois avec la même clé ; file conservée après 401 et purge
  d'expiration, puis envoyée ; refus définitif retiré ; verrou occupé → saisie gardée.
- Parcours terrain (Chromium et Android émulés) : application fermée pendant un envoi en ligne resté pendant → la
  saisie est dans IndexedDB, puis reçue une seule fois après réouverture.
- **Rien de cela ne prouve le comportement de l'iPhone réel** (suspension par iOS, `navigator.onLine`, stockage de
  l'application installée). Un test WebKit vert ne suffit pas.

### Protocole d'essai physique iPhone (à refaire par le propriétaire après déploiement en recette)

Préparer : iPhone de l'essai, application installée depuis l'écran d'accueil sur la recette portant la correction,
compte fictif DISPATCHER. Noter l'heure de chaque étape. Ne PAS se déconnecter pendant l'essai.

1. Ouvrir l'application en ligne, se connecter, ouvrir « Mes saisies » → « Diagnostic de synchronisation ».
   *Capture 1* : « Saisies non envoyées : 0 » et le journal de l'appareil.
2. **Saisie hors ligne** : mode avion, ouvrir « Sécurité (HSE) », déclarer un incident « Essai P11-02 A <heure> ».
   Attendu : bouton « Enregistrer sur l'appareil » OU « Enregistrer la déclaration » ; dans les deux cas, la saisie
   apparaît « En attente de synchronisation ». *Capture 2*.
3. Revenir à « Mes saisies » (toujours en mode avion). *Capture 3* : « Saisies non envoyées : 1 », journal avec
   « saisie enregistrée sur l'appareil ».
4. Fermer l'application (balayage vers le haut), verrouiller 2 minutes, couper le mode avion, rouvrir l'application
   sur l'accueil (pas sur HSE). Attendre 1 minute. *Capture 4* : l'incident « Essai P11-02 A » est visible sur le
   serveur (registre HSE, ou depuis un poste de travail).
5. **Réseau faible / envoi interrompu** : déclarer « Essai P11-02 B <heure> » en ligne, et passer en mode avion
   immédiatement après avoir touché « Enregistrer la déclaration », puis fermer l'application aussitôt.
6. Rouvrir l'application toujours en mode avion → « Mes saisies ». *Capture 5* : « Saisies non envoyées : 1 » (état
   `syncing` ou `pending`), journal « saisie enregistrée sur l'appareil » (et éventuellement « envoi interrompu »).
7. Couper le mode avion, laisser l'application au premier plan 1 minute. *Capture 6* : « Essai P11-02 B » reçu
   **une seule fois** sur le serveur ; « Saisies non envoyées : 0 ».
8. **Session expirée** (facultatif, avec le coordinateur) : saisie hors ligne « Essai P11-02 C », puis révoquer la
   session depuis un poste (« Mes sessions » → fermer les autres sessions), rétablir le réseau, rouvrir. Attendu :
   écran de connexion ; après connexion du même compte, « Essai P11-02 C » part seule. *Capture 7* : journal avec
   « session refusée », « expiration de session : 1 saisie(s) non envoyée(s) conservée(s) », puis l'incident reçu.
9. Si une étape échoue : NE PAS se déconnecter (la déconnexion efface la file), faire une capture du bloc
   « Diagnostic de synchronisation » déplié en entier (journal de l'appareil compris) et transmettre l'heure de
   l'étape ; aucune donnée réelle dans les saisies d'essai.

Critère de clôture : étapes 2 à 7 conformes, sans doublon, avec les captures 1 à 6. Tant que cet essai n'est pas
fait, l'incident du 18-12 reste **ouvert**.

### Limites

- Les autres saisies terrain envoyées en ligne (relevé de compteur, panne, carburant, pesée, étape de mission) gardent
  l'ancien schéma « file seulement après coupure » : même risque résiduel, à traiter dans un lot suivant si l'essai
  iPhone confirme la cause n° 1.
- Une rotation de cookie faite par le serveur dont la réponse est perdue (application suspendue pendant le
  rafraîchissement) conduit toujours à une reconnexion (ADR-003 non affaibli) ; la file est conservée et part après
  reconnexion du même compte.
- Sans Web Locks (iOS antérieur à 15.4), le rafraîchissement n'est pas sérialisé entre onglets et la file n'est pas
  synchronisée (refus fermé existant).

## P12-04 — Généralisation de l'écriture préalable aux autres saisies terrain (19-12-2026)

**Statut : NON QUALIFIÉ TERRAIN.** Seule l'automatisation (Vitest, CI) est livrée. Aucun essai sur appareil réel
(iPhone, Android) n'a été fait dans ce lot ; le protocole P11-02 ci-dessus reste la référence et l'incident du 18-12
reste ouvert tant qu'il n'a pas été rejoué.

**Ce qui change.** Le relevé de compteur, le signalement de panne, la sortie de carburant et le ticket de pesée faits
« en ligne » passent désormais par `submitThroughOutbox` (P11-02), via `lib/offlineFieldSubmit.ts`. Avant, la saisie
n'existait qu'en mémoire jusqu'à la réponse et n'entrait dans la file qu'après une coupure constatée (statut 0) : une
requête pendante puis une application suspendue, ou une session déclarée perdue pendant l'envoi, la faisaient
disparaître (cause n° 1 de P11-02). Aucun second outbox : même file IndexedDB (`offline-outbox`), mêmes fonctions de
mise en file (`queueMeterReading`, `queueBreakdown`, `queueFuelIssue`, `queueWeighingTicket`), même synchronisation
(`syncAccount`, `sendEntry`), même verrou par compte, même journal de l'appareil, même affichage dans « Mes saisies ».
Aucune modification du serveur, d'aucun fichier réservé (schema.d.ts, App.tsx, Layout, styles.css, service worker).

### Éligibilité par formulaire

Critère : la route acceptait DÉJÀ `Idempotency-Key` (journal `FieldReplay`, clé liée au tenant et au compte, corps
empreinté) ET une heure métier différée bornée par une fenêtre serveur existante. Fenêtres citées telles qu'elles
sont dans le code ; ce sont des valeurs de développement, non validées métier par ce lot.

| Formulaire (écran) | Route | Éligible | Raison |
|---|---|---|---|
| Relevé de compteur (fiche véhicule) | `POST /vehicles/{id}/meter-readings` | **Oui** | `Idempotency-Key` + `FieldReplay` ; `read_at` accepté dans `meter_backdate_tolerance` (7 j) |
| Signalement de panne (atelier) | `POST /work-orders` | **Oui** | `Idempotency-Key` + `FieldReplay` ; `reported_at` dans `field_backdate_tolerance` (7 j) |
| Demande de ravitaillement / sortie de carburant | `POST /fuel/issues` | **Oui** | `Idempotency-Key` + `FieldReplay` ; `requested_at` dans la fenêtre existante de 24 h (`fuel/service.py`) |
| Pesée (fiche mission) | `POST /weighing-tickets` | **Oui** | `Idempotency-Key` + `FieldReplay` ; `weighed_at` dans `weighing_backdate_tolerance` (7 j) ; RM-074 inchangée |
| Remise à zéro de compteur | `POST /vehicles/{id}/meter-resets` | Non | Pas d'`Idempotency-Key` ; action motivée réservée, jamais différée (choix existant) |
| Étape de mission | `POST /missions/{id}/events` | Non (inchangé) | Pas d'`Idempotency-Key` : dédup par `client_event_id` et `If-Match` obligatoire. L'envoi en ligne non différé (`deferred: false`, version de l'écran) diffère du rejeu différé (`deferred: true`, version relue, tolérance 12 h, source MOBILE) : l'écrire d'abord dans la file changerait le contrat métier. Le chemin existant (file si hors ligne, si étapes déjà en attente ou si réponse perdue, même `client_event_id`) est conservé |
| Note d'atelier (compte rendu d'OT) | `POST /work-orders/{id}/progress` (NOTE) | Non (inchangé) | `Idempotency-Key` accepté mais aucune heure métier différée, `If-Match` obligatoire ; mécanisme dédié existant (brouillons locaux, envoi explicite, jamais rejoué automatiquement) |
| OT créé depuis une inspection ou une revue de consommation | `POST /work-orders` | Hors périmètre | Actions de bureau, pas des saisies terrain ; non modifiées |

### Comportement attendu (formulaires éligibles)

- Écriture IndexedDB **avant** l'envoi, clé d'idempotence = `operationId` de l'entrée ; corps envoyé identique à celui
  que la synchronisation renverra (même empreinte serveur : un rejeu renvoie la saisie déjà créée).
- **Envoyé** (2xx avec accusé complet) : trace locale retirée, l'écran ouvre ou rafraîchit la saisie enregistrée.
- **En attente** : coupure (statut 0), 401 (session à renouveler, gardée pour son auteur), 408, 429, 5xx,
  `IDEMPOTENCY_IN_PROGRESS`, accusé incomplet, verrou tenu par un autre onglet. Reprise par la synchronisation
  existante (retour du réseau, bouton, minuterie), même clé.
- **Refusé à l'envoi direct** (autre 4xx, conflit 409 compris) : motif serveur affiché dans le formulaire encore
  ouvert ; depuis P12-04b, l'entrée reste marquée « refusée » avec code et motif dans « Mes saisies » (voir
  ci-dessous) ; jamais rejouée.
- **Refusé pendant une reprise** : marquée « refusée » avec code et motif serveur, conservée visible dans « Mes
  saisies » jusqu'à ce que son auteur la retire ; jamais rejouée en boucle.
- Données isolées par compte (`tenantId` + `userId`) : une autre personne ou une autre société ne voit ni n'envoie la
  saisie ; envoi refusé si la session ouverte n'est pas celle de l'auteur.
- Stockage local indisponible : envoi direct seul (comportement antérieur).

### Tests

- `frontend/src/lib/offlineFieldSubmit.test.ts` (48 cas, 12 par formulaire) : persistance avant envoi (entrée
  présente pendant une réponse jamais reçue, clé = en-tête envoyé) ; reprise après coupure avec même clé et même corps
  sur les deux chemins ; 401/429/503 en attente ; 422/409/403 remontés sans rien laisser à rejouer ; refus pendant la
  reprise conservé « refusé » et non rejoué ; accusé reçu ; accusé incomplet jamais « envoyé » ; isolation par compte
  et par société.
- `frontend/src/pages/VehicleRecords.test.tsx` : ordre écriture → envoi dans l'écran, refus affiché et entrée
  conservée « refusée » (P12-04b).
- Parcours terrain Playwright existants (`e2e-field/meter-offline`, `breakdown-offline`) : exécutés par la CI
  uniquement, non lancés localement.

### Limites et décisions pour le propriétaire

- ~~Un refus à l'envoi direct n'est visible que dans le formulaire ouvert~~ : tranché par le coordinateur, corrigé
  par P12-04b (ci-dessous).
- La sortie de carburant a une fenêtre serveur de 24 h, plus courte que la rétention de la file (7 j) : une demande
  restée en attente plus de 24 h sera refusée avec motif à la reprise. Valeur à arbitrer métier, non modifiée ici.
- Étape de mission et note d'atelier non éligibles (voir tableau) : les étendre demanderait une évolution serveur
  (`Idempotency-Key` sur les événements de mission, heure métier sur la note), hors de ce lot.

### P12-04b — Saisie refusée à l'envoi direct conservée « refusée » (19-12-2026)

**Statut : NON QUALIFIÉ TERRAIN** (automatisation seulement, comme P12-04).

**Défaut corrigé.** Lors d'un envoi direct refusé par le serveur (4xx métier : 422, 409, 403…), le motif s'affichait
dans le formulaire ouvert puis l'entrée était retirée de la file : si l'utilisateur fermait le formulaire, aucune trace
ne restait. Décision du coordinateur : la saisie refusée reste visible comme « refusée » avec son motif, comme un refus
reçu pendant une reprise.

**Comportement** (commun à toutes les saisies qui passent par `submitThroughOutbox` : incidents et inspections HSE,
relevé de compteur, panne, carburant, pesée) :

- Le motif serveur s'affiche toujours dans le formulaire ouvert (erreur remontée inchangée).
- L'entrée de la file passe à `rejected` avec `errorCode` et `errorMessage` (motif serveur, limité à 2 000 caractères,
  longueur acceptée à la relecture de la file) ; elle n’est plus retirée. Mécanisme réutilisé tel quel : badge « Refusé par le
  serveur », motif et contenu saisi dans « Mes saisies », compteur « refusée(s) » de la barre d'état, inventaire de la
  déconnexion.
- **Jamais rejouée automatiquement** : la synchronisation ne prend que les saisies en attente.
- **Retirée seulement par une action explicite** de son auteur : bouton « Retirer de la liste » avec confirmation
  (existant), ou déconnexion volontaire après l'inventaire annoncé (existant). Une nouvelle saisie, corrigée puis
  acceptée ou refusée, n'efface pas l'ancienne trace.
- Rétention inchangée et identique aux refus de reprise : à l'expiration de session, une saisie refusée plus vieille
  que 7 jours (date annoncée à l'écran) est supprimée (règle de la section « Tablettes partagées »).
- Aucune donnée supplémentaire : la charge utile était déjà écrite dans la file avant l'envoi (P11-02) ; seul le motif
  serveur s'ajoute, comme pour un refus de reprise. Isolation `tenantId` + `userId` inchangée. Le journal de l'appareil
  consigne `envoi-direct-refuse` avec le seul code d'erreur, sans contenu.
- Aucun changement serveur, aucune migration, aucun fichier réservé.

**Cas dégradé.** Si le stockage local devient indisponible précisément au moment d'écrire « refusée », le motif reste
affiché au formulaire, mais l'entrée demeure « syncing » : quand le stockage revient, la reprise la renvoie **une**
fois avec la même clé, le serveur la juge à nouveau et elle devient « refusée » (aucun doublon possible). Une entrée
« syncing » ne peut pas être retirée (garde existante de `removeEntry`), d'où ce choix.

**Tests** :
`frontend/src/lib/offlineWriteAhead.test.ts` (bloc « P12-04b ») — trace refusée relue depuis IndexedDB après
fermeture du formulaire et conservée à l'expiration de session ; non rejouée par deux reprises ; une saisie suivante
acceptée ne l'efface pas, `removeEntry` de l'auteur la retire ; inspection HSE refusée conservée ; un autre compte ou
la même personne dans une autre société ne la voit pas et ne peut pas la retirer ; cas dégradé ci-dessus.
`frontend/src/lib/offlineFieldSubmit.test.ts` — refus 422/409/403 pour compteur, panne, carburant et pesée : trace
« refusée » avec motif, aucun rejeu, invisible pour un autre compte ou une autre société, retrait explicite.
`HseOffline.test.tsx`, `HseInspectionsOffline.test.tsx`, `VehicleRecords.test.tsx` : l'écran affiche le motif et ne
retire plus l'entrée.

**Limites et décisions pour le propriétaire** :

- Chaque refus direct laisse une trace jusqu'à son retrait : un agent qui corrige et renvoie aussitôt verra un
  compteur « 1 refusée(s) » persistant tant qu'il n'a pas retiré l'ancienne saisie. Pas de retrait automatique après
  une nouvelle saisie acceptée (impossible de prouver localement qu'il s'agit de la même saisie corrigée).
- Le formulaire n'indique pas encore explicitement que la saisie refusée est conservée dans « Mes saisies » (texte
  d'interface non modifié dans ce lot).
- Essai sur appareil réel non fait.
