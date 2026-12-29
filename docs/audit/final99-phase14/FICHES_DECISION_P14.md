# Phase 14 — fiches de décision des 6 règles métier (29-12-2026)

Complète le [suivi P14 § 5](SUIVI_P14_2026-12-25.md#5-décisions-attendues). Chaque fiche décrit le comportement **lu dans le
code** de `main` (rien n'a été exécuté pour ces fiches), les options et une recommandation. Aucune règle n'est modifiée tant
que le propriétaire n'a pas choisi. Effort : ordre de grandeur d'une PR, tests compris.

## D1 — Premier point GPS aberrant

**Constat.** `classify()` (`backend/app/fleet/gps_history.py:232-258`) mesure chaque point par rapport au dernier point
retenu. Le premier point n'a pas de prédécesseur : seul son niveau de précision est contrôlé (≤ 100 m), jamais la vitesse
(150 km/h, l.244-255). Un premier point précis mais faux est gardé, et des points réels qui suivent peuvent être rejetés comme
« saut impossible ». La normalisation (`backend/app/ingestion/normalization.py:240-287`, règle `gps-norm-1`) applique la
même logique. La distance du trajet est calculée à la volée (`distance_km`, l.266-277).

**Options.**
- A. Ne rien changer (premier point toujours cru).
- B. Confirmer le premier point par le suivant : si le deuxième point est incompatible avec le premier mais compatible avec
  le troisième, c'est le premier qui est écarté. Nouvelle version de règle (`gps-norm-2`) : la normalisation se rejoue
  seule depuis le début (`RULE_VERSIONS`, l.64 ; reprise l.520-522), sans autre table à recalculer.

**Recommandation : B.** Aucun test n'impose le comportement actuel. Effort moyen. Risque : rejouer toute la normalisation
GPS (données fictives aujourd'hui, donc sans enjeu avant le premier client).

## D2 — Saut GPS impossible mais annoncé précis

**Constat.** Le moteur d'alertes (`backend/app/fleet/gps_alert_engine.py:95-96`) ouvre les alertes de zone (entrée en zone
interdite, sortie de site) pour toute position assez précise, **sans contrôle de vitesse**. Le contrôle à 150 km/h n'existe
que pour les trajets et la normalisation. Trois ou quatre tests actuels reposent sur des sauts de 7,8 km en 5 à 10 s
(`test_gps_alerts.py:81`, `test_gps_late_state_contract.py:67` et `:95`, `test_gps_site_transfer_and_quality.py:71`).

**Options.**
- A. Garder : toute position précise peut déclencher une alerte (prudence maximale, fausses alertes possibles).
- B. Ne pas ouvrir d'alerte de zone sur un saut impossible ; la position est marquée suspecte et visible. Les tests
  ci-dessus gardent leur assertion d'alerte, avec des positions espacées de façon réaliste ; un nouveau test prouve
  l'absence d'alerte sur un saut impossible.

**Recommandation : B.** C'est une décision de sécurité (une vraie intrusion très rapide, comme une erreur de traceur, serait
ignorée par l'alerte de zone, mais resterait visible dans le trajet) : elle revient au propriétaire et au responsable HSE
du pilote. Effort moyen.

## D3 — Traceur non révoqué lors d'un changement de site

**Constat.** Le rattachement du traceur porte un site (`gps_authenticated_device.py:57-62`). Quand l'engin change de site
(`backend/app/fleet/service.py:259-300`), le rattachement n'est pas modifié : le traceur reçoit ensuite 401
(`gps_tracker_ingest.py:77-86, 111-112`) sans aucun message à l'écran, et, depuis #1140, son silence n'ouvre pas d'alerte
« perte de signal ». L'engin devient invisible sans que personne ne le sache. Aucun test ne couvre ce cas.

**Options.**
- A. Déplacer automatiquement le rattachement vers le nouveau site, dans la même transaction que le changement de site,
  avec trace d'audit.
- B. Révoquer le rattachement et afficher « traceur à réenrôler » sur la fiche de l'engin et dans la tour de contrôle.
- C. Garder, mais afficher un avertissement au moment du changement de site.

**Recommandation : A**, avec un message sur la fiche de l'engin. Le traceur est fixé sur l'engin : il le suit. Effort moyen.
B convient si le propriétaire veut un contrôle humain à chaque transfert.

## D4 — « Mission terminée » malgré des étapes refusées

**Constat.** La fin de mission (`backend/app/dispatch/service.py:674-685`) ne compte que les rotations terminées. Les étapes
refusées par le serveur ne sont pas rattachées à la mission : elles ne figurent que dans le journal d'ingestion (refus
`FIELD_REPLAY`, `backend/app/ingestion/field_replay.py:319-400`) et dans la file du téléphone (`status: "rejected"`). Après
la fin, tout nouvel événement est refusé (l.621-622) : une rotation refusée ne peut plus jamais être ressaisie.

**Options.**
- A. Sur le téléphone : bloquer « Mission terminée » tant que la mission a des étapes refusées non traitées, avec le motif.
- B. Côté serveur : permettre au régulateur de rouvrir une mission terminée (événement audité), pour ressaisir.
- C. A puis B.

**Recommandation : C**, A d'abord (simple, sans changement de règle serveur), B ensuite si le pilote le demande. Effort :
A faible, B moyen (nouvel état, droits, audit).

## D5 — Horloge du téléphone : 5 s pour le carburant, 5 min ailleurs

**Constat.** La demande de ravitaillement (`backend/app/fuel/service.py:1220`) refuse une heure en avance de plus de 5 s ;
même valeur codée en dur l.498, 602, 626, 854 et 936. Le reste de l'application tolère 5 min (`clock_skew_tolerance`,
`backend/app/core/config.py:94`). L'erreur renvoyée (422 sans champ désigné) fait classer la saisie hors ligne en **refus
définitif** au lieu d'une quarantaine (`field_replay.py:99-114`). Un téléphone en avance de 10 s perd sa saisie.

