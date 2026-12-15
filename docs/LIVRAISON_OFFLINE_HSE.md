# Livraison — déclaration d'incident HSE hors ligne (premier parcours offline de bout en bout)

Branche `feature/offline-hse-sync`. Lot 4 du plan « réseau faible » (`docs/ROADMAP.md`) : première écriture métier
synchronisable. Pas de migration : la table `idempotency_record` (0039) est réutilisée.

## Parcours

1. Le dispatcher, l'atelier, le carburant ou le HSE ouvre l'application. Avec réseau : écran HSE habituel.
   Sans réseau au démarrage : si un **profil terrain** a été mémorisé lors d'une session précédente, l'application
   ouvre le **mode hors ligne restreint** (déclaration d'incident et file d'attente seulement).
2. La déclaration est enregistrée dans l'outbox IndexedDB (`/hse/incidents` est la seule route activée).
3. L'écran affiche « En attente de synchronisation ».
4. Au retour du réseau (événement `online`), toutes les 30 s tant qu'il reste des opérations, ou sur
   « Synchroniser maintenant », la file est envoyée **dans l'ordre de saisie**, sous verrou Web Locks exclusif
   par compte (un seul onglet envoie).
5. Chaque envoi est une requête authentifiée normale (`Authorization` en mémoire, cookie de rafraîchissement) :
   le serveur revérifie la permission `hse.incident.report`, le site actif dans la portée et l'engin.
6. `Idempotency-Key = operationId` : la clé est liée au tenant **et** au compte, le corps est empreinté (SHA-256)
   et la clé est finalisée dans la même transaction que l'incident. Un rejeu renvoie l'incident d'origine
   (`Idempotency-Replayed: true`) ; un corps différent sous la même clé est refusé (`IDEMPOTENCY_KEY_REUSED`).
7. L'écran affiche « Synchronisé — HSE-000123 » seulement après une réponse 2xx portant la référence serveur.

Envoi direct en ligne : la clé est générée avant l'envoi. Si la réponse se perd, la déclaration part dans la file
avec la **même** clé : le rejeu renvoie l'incident déjà créé (testé par E2E en coupant la réponse).

## Traitement des réponses

