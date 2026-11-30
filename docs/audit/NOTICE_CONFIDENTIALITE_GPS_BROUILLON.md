# Notice de confidentialité GPS/salariés — BROUILLON DE TRAVAIL (pour le juriste)

> **STATUT : BROUILLON NON VALIDÉ — aucun article de loi cité, aucune durée fixée.**
> Ce document prépare le prérequis GO pilote n° 1 (`docs/qa/GO_NO_GO.md` : « notice de
> confidentialité GPS/salariés et conditions validées par un professionnel du droit guinéen ») et
> répond au point Q6 du dossier de décision `docs/audit/LEDGER_BRUT_RETENTION_OPTIONS.md` (#627).
> **Le juriste rédige la version opposable** ; ce brouillon fournit la matière factuelle exacte du
> système (données réellement collectées, mécanismes réellement en place) pour qu'il n'ait pas à
> creuser le code. Les durées et bases légales restent **volontairement vides** — elles dépendent
> des décisions Q1-Q7 et sont renvoyées au dossier #627.

## 1. Parties et objet

- Responsable de traitement : **la société utilisatrice du système** (tenant) — le logiciel
  MineFleet360 n'est pas responsable de traitement, il est l'outil de la société.
- Personnes concernées : conducteurs et personnel mobile de la société utilisatrice.
- Objet : information des personnes sur la collecte de données de télémétrie véhicule liées à leur
  activité de conduite.

## 2. Données réellement collectées par le système (inventaire exact, issu du code)

| Donnée | Source | Précisions factuelles |
|---|---|---|
| Positions GPS horodatées | traceur (`POST /gps/telemetry`) | horodatage du traceur **jamais corrigé** par le système (retard → politique « la mesure la plus récente fait foi » ; futur → **quarantaine tracée**, migration 0094) |
| Drapeaux de qualité | calculés à l'ingestion | `late` / `clock_skew_suspect` (seuils configurables) — requêtables (`late IS NOT TRUE`) |
| Identifiant traceur + secret par traceur | ingestion | jeton composite opaque, secret révocable |
| Relevés de compteur, signalements, incidents, inspections HSE | saisie terrain | hors ligne possible (outbox, idempotence) |
| Itinéraires miniers et profils techniques | saisie + validation 4 yeux | publication avec gel du graphe |
| Journaux d'audit applicatif | chaque écriture sensible | traçabilité des accès et décisions |

**Ce que le système ne collecte pas** : audio, vidéo (aucune télématique vidéo), biométrie, données
de santé, géolocalisation du téléphone personnel du conducteur (la position vient du **traceur du
véhicule**, pas du téléphone ; le transport différé téléphone n'existe qu'après partage activé par
le site — `Require(fleet.gps.share)` — et porte des positions de véhicule).

## 3. Finalités (à valider par le juriste)

1. Sécurité des personnes et des biens (localisation en cas d'incident, zone interdite).
2. Planification et suivi d'activité opérationnelle (fraîchette des positions, itinéraires miniers).
3. Preuve d'intégrité des enregistrements (horodatages non corrigés, journaux d'audit).

## 4. Bases légales — À COMPLÉTER PAR LE JURISTE (renvoi #627 Q1)

[Vide volontairement : le juriste cite les textes applicables (Loi L/2016/037/AN du 26 juin 2016 ou
texte successeur) et tranche entre intérêt légitime et consentement. Le consentement écrit des
conducteurs est déjà prévu par le protocole pilote (document signé archivé hors application,
référence notée au journal) — sa suffisance est une question Q1 du dossier #627.]

## 5. Durées de conservation — À FIXER PAR LE JURISTE (renvoi #627 Q2/Q3)

[Vide volontairement. Factuel : la conservation des positions suit une fenêtre glissante applicative ;
le ledger brut éventuel n'est **pas déployé** tant que la durée n'est pas décidée — le DDL candidat
prévoit une purge par âge tracée, désactivée tant que le setting n'est pas fixé.]

## 6. Destinataires et hébergement — À CONFIRMER (renvoi #627 Q5)

[Vide volontairement. Factuel : l'environnement de recette est hébergé en France (OVH) ; la cible
de production est à décider. La transmission vers un hébergement hors Guinée et ses clauses
relèvent du juriste.]

## 7. Droits des personnes et procédures réelles disponibles

- **Accès / rectification** : journal d'audit applicatif consultable par les rôles habilités.
- **Effacement** : mécanique prévue dans le DDL candidat (#627) = effacement logique puis purge
  physique à l'échéance, **tracée** ; jamais de réécriture d'horodatage (la correction d'un
  horodatage détruirait la preuve d'intégrité — compromis à valider par le juriste, cf. Q4).
- Réclamation : [contact à désigner par la société utilisatrice + autorité de protection si
  identifiée par le juriste].

## 8. Information spécifique de conduite et consentement

- Le conducteur est informé qu'un traceur équipe le véhicule conduit (présence du matériel).
- Le consentement écrit (document signé archivé hors application) reste la procédure du protocole
  pilote — sa forme et sa suffisance sont l'objet de la question Q1 (#627).

## 9. Ce que le juriste doit rendre pour passer du brouillon à la notice opposable

1. Bases légales avec articles cités (§4).
2. Durées effectives par catégorie de données (§5) — et réponse Q2/Q3 du dossier #627.
3. Clauses d'hébergement hors Guinée (§6) et Q5.
4. Compromis horodatage/effacement validé (§7) et Q4.
5. Contacts et autorité compétente (§7, §8).