**Options.**
- A. Aligner les 6 endroits sur `clock_skew_tolerance` (5 min) et désigner le champ en erreur, pour la quarantaine.
- B. Garder 5 s (contrôle strict des volumes de carburant), mais désigner le champ pour la quarantaine.

**Recommandation : A.** L'horodatage reste contrôlé par le serveur ; 5 min est déjà la règle partout ailleurs. Effort faible.
Aucun test n'impose 5 s.

## D6 — Seuils du diagnostic prédictif et ancienneté du dernier relevé

**Constat.** Les seuils (`backend/app/maintenance/predictive_readiness.py:86-96`) sont des valeurs de travail non
qualifiées : 365 jours d'historique, 30 cas par symptôme, 10 engins, écart médian entre relevés ≤ 7 jours, 80 % d'engins
réguliers. Un engin est « régulier » d'après l'écart **médian** entre ses relevés (l.251-260) ; l'ancienneté du **dernier**
relevé n'est jamais regardée : un engin relevé chaque semaine puis abandonné reste « régulier ».

**Options.**
- A. Ajouter un âge maximal du dernier relevé (valeur de travail proposée : 14 jours) ; au-delà, l'engin n'est plus régulier.
- B. Garder, en le signalant dans le détail du diagnostic.

**Recommandation : A**, valeur à confirmer par l'exploitant du pilote avec les autres seuils. Effort faible. Les seuils
eux-mêmes ne peuvent être qualifiés qu'avec des données réelles (voir P14-07).

## Récapitulatif

| Fiche | Recommandation | Effort | Qui décide |
|---|---|---|---|
| D1 premier point GPS | B : confirmer par le point suivant | moyen | propriétaire |
| D2 saut impossible | B : pas d'alerte de zone, position suspecte | moyen | propriétaire et HSE |
| D3 traceur et changement de site | A : rattachement déplacé, audité | moyen | propriétaire |
| D4 mission terminée | C : blocage sur le téléphone, puis réouverture | faible, puis moyen | propriétaire et exploitation |
| D5 horloge carburant | A : 5 min et quarantaine | faible | propriétaire |
| D6 prédictif | A : âge maximal du dernier relevé | faible | propriétaire et exploitant |
