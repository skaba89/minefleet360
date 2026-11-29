# Smart Dispatch — contrat du référentiel cartographique minier

Statut au 28 novembre 2026 : modèle DRAFT et boucle de preuve/revue appliqués jusqu'à la
migration 0091 sur `main`. La Phase 10 ajoute la publication `APPROVED` via 0092. La mise en
service opérationnelle (ACTIVE), la suspension et le retrait restent volontairement hors de ce lot.

## Modèle cible

Réutiliser site_location comme référentiel métier des chargements, déchargements, stocks et ponts-bascules. Ne pas dupliquer ces objets. Le modèle actuel ne porte pas de coordonnées. Ajouter un rattachement facultatif et versionné à un nœud cartographique approuvé, sans modifier les anciennes missions.

- mining_route_revision : tenant, site, version, état DRAFT/APPROVED/RETIRED, provenance du relevé, date de validité, auteur et approbateur distincts. Une seule version approuvée courante par site. Publication transactionnelle.
- mining_route_node : tenant, site, révision, identifiant, geometry(Point,4326), précision et provenance. Liaison facultative à site_location.
- mining_route_segment : tenant, site, révision, origine et destination, geometry(LineString,4326), longueur mesurée en mètres, durée de référence positive en secondes, sens explicite, restrictions et provenance. Pas de boucle sur soi.
- mining_route_closure : tenant, site, segment, intervalle temporel, motif HSE, auteur, audit. Fermeture active prioritaire sur tout calcul de route.

FK composites tenant/site/révision ; RLS forcée selon les conventions existantes ; permissions lecture cartographique, gestion brouillon, approbation et fermeture distinctes. Contrôler également les portées site au service. Index GiST sur géométries, B-tree sur les clés de périmètre, index des fermetures actives. Longueur géodésique via geography, jamais en degrés. Géométries valides, non vides, SRID 4326 et extrémités cohérentes avec les nœuds, tolérance à qualifier sur le terrain.

## Sélection d'un graphe

Le serveur choisit la révision approuvée courante pour le tenant et site authentifiés. Exclure les restrictions inconnues, les segments fermés et les classes de véhicule non autorisées. En cas de données contradictoires, refuser le trajet. Ne pas accepter un graphe transmis par le navigateur. Borner la taille du graphe et le temps de calcul ; retourner un résultat indisponible explicite plutôt qu'un itinéraire partiel.

## Raccordement GPS

Réutiliser la lecture GPS existante sous permission fleet.vehicle.read et la sélection autorisée des affectations. Vérifier fraîcheur, précision, provenance et site courant. Projeter sur une piste autorisée uniquement si le rapprochement est non ambigu, dans une tolérance configurée et validée. Ne jamais assimiler la distance à vol d'oiseau à un itinéraire. Un véhicule hors graphe reçoit un ETA indisponible. Les points simulés ne constituent pas une qualification terrain.

La durée de référence dépend du profil véhicule, de la charge, du sens et des conditions de piste. Aucun calcul ne doit inciter au dépassement d'une limitation de vitesse. La durée et la distance doivent provenir du trajet autorisé complet, y compris le raccordement du véhicule. Conserver la provenance, la révision et l'instant du calcul ; revérifier les fermetures et l'éligibilité lors de la validation humaine. Pas d'affectation automatique.

## Gates avant mise en service

1. Inventaire migrations, contraintes site_location, conventions PostGIS et permissions.
2. Migration additive et tests upgrade/downgrade en base isolée ; aucune donnée réelle par défaut.
3. Tests PostgreSQL RLS, FK inter-sites/inter-tenants, publication concurrente, géométries invalides, fermeture et restrictions.
4. Tests service et API (401/403/404, pagination, limites, absence de fuite), UI cartographique et non-régression GPS/dispatch.
5. Essais terrain : relevés approuvés, restrictions réelles, erreur ETA mesurée par profil et trajet, validation responsable exploitation/HSE.
6. Activation explicite par site, désactivée par défaut ; plan de désactivation et rollback testé.

Aucune promesse d'ETA précis ou de navigation sécurisée avant ces preuves. Cette note ne constitue pas un référentiel opérationnel.

## Prévalidation d’un brouillon

Le service interne `inspect_draft_readiness` lit la révision DRAFT d’un site actif avec la permission
`dispatch.location.read`. Une instruction PostgreSQL rassemble les nœuds, les tronçons, les longueurs
sphéroïdales PostGIS, les restrictions et les catégories actives. La tolérance de levé en mètres est
explicite, finie et positive ou nulle. Une révision vide produit un constat distinct d’une révision
introuvable. Un dépassement de capacité interrompt la lecture avant toute conclusion partielle
(1 000 nœuds, 1 000 tronçons, 1 000 catégories actives par tronçon, 10 000 associations au total).

Les constats décrivent les données visibles au début de la lecture. Une modification validée après cet
instant impose une nouvelle inspection. L’étape suivante consiste à conserver le rapport, les références
de ses entrées et sa tolérance pour que les responsables technique et HSE puissent examiner la même version.

## Exposition HTTP de l'aperçu (Phase 8)