| Réponse | Effet |
|---|---|
| 2xx | « Synchronisé » + référence serveur |
| coupure, 429, 5xx | reste en attente, nouvel essai différé (backoff plafonné à 60 s, ou `Retry-After` s'il est plus long) ; la passe s'arrête pour préserver l'ordre |
| 409 `VERSION_CONFLICT` sur une étape de mission | version relue et étape représentée, 5 fois au plus : elle n'a pas encore été jugée |
| 401 (après échec du rafraîchissement) | reste en attente, « reconnectez-vous » ; la passe s'arrête |
| 403, 404, autres 409, 422 | refus définitif affiché avec motif ; l'opération n'est jamais renvoyée ; la file continue |

## Suivi depuis toutes les pages (FINAL99 P07-B)

L'en-tête indique les saisies à envoyer et refusées, et mène à `/mes-saisies`. Tant qu'une page de l'application est
ouverte avec du réseau, la file part toutes les 15 secondes, même si l'agent a quitté l'écran de saisie. Navigateur
fermé, rien ne part : il faut rouvrir l'application. Un refus n'est jamais résolu automatiquement ni écrasé : l'agent
relit sa saisie, la refait si nécessaire, puis la retire après confirmation.

Appareil partagé : corrigé par le lot 14 (FINAL99 phase 7) ; l'expiration ou la déconnexion d'un compte ne touche plus
les saisies des autres comptes. Politique complète : `docs/OFFLINE_FIELD_ACCEPTANCE.md`, section « Tablettes partagées ».

## Sécurité et données locales

- Aucun jeton dans IndexedDB ni dans le profil terrain ; la charge passe le garde-fou des champs sensibles.
- Opérations filtrées par (espace, compte) à la lecture **et** à l'envoi ; aucune reprise sous un autre compte.
- **Changement assumé vs PR #296** : à l'**expiration** de session, les déclarations *en attente* du compte qui
  expire sont conservées (une purge totale détruirait des déclarations de sécurité), ainsi que les saisies *refusées*
  (FINAL99 P07-B) : leur contenu reste lisible pour être ressaisi. Tout le reste est purgé, et tout ce qui dépasse
  7 jours parmi les saisies **déjà tentées** ; l'écran annonce cette date. Une saisie **jamais tentée** n'est jamais
  purgée par cette règle (décision déléguée D-DEL-15a, voir la dernière section). La **déconnexion volontaire** purge toutes les saisies **du compte qui se
  déconnecte**, après un avertissement listant ses déclarations non envoyées ; depuis le lot 14, celles des autres comptes
  de l'appareil restent en place (voir « Tablettes partagées » dans `docs/OFFLINE_FIELD_ACCEPTANCE.md`).
- Profil terrain (`localStorage`) : espace, identifiant de compte, nom affiché, fuseau, sites où le compte peut
  déclarer. Pas d'e-mail ni de jeton. Supprimé à la déconnexion volontaire. Il ne donne aucun accès serveur.

## Vérifications exécutées

- Backend `tests/test_hse.py` : rejeu unique sans nouvel événement, clé liée au compte, clé réutilisée avec un autre
  corps, rôle retiré avant synchronisation (refus, rien créé), rollback d'un échec métier sans clé bloquée, clé
  malformée.
- Vitest : moteur de synchronisation (`hseOfflineSync.test.ts`, 16 cas : 2xx, coupure, 429/5xx, 403/409/422, 401,
  délai, reprise d'un envoi interrompu, autre compte, accusé incomplet, deux onglets, absence de Web Locks), écran
  (`HseOffline.test.tsx`), expiration de session (`AuthContext.test.tsx`).
- Playwright `e2e-field/hse-offline.spec.ts` sur build de production + service worker, **Chromium et émulation
  Android Pixel 7** : déclaration sans réseau puis synchronisation unique, réponse perdue sans doublon, deux onglets,
  ouverture de l'application sans réseau puis reconnexion, avertissement à la déconnexion. Ajouté au workflow
  `e2e-isolation`.

Défaut corrigé au passage : sur téléphone, le bandeau fixe « Mode hors ligne » masquait le bouton d'envoi des
formulaires en bas de page.

## Limites

- Essai sur **appareil Android réel** et réseau mobile instable non réalisé (émulation uniquement).
- Pas de synchronisation en arrière-plan quand l'application est fermée (Background Sync non utilisé) : la file part
  à la prochaine ouverture avec réseau.
- Sélection d'engin indisponible hors ligne (liste non mise en cache) ; photos non prises en charge.
- Si le rôle d'un utilisateur change pendant qu'il est hors ligne, le profil terrain reste celui de la dernière
  session jusqu'au retour du réseau ; le serveur refuse alors les déclarations non autorisées.

## Extension aux inspections HSE — tranche 1 : contrat serveur idempotent (16 novembre 2026)

Prérequis de la file hors ligne des inspections (phase 3 de la mission « validation terrain ») :
`POST /hse/inspections` accepte désormais `Idempotency-Key` avec **exactement** le contrat des incidents —
clé liée au tenant **et** au compte, corps empreinté (SHA-256), clé finalisée dans la transaction de
l'inspection, rejeu → inspection d'origine + `Idempotency-Replayed: true`, corps différent →
`IDEMPOTENCY_KEY_REUSED`. Sans clé, le comportement est inchangé. Pas de migration (table `idempotency_record`).

Garanties testées (`backend/tests/test_hse_inspections.py`) : création unique au rejeu, **aucun numéro
consommé** ni second événement d'audit `hse.inspection.create` ; clé d'un autre compte sans effet ; échec métier
(engin hors site) sans clé bloquée ; **modèle de checklist désactivé pendant l'attente du réseau** → refus
définitif `REFERENCE_NOT_FOUND`, rien n'est créé ; rôle retiré avant synchronisation → 401/403, rien n'est créé ;
clé malformée → 422.

Reste (tranches suivantes) : mise en cache des modèles actifs et des engins du site dans le profil terrain,
file IndexedDB + écran hors ligne des inspections (réutilisation du moteur `hseOfflineSync`), E2E Chromium +
émulation Android, puis essai sur appareil réel (`docs/qa/PROTOCOLE_ESSAI_ANDROID_REEL.md`). Les photos de
preuve restent en ligne uniquement.

## Extension aux inspections HSE — tranche 2 : file hors ligne côté application (16 novembre 2026)

- `/hse/inspections` rejoint la liste blanche de la file IndexedDB (`offline-outbox.ts`), avec `/hse/incidents`.
- Le moteur (`hseOfflineSync.ts`) envoie chaque opération vers sa route et n'accepte comme accusé de réception
  que l'identifiant et la référence serveur de cette route (`hse_inspection_id` + `INS-000123`). Inspections et
  déclarations partagent la file, l'ordre de saisie, le verrou Web Locks par compte et la politique de rejeu.
- Formulaire d'inspection : clé d'idempotence générée **avant** l'envoi ; hors ligne → file (« Enregistrer sur
  l'appareil ») ; réponse perdue (`status 0`) → file avec **la même clé** ; refus serveur → jamais mis en file.
- Libellé local `summary` (nom et version de la checklist) pour l'affichage de la file : **jamais envoyé** (schéma
  strict côté API).
- La page Inspections affiche et synchronise la file (lien « Ouvrir » vers `/hse/inspections/<id>`).

Vérifications : Vitest 275/275 (10 nouveaux, dont 6 qui échouent sans l'implémentation), `tsc` OK ; E2E
`e2e-field/hse-inspection-offline.spec.ts` (Chromium + émulation Android) : saisie hors ligne puis
synchronisation unique, réponse perdue sans doublon — exécutés en CI uniquement.

Limites de cette tranche : la checklist et les engins doivent avoir été chargés **avant** la coupure (coupure en
cours de session). L'ouverture de l'application sans réseau pour une inspection (modèles et engins mis en cache
dans le profil terrain) est la tranche 3. Photos : en ligne uniquement. Appareil Android réel : non essayé.

## Extension aux inspections HSE — tranche 3 : ouverture de l'application sans réseau (16 novembre 2026)

- **Kit d'inspection hors ligne** (`lib/offlineInspectionKit.ts`, `localStorage`, clé
  `minefleet-field-inspection-kit-v1`) préparé à l'ouverture de la page Inspections **en ligne** : sites où le
  compte a `hse.inspection.perform` (10 au plus), checklists **actives** (définitions seulement), engins de ces
  sites (identifiant + numéro de parc, seulement si `fleet.vehicle.read`). Mêmes requêtes et même cache que le
  formulaire en ligne.
- **Données locales — changement assumé** : le profil terrain restait sans donnée métier ; le kit ajoute des
  définitions de checklists et des numéros de parc. **Aucune donnée personnelle, aucun jeton.** Garde-fous : champs
  copiés un à un (rien d'inattendu ne transite), bornes (50 sites, 50 checklists, 100 points, 1 000 engins),
  validation stricte à la relecture, **lié au compte et à l'espace**, ignoré au-delà de **7 jours** ou s'il est daté
  dans le futur, **supprimé à la déconnexion volontaire** (conservé à l'expiration de session, comme le profil
  terrain).
- **Mode hors ligne restreint** : si un kit valide existe pour le compte, « Réaliser une inspection » s'ajoute à la
  déclaration d'incident ; même libellés et mêmes règles que le formulaire en ligne ; engins filtrés par site ;
  l'inspection part dans la file commune et se synchronise après reconnexion.
- Le serveur revérifie tout à la synchronisation : permission, site, **modèle toujours actif** (un modèle désactivé
  entre-temps → refus définitif affiché), engin du site.

Vérifications : Vitest 287/287 (12 nouveaux ; les 3 tests de capacité échouent sans l'implémentation), `tsc` OK ;
E2E (Chromium + émulation Android) : préparation en ligne, rechargement sans réseau, inspection en mode restreint,
reconnexion, synchronisation unique — exécuté en CI uniquement.

Limites : le mode hors ligne restreint ne s'ouvre que pour un compte qui a aussi un profil terrain (droit de
déclarer un incident sur au moins un site) ; un compte qui ne peut qu'inspecter n'en bénéficie pas encore.
Photos en ligne uniquement. Appareil Android réel non essayé (`docs/qa/PROTOCOLE_ESSAI_ANDROID_REEL.md`).

## Extension aux relevés de compteur — phase 4, premier parcours hors HSE (17 novembre 2026)

- **Serveur** : `POST /vehicles/{vehicle_id}/meter-readings` accepte `Idempotency-Key`. L'empreinte du corps
  inclut l'engin. La clé est finalisée dans la transaction du relevé. Un rejeu renvoie le relevé d'origine
  (`Idempotency-Replayed: true`) après revérification des droits et du périmètre. Même clé avec un autre contenu
  ou un autre engin : `IDEMPOTENCY_KEY_REUSED`. Un refus métier (baisse, progression invraisemblable,
  antériorité) annule la réservation de la clé.
- **Application** : la route est ajoutée à la liste blanche de l'outbox. L'engin voyage dans la charge utile
  locale, jamais dans le corps envoyé, et son identifiant est vérifié avant de construire l'URL. Le formulaire
  « Nouveau relevé » met le relevé en file sans réseau, ou si la réponse se perd, avec la même clé. La file
  s'affiche et se synchronise depuis la fiche engin.
- **Exclus** : la remise à zéro du compteur (action motivée et réservée) n'est jamais différée hors ligne.
- **Limites** :
  - le relevé doit être synchronisé dans les 7 jours (tolérance serveur `meter_backdate_tolerance`, égale à la
    rétention de l'outbox) ;
  - un relevé saisi en ligne entre-temps avec une heure postérieure fait refuser le relevé différé
    (`before_last_reading`, visible dans la file) ;
  - l'ouverture de l'application sans réseau pour un relevé n'est pas couverte (le kit terrain ne contient pas
    les engins pour ce parcours).
- **Tests** :
  - pytest `tests/test_meter_reading_offline.py` : rejeu unique, audit unique, clé réutilisée, autre engin,
    rejet sans consommation de la clé, clé par compte, droits ;
  - Vitest : envoi vers l'URL de l'engin, URL forgée refusée, mise en file hors ligne, réponse perdue, refus
    métier non mis en file ;
  - Playwright `e2e-field/meter-offline.spec.ts` : coupure puis synchronisation unique, réponse perdue sans
    doublon.
- **Non fait** : essai sur un téléphone Android réel en réseau intermittent.

## Extension aux signalements de panne — phase 4 (17 novembre 2026)

- **Serveur** :
  - `POST /work-orders` accepte `Idempotency-Key`, sur le même modèle que les autres saisies terrain. La clé est
    finalisée dans la transaction de l'OT. Un rejeu renvoie l'OT d'origine et sa référence ; la même clé avec un
    autre contenu donne `IDEMPOTENCY_KEY_REUSED`.
  - Nouveau champ facultatif `reported_at`, l'heure du constat, accepté entre maintenant − 7 jours
    (`field_backdate_tolerance`) et maintenant + la tolérance de dérive d'horloge. Sans lui, le comportement est
    inchangé (heure de réception). Les indicateurs de fiabilité utilisent ainsi l'heure réelle de la panne.
- **Application** :
  - le formulaire « Signaler une panne » met le signalement en file sans réseau, ou si la réponse se perd, avec
    la même clé ;
  - la file s'affiche et se synchronise depuis la page Atelier ;
  - une panne bloquante saisie hors ligne affiche un avertissement : l'immobilisation et la suspension de
    mission ne prennent effet qu'à la synchronisation, il faut donc prévenir le répartiteur par radio.
- **Limites** :
  - la liste des engins doit avoir été chargée avant la coupure : l'ouverture de l'application sans réseau
    n'est pas couverte ;
  - l'engin est immobilisé à la synchronisation et non à l'heure du constat.
- **Tests** :
  - pytest `tests/test_breakdown_offline.py` : rejeu unique avec l'heure du constat, immobilisation, audit
    unique, clé réutilisée, tolérance, rejet sans consommation de la clé, clé par compte, droits, autre site ;
  - Vitest : envoi vers `/work-orders` ;
  - Playwright `e2e-field/breakdown-offline.spec.ts` : coupure puis synchronisation unique, réponse perdue sans
    doublon.
- **Non fait** : essai sur un téléphone Android réel.

## Checklist de prise de poste par le conducteur (18 novembre 2026)

Décision du propriétaire du projet : le conducteur réalise lui-même la checklist « Prise de poste », sur son site.

- **Matrice** : `DRIVER: [SITE]` ajouté à `hse.inspection.perform`. Aucun autre droit n'est ajouté ; en
  particulier, pas de `hse.inspection.read`, donc pas de lecture des inspections, y compris les siennes.
- **Restriction côté serveur** (`pre_shift_only`), quand le droit ne vient que du rôle DRIVER :
  - la liste des modèles ne contient que les checklists `PRE_SHIFT` ;
  - une inspection sur un autre modèle → `REFERENCE_NOT_FOUND`, indiscernable d'un modèle inexistant ;
  - les preuves ne se joignent qu'à ses propres inspections → 404 sinon.
- **Hors ligne** : le parcours d'inspection hors ligne existant s'applique tel quel (outbox, kit, rejeu
  idempotent). Le kit ne contient pas d'engins pour le conducteur, qui n'a pas de lecture du parc.
- **Limite** : l'inspection n'est pas rattachée à l'engin du conducteur. Le rattachement automatique à son
  affectation en cours reste à faire.
- **Tests** : `tests/test_hse_driver_pre_shift.py`.

## Avancement des missions hors ligne (18 novembre 2026)

Décisions du propriétaire du projet : une étape est rejouée si l'état de la mission le permet ; l'antidatage
admis pour une saisie différée est de 12 h, et l'étape est marquée comme différée.

- **Serveur** (`POST /missions/{id}/events`) :
  - `deferred: true` est admis pour l'avancement seulement (départ, arrivée au chargement, chargement terminé,
    arrivée au déchargement, déchargé, fin). Il exige `client_event_id` et `occurred_at`. L'antidatage est porté
    à 12 h (`mission_offline_backdate_tolerance`) au lieu de 15 min. L'événement est enregistré avec la source
    `MOBILE` et l'audit porte `deferred: true`.
  - `expected_vehicle_assignment_id` : une mission réaffectée entre-temps refuse l'étape
    (`MISSION_STATE_INVALID`, `reason: reassigned`).
  - Transition, ordre chronologique et échéances restent vérifiés comme en ligne. Le rejeu d'un même
    `client_event_id` ne crée aucun doublon (RM-084).
- **Application** :
  - sans réseau, ou quand d'autres étapes de la mission sont déjà en attente, l'étape est mise en file avec son
    heure réelle ;
  - l'écran propose les étapes suivantes à partir de l'état projeté ;
  - suspension, réaffectation et annulation restent en ligne et sont masquées tant que la file de la mission
    n'est pas envoyée ;
  - à l'envoi, la version courante est relue (`If-Match`). Le serveur applique ou refuse : le refus est visible
    dans la file, jamais forcé.
- **Limites** :
  - une étape refusée entraîne en général le refus des étapes suivantes de la même mission (visibles et à
    ressaisir) ;
  - l'ouverture de l'application sans réseau sur une mission non chargée n'est pas couverte.
- **Tests** :
  - pytest `tests/test_mission_events_offline.py` : tolérance hors ligne appliquée (bornes réduites par configuration), marquage `MOBILE`, en ligne refusé, rejeu
    sans doublon, audit, au-delà de la tolérance refusé, défaut 12 h, réaffectation, état incompatible, suspension non différable, identifiant
    obligatoire ;
  - Vitest : projection, sélection de la file, envoi avec relecture de version, URL forgée ;
  - Playwright `e2e-field/mission-offline.spec.ts`.

## Rétention des saisies jamais tentées et stockage persistant (décisions déléguées D-DEL-15, 15 décembre 2026)

- **Jamais tentée = jamais supprimée par l'expiration (D-DEL-15a).** Une saisie est « jamais tentée » quand aucun
  envoi n'a été essayé : état `pending`, `attempts = 0`, aucun code d'erreur, aucune échéance de rejeu (`retryAt`),
  aucun accusé serveur. Le test est lu sur les champs existants (`neverAttempted` dans
  `frontend/src/lib/offline-outbox.ts`) : **aucune montée de version IndexedDB**. À l'expiration de session, une telle
  saisie est conservée quel que soit son âge mesuré à l'horloge de l'appareil (heure en retard, en avance ou corrigée).
  Toute trace d'envoi (essai compté, état `syncing` laissé par un onglet fermé en plein envoi, erreur, échéance) en fait
  une saisie tentée : elle garde la règle des 7 jours (#990). La déconnexion volontaire (purge par compte, #1004) est
  inchangée : elle efface toutes les saisies du compte, jamais tentées comprises, après avertissement. L'écran
  « Mes saisies » l'annonce : « Jamais encore envoyé : conservé sur l'appareil jusqu'à son envoi ; effacé seulement à
  la déconnexion. »
- **Conséquence connue.** Une saisie jamais tentée et ancienne part à la reconnexion ; le serveur garde ses propres
  bornes (par exemple la tolérance d'antidatage d'un relevé de compteur, 7 jours) : un refus est alors visible dans la
  file, avec le contenu à ressaisir, puis la saisie suit la règle des saisies tentées. Une saisie reprise de la
  quarantaine repart avec `attempts = 0` : elle est traitée comme jamais tentée (sens prudent : conservée).
- **Stockage persistant demandé (D-DEL-15b).** Au premier enregistrement d'une saisie hors ligne, l'application
  demande une fois au navigateur de ne pas effacer de lui-même les données du site (`navigator.storage.persist()`,
  `frontend/src/lib/offlineStoragePersistence.ts`). La demande n'est jamais attendue par la saisie : API absente, refus,
  erreur ou absence de réponse, la saisie est déjà enregistrée. Le résultat (`granted`, `denied`, `unavailable`) est
  consigné sur l'appareil (clé `minefleet-storage-persistence`, aucune donnée personnelle) et affiché avec la file
  locale. Le navigateur décide seul, selon ses propres critères (non observés sur les appareils du terrain) ; un refus n'empêche rien mais laisse le navigateur libre de nettoyer le site s'il manque de place.
- **Règle de déploiement : ne jamais livrer une version dont la version IndexedDB est plus basse que celle des
  appareils.** La file `minefleet-field-outbox-v1` est en version **2** depuis #1004 (magasin de quarantaine). Un
  navigateur refuse d'ouvrir une base avec une version inférieure (`VersionError`) : une application plus ancienne
  (retour arrière d'interface vers une version antérieure à #1004, ancien service worker) ne verrait plus la file, ne
  pourrait ni l'envoyer ni enregistrer de nouvelle saisie hors ligne. Tout retour arrière d'interface doit donc garder
  une version IndexedDB au moins égale à la plus haute déjà livrée ; toute montée future doit être additive et
  testée (montée depuis chaque version précédente, voir `migrateLegacy`).
- **Tests** : Vitest `src/lib/offlineRetention.test.ts` (8 tests), `src/lib/offlineStoragePersistence.test.ts`
  (10 tests), `src/lib/offline-outbox.test.ts` et `src/pages/HseOffline.test.tsx` (affichage).