`GET /sites/{site_id}/mining/revisions/{revision_id}/route-preview` expose
`preview_draft_route` sous `dispatch.readiness.read` : origine, destination,
`departure` et `horizon` (fenêtre bornée à 92 jours, fuseau obligatoire,
origine ≠ destination). La réponse est `found=true` avec la séquence complète
de nœuds, de tronçons, la distance et la durée, ou `found=false` **sans aucune
donnée partielle**. Un `vehicle_id` facultatif résout côté serveur le dernier
profil technique ingéré d'un véhicule garé sur le site demandé (Phase 9) :
l'évaluation des restrictions échoue alors fermé — tronçon sans politique
explicite, masse non vérifiée, gabarit ou pente incompatibles, catégorie non
autorisée. Un véhicule d'un autre tenant est indiscernable d'un véhicule
inconnu (404), un véhicule garé ailleurs est un refus de permission (403),
l'absence de preuve technique est une référence insoluble (422). L'aperçu reste
advisory : jamais une autorisation opérationnelle ni un calcul d'ETA contractuel.

## Publication d'une preuve approuvée (Phase 10)

`POST /sites/{site_id}/mining/revisions/{revision_id}/readiness-reports/{report_id}/publish`
est réservé à `DIRECTION` sous `dispatch.readiness.publish`. La transition atomique
`DRAFT → APPROVED` exige : rapport sans anomalie, décisions `TECHNICAL` puis `HSE`
approuvées, qualification de tolérance toujours courante, empreinte des preuves inchangée
et quatre acteurs distincts (auteur, relecteur technique, relecteur HSE, publieur).

La base revérifie les invariants et inscrit le rapport, le publieur et l'instant de publication.
Un audit `mining_route_revision.approve` est écrit dans la même transaction. Une révision
APPROVED devient immuable : nœuds, segments, restrictions et catégories autorisées ne
peuvent plus être ajoutés, modifiés ou supprimés. Elle reste consultable dans l'aperçu pour
examen. APPROVED signifie « preuve technique publiée », pas « réseau autorisé en opération » ;
l'activation ACTIVE doit faire l'objet d'un lot et d'un gate terrain séparés.

## Exposition HTTP des qualifications de tolérance (Phase 11)

La boucle readiness est désormais fermée sur HTTP : sans cette surface, aucune
qualification ne pouvait être proposée ni approuvée depuis l'API, et la saisie
d'un rapport — qui exige une qualification APPROVED courante, elle-même
condition de la publication (Phase 10) — restait alimentable uniquement par
SQL direct.

- `POST /sites/{site_id}/mining/tolerance-qualifications` (201, `readiness.record`) :
  proposition PROPOSED portant la preuve complète du levé — source, méthode,
  précision d'instrument, date (passée obligatoire), version du référentiel,
  justification et responsable du levé. Audité `mining_tolerance_qualification.propose`.
- `GET /sites/{site_id}/mining/tolerance-qualifications` (200, `readiness.read`) :
  liste historique d'un site, tous statuts, plus récentes d'abord — un rapport ne
  peut référencer qu'une qualification APPROVED, mais l'historique reste visible
  (les rapports existants conservent leur rattachement).
- `POST …/{qualification_id}/approve` (200, `readiness.approve`) : quatre yeux —
  le proposeur et le responsable du levé sont refusés (422
  `SELF_APPROVAL_FORBIDDEN`), une double approbation est un conflit (409).
- `POST …/{qualification_id}/retire` (200, `readiness.record`) : retrait
  historique — les rapports existants gardent leur rattachement, les nouveaux
  sont refusés (409) tant qu'une autre qualification n'est pas référencée.

Isolation : une qualification d'un autre tenant est indiscernable d'une
qualification inconnue (404) ; pour un persona de portée SITE, un site étranger
est d'abord refusé par la portée (403). Le premier accès SQL de chaque route est
filtré par tenant, avant toute écriture et tout audit.

## Écran /mine : qualifications et relevés (Phase 12)

La boucle readiness devient pilotable depuis l'UI sous `dispatch.readiness.*`
(permissions générées, jamais codées en dur) :

- **Liste des qualifications** du site (tous statuts) avec statut, tolérance,
  source, méthode, précision, date du levé et référentiel ; actions par ligne :
  « Approuver » (PROPOSED, `readiness.approve`) et « Retirer » (PROPOSED ou
  APPROVED, `readiness.record`).
- **Proposition** (`readiness.record`) : formulaire complet de la preuve du
  levé — tolérance, source, méthode, précision, date du jour ou passée,
  référentiel, justification — et **sélecteur du responsable du levé** alimenté
  par `GET /sites/{site_id}/mining/surveyors` (collègues actifs du tenant) :
  `GET /users` reste réservé à l'identité (TENANT_ADMIN, HR), les proposeurs ne
  l'ont pas.
- **Enregistrement d'un relevé** (`readiness.record`, levé en brouillon) :
  sélecteur restreint aux qualifications APPROVED, tolérance préremplie depuis
  la qualification choisie — le serveur exige l'égalité exacte.

Les quatre yeux restent service-enforced : l'UI ne fait que traduire les
contrats ; un contournement côté client est refusé par le serveur.
