# Registre unique FINAL99 — Claude Code / Codex

Coordinateur unique de ce document : l'agent principal de la session en cours (Claude Code le 13 décembre 2026). Un seul agent le modifie à la fois. Il ne remplace ni `MINEFLEET360_PROGRESS.md` ni la grille officielle (`docs/audit/COMMERCIAL_READINESS_CURRENT.md`).

États autorisés : NON COMMENCÉ → EN ANALYSE → EN DÉVELOPPEMENT → EN TEST → PR OUVERTE → CI VALIDÉE → FUSIONNÉ → QUALIFIÉ EN RECETTE → QUALIFIÉ TERRAIN ; plus CI EN ERREUR et BLOQUÉ.

## Baseline vérifiée (13 décembre 2026)

| Élément | Valeur constatée | Comment |
|---|---|---|
| `main` | `7c8ebcff755a353445d734b35b1461c93433ae70` (#935) | clone + `git rev-parse` |
| PR ouvertes au démarrage | 0 | API GitHub |
| Workflows `main` | `ci`, `e2e-isolation`, `security-static` verts | runs 48939765531, 48939765592, 48939765511 |
| Tête Alembic | 0104 | `backend/alembic/versions` |
| Backend local | 7 321 tests sur `main` + 2 de P01-A = **7 323 passed, 69 subtests**, couverture 93,52 % | PostgreSQL 16.16 + PostGIS 3.4, Python 3.12, exécution série identique à la CI |
| Frontend local | `tsc --noEmit` OK, **Vitest 464/464** | sur `main` |
| E2E | non rejoué localement (118 annoncés, CI verte) | — |
| Score officiel | **89/100** (18-12, P9-30), NO-GO commercial / GO conditionnel pilote fermé | `docs/qa/GO_NO_GO.md` |

Aucun point n'est ajouté au score par ce registre.

## Réconciliation des programmes antérieurs

Les identifiants historiques (A03, A14, B14, E12, F11, G13, H14…) restent ceux du dépôt. La correspondance ci-dessous oriente sans déclarer un lot clos :

| FINAL99 | Existant réutilisé | Référence |
|---|---|---|
| P01 | A03 décisions append-only | #935 |
| P02-C | F11 index d'historique de pression | #930 |
| P03-A | A14 lecture autorisée des anomalies capteur | #928, #933 |
| P04-A | G12/G13 contrat TPMS et transaction d'ingestion | #920, #926, #931 |
| P06-A | B13/B14 écart de pression sur historique persisté | #921, #923, #929 |
| P07-A | E12 respect de `Retry-After` | #925 |
| P01-D / P05-D | H14 provenance physique stricte | #924, #927, #932 |

## Sous-lots

Légende responsable : `Claude` = session Claude Code du 13/12 ; `—` = libre.

| Lot | Statut | Resp. | Branche | PR | Preuve / reste |
|---|---|---|---|---|---|
| P01-A Sécurité des affectations | FUSIONNÉ | Claude | `feature/final99-p01-a` | #936 | affectataire habilité sur le site ; prise en compte par l'affectataire seul. Fusionné `b2c44e5` |
| P01-B Workflow industriel | FUSIONNÉ (lot partiel) | Claude | `feature/final99-p01-b`, `-p01-c-completion` | #941, #945 | réaffectation, clôture justifiée, migration 0106, réaffectation à autrui depuis l'interface. Reste : échéances et escalade (délais à arbitrer), notifications (aucun canal) |
| P01-C Concurrence et historique | FUSIONNÉ | Claude (agent) | `feature/final99-p01-c-completion` | #945, #993 | état courant calculé sur tout l'historique, troncature annoncée, rejeu après révocation corrigé. Fusionné `0244a6e6` par le propriétaire. Les anomalies ouvertes plus anciennes que la période affichée sont signalées et accessibles (#993) |
| P01-D Qualification E2E | FUSIONNÉ | Claude | — | #956 | parcours navigateur d'une anomalie de roue, de la réception à la clôture |
| P02-A Audit migration 0104 | FAIT (analyse) | Claude | — | — | 2 écarts : site de décision non lié à l'événement ; affectataire/acteur sans FK tenant vers `user_account`. RLS SELECT/INSERT et trigger append-only présents |
| P02-B Migrations additives | FUSIONNÉ | Claude | `feature/final99-p02-b` | #937 | 0105 fusionnée `87a66fd` ; 0106 dans #941 |
| P02-C Optimisation SQL | FUSIONNÉ (lot partiel) | Claude | `feature/final99-p02-c-iot-sql`, `-p02-c-jit` | #950, #957 | observations 31 j de 497 à 27 ms ; tour de contrôle de 3,9 à 0,35 s pour 23 010 signaux fictifs (compilation JIT coupée). Réglages globaux à toute l'API. Reste : gros rapports des autres modules |
| P02-D Préservation des données | EN TEST (partiel) | Claude | `-p02-b`, `-p01-b`, `-p11-b-restore-integrity` | #937, #941, #951 | allers-retours 0105 et 0106 ; contenu comparé après restauration dans #951. Pas encore exercé sur staging |
| P03-A Centre d'alertes unifié | FUSIONNÉ (lot partiel) | Claude | `feature/final99-p03-a-control-tower`, `-p03-a-more-sources`, `-p03-a-compliance-sources` | #948, #967, #986 | 15 sources en lecture seule (permis, habilitations et inspections non conformes sans suite ajoutés, écran ouvert aux RH), droits du module d'origine ; rejet des positions GPS refusées sur la fiche de l'engin. Reste : échéances proches ; assurances, quand Juridique enregistrera le remplacement d'une police |
| P03-B Supervision multi-sites | FUSIONNÉ | Claude | `feature/final99-p03-b-multisite`, `docs/final99-p03-b-concurrency` | #954, #966 | synthèse par site et fraîcheur des mesures ; accès simultanés mesurés (environ 8 lectures par seconde avec 3 processeurs, données fictives) |
| P03-C Gestion des incidents | FUSIONNÉ | Claude | `feature/final99-p03-c-deadlines`, `-p03-c-pump-owner`, `-p03-c-alert-owner`, `-p03-c-reminders` | #970 à #974 | échéances des modules, filtre des retards, signaux personnels ; responsable des anomalies de pompe (migration 0108) ; alertes GPS et de stock rattachées à la personne qui les a prises en compte (#973). Rappels et escalades dans l'application (#974). Reste : délais à confirmer par un exploitant, réglage par client, envoi externe |
| P03-D Tableau de bord d'exploitation | FUSIONNÉ | Claude | `feature/final99-p03-d-cockpit`, `-p03-d-compare` | #969, #988 | 9 indicateurs sur 7, 30 ou 90 jours, par les routes des écrans détaillés ; fiabilité 4 à 5 fois plus rapide. Comparaison à la période précédente (#988). Reste : objectifs, validation par un exploitant |
| P04-A Ingestion complète | FUSIONNÉ | Claude | `feature/final99-p04-a-http-ingestion` | #946 | `POST /iot/telemetry/tpms`, désactivée par défaut, seuils obligatoires à l'activation. Reste : TPMS seulement ; aucun matériel physique |
| P04-B Associations temporelles | FUSIONNÉ | Claude | `feature/final99-p04-b-wheel-bindings`, `-p04-b-bindings-ui` | #959, #962 | ouverture, clôture et remplacement ; historique conservé lors d'un transfert ; migration 0107 ; écran dans le registre IoT. Reste : pose antidatée de 7 jours à confirmer, aucun matériel physique |
| P04-C Sécurité machine | FUSIONNÉ | Claude | `feature/final99-p04-c`, `-p04-a-http-ingestion`, `-p04-c-credentials-ui` | #943, #946, #987 | émission, rotation et révocation des identifiants, avec leur écran (#987). Reste : arbitrage HSE sur les sociétés suspendues |
| P04-D Adaptateurs industriels | BLOQUÉ (partiel) | — | — | — | qualification physique sans équipement ni spécification constructeur |
| P05-B Qualité des données | FUSIONNÉ (lot partiel) | Claude | `feature/final99-p05-b-data-quality`, `-p05-b-ui` | #952, #958 | 6 contrôles en lecture seule, sans score, et écran `/qualite-donnees`. Reste : historique, export, seuils par client |
| P05-C Indicateurs industriels | FUSIONNÉ | Claude | `feature/final99-p05-c-indicators` | #968 | définitions dans `docs/INDICATORS.md` ; heures, tonnage et tonnes par heure identiques dans tous les modules. Reste : visibilité du tonnage dans les coûts (décision), validation par un exploitant |
| P05-A Architecture des données | NON COMMENCÉ | — | — | — | — |
| P05-D Catalogue des données | FUSIONNÉ (lot partiel) | Claude | `feature/final99-p05-d-data-catalog` | #996 | 118 tables classées, données personnelles repérées, document vérifié contre la base en CI (`docs/DATA_CATALOG.md`). Reste : durées de conservation, purge des positions en quarantaine et des alertes, anonymisation (avis juridique et décision) |
| P06-A Analyse statistique | NON COMMENCÉ | — | — | — | réutiliser `persisted_sensor_deviation` |
| P06-B Maintenance prédictive | BLOQUÉ | — | — | — | critères de sortie (jeu physique représentatif, labels approuvés) tous `NOT_RUN` dans `docs/ops/C1_PREDICTIVE_DATA_READINESS.md` |
| P06-C Intelligence carburant | FUSIONNÉE (lot partiel) | Claude | `feature/final99-p06-c-fuel-intelligence`, `-p06-c-gap-followup`, `-p06-c-workshop-link`, `-p06-c-low-consumption` | #975, #976, #982, #983 (fusionnées) | écarts de consommation de la flotte expliqués, engins non évalués annoncés ; suite donnée à un écart (migration 0109), demande de contrôle à l'atelier (migration 0110), consommations trop basses. Reste : validation par un exploitant |
| P06-D Passerelle IA DSIG | FUSIONNÉ (lot partiel) | Claude | `feature/final99-p06-d-ai-gateway-client` | #992 | client coupé par défaut et synthèse de la qualité des données, avec texte calculé en secours (`docs/AI_GATEWAY.md`). Aucune décision automatique. Reste : accord d'activation, clé dédiée, échange réel en recette |
| P07-A, P07-B Hors connexion et conflits | FUSIONNÉ (lot partiel) | Claude | `feature/final99-p07-b-offline-conflicts` | #990 | saisies refusées conservées et relisibles, envoi depuis toutes les pages, page `/mes-saisies`, aucun écrasement automatique. Reste : tablettes partagées (décision), aucun téléphone physique |
| P07-C | NON COMMENCÉ | — | — | — | — |
| P07-D Résilience réseau | BLOQUÉ (partiel) | — | — | — | Android physique absent |
| P08-A à P08-D | NON COMMENCÉ | — | — | — | — |
| P09-A, P09-B Audit et design system | FUSIONNÉ | Claude (agent) | `feature/final99-p09-b-premium-ui` | #947 | onglets entiers à 390/768/1440 px, états vides et d'erreur homogènes |
| P09-C | NON COMMENCÉ | — | — | — | — |
| P09-D Responsive et galerie | FUSIONNÉ | Claude (agent) | `feature/final99-p09-d`, `-p09-b-premium-ui` | #940, #947 | 16 écrans en CI, 24 avec #947. Panneau de revue des roues vide : aucune mesure physique fictive n'est créée |
| P10-A Isolation RBAC/RLS | FUSIONNÉ | Claude | `feature/final99-p10-a`, `-p10-a-residuals` | #942, #949 | #949 : 404 hors portée dans le module minier, fuite d'existence d'un engin corrigée, audit de 15 écritures |
| P10-B Sécurité applicative | FUSIONNÉ (lot partiel) | Claude | `feature/final99-p10-b-uploads`, `-p10-b-mfa-audit`, `-p10-b-upload-rate` | #955, #961, #963, #964 | téléversements hors de la boucle d'événements et bornés à 120 s ; liens de réinitialisation périmés au changement de mot de passe ; échecs du second facteur audités ; plafond de photos tenu. Sessions, MFA et échappement CSV relus. 30 envois par minute et par compte. Reste : test d'intrusion externe |
| P10-C Protection GitHub | BLOQUÉ (lecture faite) | Claude | — | — | constats ci-dessous ; modification = décision du propriétaire |
| P10-D Confidentialité | BLOQUÉ (partiel) | — | — | — | revue juridique guinéenne absente |
| P11-B Restauration | FUSIONNÉ (partie locale) | Claude | `feature/final99-p11-b-restore-integrity` | #951 | contenu restauré comparé à la source ; altération d'une seule ligne détectée. Reste : coffre distant réel, second serveur, RPO/RTO |
| P11-A, P11-C, P11-D | BLOQUÉ | — | — | — | accès et autorisation staging/OVH non fournis |
| P12-A, P12-B | NON COMMENCÉ | — | — | — | tarifs non approuvés |
| P12-C, P12-D | BLOQUÉ | — | — | — | 8 conditions GO pilote non levées |

## P10-C — constats en lecture

Constats du 14 décembre 2026, protection de `main` comprise, et recommandations : `docs/audit/TRANSMISSION_CLAUDE_2026-12-14.md`. Aucun réglage n'a été modifié.

Reste aussi à décider par le propriétaire : la révocation des identifiants signalés antérieurement.

## Fichiers réservés

Les réservations antérieures à #967 sont levées : ces PR sont fusionnées.

| Fichier | Réservé par | Jusqu'à |
|---|---|---|
| Migration 0112 | #1016 (objectifs par site) | fusion de #1016 |
| Migration 0113 | personne : numéro libre, révisera 0112 | — |
| `frontend/src/styles.css` | P8-07 (marqueurs superposés) | fusion de sa PR |
| `authz_matrix.yaml`, permissions générées, OpenAPI, `schema.d.ts` | P8-13 (route de suggestions de dispatching) | fusion de sa PR |
| `docs/roadmap/FINAL99_REGISTRY.md` | coordinateur | permanent |

## Transmission (phases 3 à 6, 14 décembre 2026)

Base : `main` = `2a5d5ace`, #936 à #990 et #992 à #996 fusionnées (#996 juste après ce commit ; #991 fermée, remplacée par #992). Tête Alembic 0110. Rien n'est déployé.

La CI complète a tourné sur chaque PR avant sa fusion : 9 contrôles verts sur 9.

**Protections en base** : `staging-reset` les reconnaît au nom de la fonction du trigger (`append_only`, `immutable`, `no_delete`, `no_truncate` ou `transition`). Sans ce nom, la remise à zéro de la recette échoue.

**Après chaque fusion**, sur les branches restantes : intégrer `main` par fusion (jamais de force-push), puis régénérer depuis `backend/` :

```bash
python ../scripts/gen_permissions.py
python ../scripts/generate_role_route_matrix.py
python ../scripts/export_openapi.py --output /tmp/openapi.json
(cd ../frontend && npx openapi-typescript /tmp/openapi.json -o src/api/schema.d.ts)
```

**Piège des tests** : réinitialiser la base `*_test` avant une suite. Une révision minière `APPROVED` restante fait refuser le downgrade de la fixture et produit des centaines d'erreurs sans rapport avec le code.

**Décisions du propriétaire** : 12 décisions, avec recommandation, dans `docs/audit/TRANSMISSION_CLAUDE_2026-12-14.md`. La réévaluation à 87/100 qui s'y trouve est une proposition.

Score officiel inchangé : **86/100**. Verdict inchangé : **NO-GO commercial**, les 8 conditions terrain n'étant pas exécutées.

## Phase 7 (15 décembre 2026)

Base : `main` = `cedd11c7` (#1002). #1003 à #1014 fusionnées par le propriétaire le 15 décembre (`main` = `875c1288`, tête Alembic 0111). #1015 et #1016 en brouillon. Rien n'est déployé. Détail, ordre de fusion proposé et décisions 13 à 25 : `docs/audit/TRANSMISSION_CLAUDE_2026-12-15.md`.

| Lot P7 | Statut | Branche | PR | Preuve / reste |
|---|---|---|---|---|
| 01 Stabilisation CI | FAIT (constat) | — | — | `main` `cedd11c` à 9/9 ; aucune instabilité observée sur les 9 PR de la phase |
| 02 Recette OVH | BLOQUÉ | — | — | accès et accord absents |
| 03 Démonstration du 22 décembre | FUSIONNÉ | `feature/final99-p7-demo-qualif` | #1007 | 4 défauts corrigés, `demo verify` 41/41, dossier `docs/qa/PRESENTATION_2026-12-22.md`. Reste : répétitions 20-21 décembre ; suite dans #1015 (déconnexion, limite fictive, carte) |
| 04 Réévaluation de maturité | FAIT | — | — | 86 officiel inchangé après les fusions de #1003 à #1009 : aucune preuve de terrain, de matériel ou d'audit indépendant nouvelle ; 87 reste une proposition |
| 05 Protections GitHub | BLOQUÉ (lecture faite) | — | — | aucun réglage modifié ; actions tierces non figées |
| 06 Passerelle IA | BLOQUÉ | — | — | accord d'activation et clé absents |
| 07 Ingénierie des données | NON COMMENCÉ | — | — | — |
| 08 Historique de la qualité des données | FUSIONNÉ | `feature/final99-p7-dq-history` | #1005 | migration 0111, ajout seul, aucun score. Reste : seuils par client |
| 09 Export de la qualité des données | FUSIONNÉ | `feature/final99-p7-dq-history` | #1005 | CSV borné à 5 000 lignes, totaux seulement ; pas de XLSX |
| 10 Gouvernance et conservation | FUSIONNÉ (simulation) | `feature/final99-p7-data-retention` | #1006 | commande en lecture seule ; 2 défauts de purge prouvés et non corrigés (migration) ; durées à fixer par avis juridique |
| 11 Marges des contrats | FUSIONNÉ | `feature/final99-p7-contract-margins` | #1003 | recette doublée ou nulle corrigée ; répartition des coûts sans route tant que la méthode n'est pas approuvée |
| 12 Coûts unitaires | FUSIONNÉ | `feature/final99-p7-unit-costs` | #1011 | 3 défauts corrigés (fuite du tonnage, coût par tonne surestimé, main-d'œuvre comptée deux fois). Reste : validation finance, amortissement et location non modélisés |
| 13 Dispatching et rotations | FUSIONNÉ | `feature/final99-p7-dispatch` | #1008 | division par zéro corrigée, raisons lisibles, validation humaine marquée. Reste : route de recommandation |
| 14 Tablettes partagées hors ligne | FUSIONNÉ | `feature/final99-p7-offline-isolation` | #1004 | 4 défauts corrigés, émulation seulement. Reste : PIN local, message de déconnexion |
| 15 Synchronisation PWA | FUSIONNÉ | `feature/final99-p7-pwa-sync` | #1014 | 4 défauts corrigés (shell figé, cache, erreurs 5xx, horloge), émulation seulement. Reste : Android réel |
| 16 Cockpits premium | NON COMMENCÉ | — | — | — |
| 17 Objectifs par site | CI VALIDÉE | `feature/final99-p7-site-objectives` | #1016 | migration 0112, historique en ajout seul, aucun objectif par défaut. Reste : droits et lien de menu (décision 25), cibles par un exploitant |
| 18 Restauration externe réelle | BLOQUÉ | — | — | coffre et second serveur absents |
| 19 Tests de charge HTTP | FUSIONNÉ (mesure locale) | `feature/final99-p7-http-load` | #1012 | 3 défauts corrigés sous charge (pool, Argon2, N+1). Reste : mesure sur recette, budget de connexions |
| 20 Supervision et résilience | FUSIONNÉ | `feature/final99-p7-ops-resilience` | #1009 | délais de connexion (5 s) et d'exécution (30 s, à valider) ; reconnexion après coupure testée en local. Reste : panne réelle et alerte éprouvée (OBS-01) sur recette |

« CI VALIDÉE » : 9 contrôles verts sur le SHA de tête, PR en brouillon, non fusionnée (#1015, #1016).

## Phase 8 (17 décembre 2026)

Ce registre reste **unique** : le cahier de la phase 8 demandait un `FINAL99_PHASE8_REGISTRY.md`, mais la règle
« ne pas créer un registre concurrent » prévaut. Les livrables de la phase 8 renvoient ici.

**Baseline vérifiée le 17 décembre 2026, 07:05 UTC** :
- `main` = `90a80ac1` (#1029), 0 PR ouverte, `ci`, `e2e-isolation` et `security-static` verts ; tête Alembic 0112.
- Recette OVH en `0c144291` (images signées, tête 0112), surveillance et alertes actives, preuve R1 acquise le 16 décembre.
- VPS partagé : charge jusqu'à 64 pour 6 cœurs (autres projets), mémoire 9/11 Go, disque 90 %. Les suites complètes
  tournent donc en CI ; en local, seulement les tests ciblés.

**Point du 17 décembre, fin de matinée** : #1030 à #1036 fusionnées, `main` = `2d1cd808`, `ci`, `e2e-isolation` et `security-static` verts.

**Point du 17 décembre, midi** : #1038 à #1040 fusionnées (9 contrôles verts chacune). `main` = `5bf219a5` vert sur les trois workflows ; `5d0779d9` (#1040) en cours de vérification.

Score officiel inchangé : **86/100**. Ce registre n'ajoute aucun point ; toute réévaluation reste une proposition
soumise au propriétaire (P8-25).

| Chantier | Prio. | Statut (17-12) | Branche / PR | Preuve / reste |
|---|---|---|---|---|
| P8-01 Présentation du 22 | P0 | EN TEST | — | 24 étapes vérifiées ou automatisées (#1007, #1021, #1022, #1024). Candidat : images `0c144291` signées. Reste : gel le 19, répétitions les 20 et 21, mise à jour de l'instance de présentation le 21 (accord donné) |
| P8-02 Recette OVH | P0 | QUALIFIÉ EN RECETTE (périmètre) | #1025, #1026 | mise à jour, audit A 0 échec, isolation 164 lectures 0 fuite, surveillance. Reste : retour arrière exercé, objets métier absents de la recette |
| P8-03 Stockage VPS | P0 | FUSIONNÉ (lot partiel) | #1032 | 90 % → 82 % (dépendances JavaScript régénérables de 12 copies de travail fusionnées). Le gros du disque appartient à d'autres projets : décision du propriétaire |
| P8-04 Ingénierie des données | P1 | FUSIONNÉ (lot partiel) | #1039, #1040 | architecture réelle et cible documentée ; tranche 1 : commande `minefleet audit ensure-partitions` et contrôle de couverture des partitions d'audit (DB-03), minuterie systemd livrée mais non activée. Reste : journal des ingestions (migration), contrôles croisés de qualité, purge GPS planifiée et auditée, purge des clés d'idempotence |
| P8-05 Qualité des données | P1 | FUSIONNÉ (lot partiel) | #952, #958, #1005 | historique et export CSV faits. Reste : seuils par client (migration), XLSX, affectation des anomalies |
| P8-06 Passerelle IA DSIG | P1 | BLOQUÉ | #992 | client coupé par défaut ; activation et clé dédiée : décision du propriétaire |
| P8-07 GPS temps réel | P1 | FUSIONNÉ (lot partiel) | #1033 | cas principal déjà dans le candidat (#1015) ; cas résiduels, liste accessible des groupes et dernière position signalée sur `main`, hors candidat. Reste : galeries axe rejouées, autres points GPS du cahier |
| P8-08 Traceurs physiques | P1 | BLOQUÉ | — | aucun traceur ni SIM |
| P8-09 Hors ligne | P1 | FUSIONNÉ (lot partiel) | #1035 | déconnexion : nombres exacts, supprimé/conservé, envoi d'abord, suppression volontaire seulement. Reste : PIN local (décision produit), Android réel |
| P8-10 Android réel | P0 | EN TEST | `docs/qa/ESSAI_ANDROID_PHYSIQUE.md` | essai assisté lancé le 16 avec le propriétaire, un appareil ; la matrice à deux appareils demande un second téléphone |
| P8-11 Rentabilité par contrat | P1 | FUSIONNÉ (lot partiel) | #1003 | répartition des coûts sans route tant que la méthode n'est pas approuvée |
| P8-12 Coûts unitaires | P1 | FUSIONNÉ (lot partiel) | #1011 | validation finance absente |
| P8-13 Dispatching | P1 | FUSIONNÉ (lot partiel) | #1034 | `GET /sites/{id}/dispatch/suggestions`, lecture seule, contraintes vérifiées et non vérifiées affichées. Reste : classement (calcul d'itinéraire fiable), capacité, stratégie de référence |
| P8-14 Maintenance prédictive | P2 | BLOQUÉ | — | jeu physique et labels absents (`docs/ops/C1_PREDICTIVE_DATA_READINESS.md`) |
| P8-15 Smart Wheel / TPMS | P1 | FUSIONNÉ (côté code) | P04-A à C | capteurs physiques et seuils approuvés absents |
| P8-16 Carburant | P1 | FUSIONNÉ (lot partiel) | P06-C | — |
| P8-17 Cockpits | P1 | NON COMMENCÉ | — | lot P7-16 jamais commencé |
| P8-18 Design premium | P1 | FUSIONNÉ (lot partiel) | #947, #940, #1038 | galerie 61 routes × 5 largeurs (330 captures), 0 débordement ; 13 défauts relevés, 4 corrigés (barre du haut à 1024 px, `Fact` vide, cibles tactiles). Reste : 9 défauts, carré sombre près de « Sécurité » à 1024 px |
| P8-19 Sécurité multi-tenant | P1 | FUSIONNÉ (lot partiel) | P10-A, P10-B | isolation de la recette étendue aux objets métier : données fictives à charger (décision) |
| P8-20 GitHub DevSecOps | P1 | FUSIONNÉ (lot partiel) | #1036 | 11 actions figées sur des commits vérifiés (42 occurrences). Reste : réglages de protection de `main` (décision) |
| P8-21 Charge | P1 | BLOQUÉ | #1012 | charge GPS de nuit approuvée, mais compte administrateur de la recette sous double authentification inconnue |
| P8-22 Reprise après sinistre | P0 | FUSIONNÉ (lot partiel) | #1030 | R1 acquise (#1027–#1029) ; E3 et E4 corrigés et prouvés sur le coffre réel. Reste : E5 (clé B2), second hôte |
| P8-23 Observabilité | P1 | QUALIFIÉ EN RECETTE (périmètre) | #1026, #1027 | alerte puis retour reçus sur incident simulé. Reste : base, API et IA indisponibles |
| P8-24 Commercial et conformité | P2 | BLOQUÉ | — | tarifs, SLA, revue juridique : décisions et compétences externes |
| P8-25 Maturité | — | NON COMMENCÉ | — | après les vagues A à E |

## Phase 9 (17 et 18 décembre 2026)

Même registre unique : la phase 9 (P9-01 à P9-30) prolonge la phase 8. Chaque ligne P9 indique le chantier P8 ou
AI-xx qu'elle reprend, pour qu'aucun programme ne vive en double.

**Baseline du 18 décembre, 07:00 UTC** : `main` = `3965c691` (#1046), vert sur `ci`, `e2e-isolation` et
`security-static` ; tête Alembic **0113** (P9-05). Prochain numéro attribué : **0114 à P9-08**. Recette OVH mise à jour
`0c144291` → `3965c691` le 18-12 à 06:48 UTC avec accord du propriétaire (sauvegarde B2
`minefleet-20261218T064619Z.dump.gpg`, retour arrière préparé vers `0c144291`, 11 contrôles métier avant et après).
Candidat de la présentation du 22 : **inchangé, `0c144291`** ; instance de présentation non touchée.

**Point du 18 décembre, fin de journée** : `main` = `cf17e433` (#1065) ; tête Alembic **0116** (P9-07). Migrations
attribuées pendant la vague : 0114 (P9-08), 0115 (P9-06), 0116 (P9-07), chacune une seule fois. Fusions de la vague :
#1050 à #1065 (#1051 et #1053 fusionnées par le compte propriétaire). Recette toujours sur `3965c691` (0113) : les lots
suivants ne sont **pas** installés sur un environnement actif.

Score officiel : **89/100** depuis le 18-12 (recalcul P9-30 validé par le propriétaire ; 86 auparavant). Verdict inchangé.

| Chantier | Reprend | Statut (18-12) | Branche / PR | Preuve / reste |
|---|---|---|---|---|
| P9-01 Thème sombre complet | P8-18 | FUSIONNÉ | #1044 | jetons sombres sur toute l'application, persistance, 25 paires texte ≥ 4,5:1, galerie sombre 15 écrans × 5 largeurs, 0 écart axe ; défaut clair 901–1180 px corrigé. Reste : fond de carte sombre, écran de chargement |
| P9-02 Hors ligne iPhone | P8-09, P8-10 | EN TEST (physique) | #1043, #1046, #1065 | correctif (réponse du serveur = réseau prouvé, relance au premier plan) et diagnostic sans contenu ; parcours émulé Chromium/Android/WebKit vert. **Non résolu sur l'appareil** : l'essai du 18-12 n'a produit aucune saisie côté serveur ni côté appareil, cause à établir avec captures du propriétaire. Piste ouverte le 18-12 : parcours Android `hse-offline:161` intermittent en CI, session refusée (401) à la réouverture en ligne ; diagnostic ajouté (#1065) |
| P9-03 Qualification Android et iOS | P8-10 | EN TEST | journal hors dépôt | iPhone (iOS 27.0.1) étapes 1 à 4 conformes le 17-12 ; Android reporté (pas d'appareil) |
| P9-04 Présentation du 22 | P8-01 | EN TEST | #1059 | gel le 19, répétitions 20–21, instance mise à jour le 21 (accord) ; parcours sans GPS physique documenté. Le candidat `0c144291` ne contient pas les lots P9 |
| P9-05 Journal d'ingestion | P8-04 | FUSIONNÉ (lot partiel) | #1048 | migration 0113, journal en ajout seul (RLS forcée), réconciliation journalière, trigger d'ajout seul TPMS. Reste : GPS téléphone, saisies terrain, conservation |
| P9-06 Normalisation | P8-04 | FUSIONNÉ (lot partiel) | #1056 | migration 0115 : positions GPS et pesées normalisées depuis le journal, idempotence, purge en cascade déclarée dans `retention.py`. Reste : planification (décision), premier lecteur normalisé, fenêtre d'index `ix_fgp_received` |
| P9-07 Data marts | P8-04 | FUSIONNÉ (lot partiel) | #1063 | migration 0116 : 3 dimensions et 3 faits en vues `security_invoker` + fonction de disponibilité ; réconciliés avec les écrans sources (8 tests), aucune vue matérialisée ; lecture par CLI seule. Reste : route `/marts` (décision), méthode de coûts par contrat, seuil de matérialisation sur volumes réels |
| P9-08 Qualité industrielle | P8-05 | FUSIONNÉ | #1053 | migration 0114 : contrôles croisés, seuils par société (valeurs de travail), cycle de résolution |
| P9-09 Gouvernance et purge | P8-04, P8-22 | BLOQUÉ (décision) | #1040 | minuterie des partitions livrée, activation et durées de conservation : décision |
| P9-10 Passerelle IA | P8-06, AI-01 | FUSIONNÉ (contrat), BLOQUÉ (activation) | #1045 | connecteur aligné sur `/v1/chat` réel (0.5.0-dev) : Retry-After, bornes, X-Request-ID. Activation : instance, clé dédiée, réseau, délai (décision) |
| P9-11 Copilote IA | AI-02 | BLOQUÉ | — | dépend de P9-10 activé |
| P9-12 Finance | P8-11, P8-12 | BLOQUÉ (décision) | — | méthode de répartition à approuver |
| P9-13 Carburant | P8-16 | FUSIONNÉ | #1052 | écarts statistiques et prévision déterministe avec évaluation et fourchette, sans IA ; valeurs de travail à valider |
| P9-14 Dispatching | P8-13 | FUSIONNÉ (lot partiel) | #1047 | classement explicable (capacité, distance GPS fraîche, charge 12 h), stratégie de référence, aucune affectation automatique. Reste : itinéraire, ETA, coût |
| P9-15 GPS intelligence | P8-07 | FUSIONNÉ | #1050 | arrêts atypiques, attentes, fraîcheur, TrackReplay ; aucune position inventée. Seuils (60 min, zones) : décision. Aucun traceur physique |
| P9-16 Traceurs physiques | P8-08 | BLOQUÉ | — | aucun matériel |
| P9-17 Maintenance prédictive | P8-14 | BLOQUÉ | — | NON QUALIFIÉ, labels absents |
| P9-18 Smart Wheel | P8-15 | BLOQUÉ (seuils) | — | seuils approuvés absents |
| P9-19 RAG | AI-xx | BLOQUÉ | — | dépend de P9-10 |
| P9-20 OCR | AI-xx | BLOQUÉ | — | dépend de P9-10 |
| P9-21 Rapports et prévisions | — | FUSIONNÉ (partie déterministe) | #1061, #1064 | 8 rapports, chiffres égaux aux cockpits et sources (22 tests), CSV sans personne et journalisé, impression navigateur, menu. Seule prévision : carburant. Reste : publics (décision), XLSX/PDF serveur (décision) |
| P9-22 Centre de commande IA | AI-xx | BLOQUÉ | — | n'afficher actif que ce qui l'est : dépend de P9-10 |
| P9-23 Cockpits | P8-17 | FUSIONNÉ | #1055, #1058 | `GET /cockpits`, permission `supervision.cockpit.read`, menu. Publics et marge partielle : décision |
| P9-24 Design résiduel | P8-18 | FUSIONNÉ | #1051 | fusionnée par le compte propriétaire |
| P9-25 Sécurité et gouvernance IA | P8-19 | FUSIONNÉ | #1054, #1057 | contrôles de sécurité, effacement du diagnostic hors ligne à la déconnexion ; secret JWT de CI tiré au hasard |
| P9-26 Charge OVH | P8-21 | BLOQUÉ (décision) | #1012 | accès MFA du compte de charge |
| P9-27 Reprise après sinistre | P8-22 | FUSIONNÉ (lot partiel) | #1030, #1042, #1067 | remise en service sur hôte neuf (`dr-rebuild-host.sh`) exercée en CI à chaque PR, 15,6 s, 4 refus prouvés ; suppression limitée aux projets `mfdr-`. Reste : second hôte réel, B2 réel, DNS/TLS, E5, clé MFA d'origine hors VPS |
| P9-28 VPS et observabilité | P8-03, P8-23 | FUSIONNÉ (coupé par défaut) | #1062, #1065 | sondes disque, IA, base, GPS, ingestion, partitions, toutes inactives ; inventaire disque : **79 %** le 18-12 11:31 (objectif < 75 % non atteint, 10 candidats, rien supprimé) ; correction : `minefleet-reset-20261125t093602z_db-data` est la base de la recette en service. Diagnostic CI des refus de session. Reste : activation, rôle de lecture, nettoyage (décisions) |
| P9-29 Commercial | P8-24 | BLOQUÉ | — | tarifs, SLA, juridique |
| P9-30 Qualification | P8-25 | FAIT (proposition) | `docs/audit/QUALIFICATION_FINAL99_P9-30_2026-12-18.md` | réconciliation des 30 chantiers ; recalcul **89/100**, rendu officiel par le propriétaire le 18-12 ; 90/95/99 non atteints, 8 conditions de qualification industrielle |

**Données de recette ajoutées le 18-12 (accord du propriétaire)** : une checklist fictive « Contrôle avant départ
(essai fictif) », code `ESSAI-AVANT-DEPART`, 5 points, société `fictif-minier`, créée par l'API avec le compte fictif HSE
(action auditée), pour l'essai d'inspection hors ligne.

## Phase 11 (18 décembre 2026, cap 90 → 95 → 99)

Même registre unique. **Baseline du 18-12, 16:50 UTC** : `main` = `07a4f2b8` (#1068, score officiel **89/100** validé
par le propriétaire) ; `ci`, `e2e-isolation` et `security-static` verts sur `7018ade6` ; un échec isolé de
`e2e-isolation` sur `42333af0` (parcours démo S9, rattaché à P11-02). Tête Alembic **0116**. Migrations attribuées :
**0117 à P11-12**, **0118 à P11-23**, **0119 à P11-09**. Recette `3965c691` (0113) ; candidat de la présentation `0c144291` inchangé,
repli `00d2534d` ; gel le 19-12. Verdict : NO-GO commercial, GO conditionnel pilote fermé.

**Point du 18-12, fin de journée** : `main` = `497122ba` (#1072), tête Alembic **0119** ; CI de `main` verte sur les trois
workflows jusqu'à `bb3e190f`. Fusions de la vague : #1069 à #1080 (#1074 fusionnée par le compte propriétaire). Rien
n'est installé sur la recette (`3965c691`) ni sur la présentation (`0c144291`). Score officiel inchangé : 89/100.

**19-12, 03:32 UTC** : recette mise à jour vers `11fff2b4` (0119) avec accord, sauvegarde vérifiée et 0 fuite sur
les deux sondes d'isolation (reçu `docs/audit/preuves/staging/RELEASE_STAGING_2026-12-19_11fff2b4.md`). Protection de
`main` : 9 contrôles requis, administrateurs soumis. Présentation toujours sur `0c144291`.

Statuts : NON COMMENCÉ, EN ANALYSE, EN DÉVELOPPEMENT, EN TEST, PR OUVERTE, CI VALIDÉE, FUSIONNÉ, COMPLET CÔTÉ CODE,
QUALIFIÉ EN RECETTE, QUALIFIÉ TERRAIN, BLOQUÉ. Un code fusionné n'est pas une qualification industrielle.

| Chantier | Prio. | Statut (18-12) | Branche / PR | Reprend | Preuve / blocage / prochaine action |
|---|---|---|---|---|---|
| P11-01 Qualification 89/100 | P0 | FUSIONNÉ | #1068 | P9-30 | 89/100 officiel, verdict inchangé |
| P11-02 Hors ligne iPhone | P0 | FUSIONNÉ (essai physique à refaire) | #1074, #1076 | P9-02 | 3 défauts prouvés : saisie en ligne gardée en mémoire seulement (cause la plus probable), refresh sans réseau pris pour une session perdue, effacement à la déconnexion non tracé ; écriture préalable dans IndexedDB, refresh sérialisé (Web Locks), journal de l'appareil. S9 : liste des sites lente, envoi bloqué en silence, corrigé (#1076). **Non résolu sur l'appareil** : protocole en 9 étapes (`docs/OFFLINE_FIELD_ACCEPTANCE.md`), sur une recette portant la correction. Reste : compteur, panne, carburant, pesée, mission |
| P11-03 Offline-first et Android | P0 | BLOQUÉ (appareils) | — | P9-03 | 2 appareils Android et l'iPhone du propriétaire nécessaires ; extension des écritures hors ligne après règles métier |
| P11-04 Passerelle IA | P1 | FUSIONNÉ (préparation), BLOQUÉ (activation) | #1071 | P9-10 | instance `minefleet-ai` prête non démarrée, journal corrélé ; mémoire insuffisante (4,9 Go requis, ~3,8 disponibles), coexistence impossible avec l'IA de la démo GSP : fenêtre après le 26-12, accord requis |
| P11-05 Copilote IA | P1 | FUSIONNÉ (socle déterministe) | #1079 | P9-11 | 8 questions fermées, chiffres = écrans sources (33 tests), IA `available: false`, contrats : méthode non validée. Reste : écran, IA après P11-04 |
| P11-06 Centre de commande IA | P1 | BLOQUÉ (P11-04) | — | P9-22 | n'afficher actif que ce qui l'est |
| P11-07 RAG | P2 | BLOQUÉ (P11-04) | — | P9-19 | — |
| P11-08 OCR | P2 | BLOQUÉ (P11-04) | — | P9-20 | — |
| P11-09 Ingestion complète | P1 | FUSIONNÉ (tranche saisies terrain) | #1080 | P9-05 | migration 0119 : 6 saisies rejouées journalisées (accepté, doublon, refusé, quarantaine, tardif), réconciliation, rattrapage. Reste : GPS téléphone, missions, saisies sans clé, conservation |
| P11-10 Pipelines | P1 | NON COMMENCÉ | — | P9-06 | planification : décision |
| P11-11 Data marts et API analytique | P1 | FUSIONNÉ | #1073 | P9-07 | 4 faits en lecture + CSV journalisé, fraîcheur, provenance, IDOR et inter-sociétés testés. Reste : fait rotations (migration), coûts (méthode), seuil de matérialisation |
| P11-12 Qualité et gouvernance | P1 | FUSIONNÉ | #1070, #1077 | P9-08, P9-09 | migration 0117 : 2 xfailed levés (purge GPS tracée, quarantaine purgeable), purge réelle qui ignorait les exceptions corrigée ; 0 xfailed ; aucune purge active (durée + approbation exigées). Reste : durées (juriste) |
| P11-13 Rentabilité | P1 | BLOQUÉ (validation financière) | — | P9-12 | méthode de répartition à approuver |
| P11-14 Carburant avancé | P2 | NON COMMENCÉ | — | P9-13 | seuils à valider |
| P11-15 Dispatching | P2 | NON COMMENCÉ | — | P9-14 | itinéraires approuvés absents |
| P11-16 GPS et cartographie | P2 | NON COMMENCÉ | — | P9-15 | seuils à valider |
| P11-17 Traceurs et Smart Wheel | P2 | BLOQUÉ (matériel) | — | P9-16, P9-18 | aucune certification sans matériel |
| P11-18 Prédictif et MLOps | P3 | BLOQUÉ (données) | — | P9-17 | aucun modèle sans données représentatives |
| P11-19 Cockpits et rapports | P2 | NON COMMENCÉ | — | P9-21, P9-23 | XLSX/PDF serveur : décision |
| P11-20 Design premium | P1 | FUSIONNÉ | #1072 | P9-24 | fond de carte sombre (tuiles locales), écran de chargement, pages publiques, cibles tactiles ; galerie 440 écrans, 0 débordement, 0 écart axe. Reste : marqueurs clairs, relecture sur vraies tuiles |
| P11-21 Sécurité et gouvernance IA | P1 | FUSIONNÉ (preuves), BLOQUÉ (audit indépendant) | #1078 | P9-25 | 17 tests (refus uniformes, CSV, IA sans fuite, CSP, cache) ; aucun défaut ; dossier d'audit externe (audit interne, pas une certification) ; protections GitHub de `main` relevées : 5/9 contrôles requis, contournement administrateur possible (décision) |
| P11-22 Charge OVH | P1 | BLOQUÉ (accès MFA) | — | P9-26 | autorisation et compte de charge |
| P11-23 Observabilité et recette | P1 | FUSIONNÉ (non activé) | #1075 | P9-28 | migration 0118 : rôle `mf_monitor` (agrégats seulement, sans super-utilisateur ni BYPASSRLS) ; plan de mise à jour recette 0113 → tête (mesuré < 2 s sur base jetable). Reste : activation, autorisation de la mise à jour |
| P11-24 Reprise sur second hôte | P1 | BLOQUÉ (second hôte) | — | P9-27 | exercice réel à faire ; CI seulement à ce jour |
| P11-25 Qualification commerciale | P2 | BLOQUÉ (validations externes) | — | P9-29, P9-30 | tarifs, SLA, juriste, pilote |

## Phase 12 — Enterprise Road to 95 (ouverte le 19-12-2026)

Baseline vérifiée le 19-12 06:44 UTC : `main` = `8eacc201`, 0 PR ouverte, CI verte (ci, e2e-isolation,
security-static), Alembic **0119**, recette `11fff2b4` (supervision `mf_monitor` active depuis 06:40), présentation
`00d2534d` → candidat **`0c144291` gelé** (installation planifiée le 21-12, hors phase 12). Score officiel **89/100**
inchangé. Protection de `main` : 9 contrôles requis, administrateurs soumis ; analyse de secrets, protection à la
poussée et Dependabot activés le 19-12.

Migrations réservées : **0120 → P12-11**, **0121 → P12-12**. Fichiers réservés attribués (vague 1) :
App.tsx, Layout.tsx → P12-07/08 ; authz + schema.d.ts → P12-07/08 puis P12-12 (intégration sérialisée).

| Lot | Priorité | Statut | Branche / PR | Dépend de | Preuve / reste |
|---|---|---|---|---|---|
| P12-01 Présentation | P0 | EN TEST | — | candidat gelé | **`minefleet demo verify` 41/41 sur le candidat `0c144291`** (19-12 07:25 UTC, base jetable, `demo seed --profile small --seed 42` à la date du jour, procédure de `recharger.sh`) ; à refaire sur l'instance après l'installation du 21-12 ; répétitions 20-12 et 21-12 non encore faites. Piège relevé : un ancrage futur (`--anchor` > aujourd'hui) fait échouer le contrôle GPS (`END_BEFORE_START`) — ne pas l'utiliser |
| P12-02 Hors ligne iPhone | P0 | BLOQUÉ (terrain) | — | appareil du propriétaire | correctifs #1074/#1076 en recette `11fff2b4` ; protocole en 9 étapes à exécuter ; NON QUALIFIÉ TERRAIN |
| P12-03 Hors ligne Android | P0 | BLOQUÉ (terrain) | — | 2 appareils physiques | émulation CI seulement |
| P12-04 Généralisation hors ligne | P0 | EN DÉVELOPPEMENT | `feature/final99-p12-04-offline-generalisation` | P12-02/03 pour la qualification | écriture préalable étendue aux saisies éligibles |
| P12-05 Capacité OVH | P0 | EN TEST | `feature/final99-p12-05-audit-ovh` | — | `docs/audit/final99-phase12/P12-05_AUDIT_OVH_2026-12-19.md` ; RAM ≈ 3,0 Go, swap plein, disque 82 % ; plan chiffré, aucun nettoyage exécuté |
| P12-06 DSIG AI Gateway | P1 | BLOQUÉ (activation) | — | P12-05 | préparation P11-04 fusionnée ; mémoire insuffisante ; fenêtre après le 26-12 |
| P12-07 Copilote (interface) | P1 | EN DÉVELOPPEMENT | `feature/final99-p12-07-copilote-interface` | P12-06 pour l'IA | socle P11-05 |
| P12-08 Centre de pilotage IA | P1 | EN DÉVELOPPEMENT | (même branche que P12-07) | — | statuts réels uniquement |
| P12-09 RAG documentaire | P1 | NON COMMENCÉ | — | P12-06 (embeddings) | — |
| P12-10 OCR | P1 | NON COMMENCÉ | — | P12-06 | — |
| P12-11 Ingestion | P1 | EN DÉVELOPPEMENT | `feature/final99-p12-11-ingestion-missions` | — | migration 0120 : événements de mission |
| P12-12 Data marts | P1 | EN DÉVELOPPEMENT | `feature/final99-p12-12-fait-rotations` | P12-11 (chaîne Alembic) | migration 0121 : fait rotations |
| P12-13 Rentabilité | P1 | BLOQUÉ (méthode) | — | décision financière | méthode de répartition non approuvée (#1003) |
| P12-14 GPS | P1 | EN DÉVELOPPEMENT | `feature/final99-p12-14-gps-arrets-zones` | — | arrêts, temps par zone, distances explicites |
| P12-15 IoT / Smart Wheel | P1 | NON COMMENCÉ | — | matériel | qualification matérielle en attente |
| P12-16 Carburant, dispatch, prédictif | P1 | NON COMMENCÉ | — | données représentatives | — |
| P12-17 Observabilité | P1 | EN TEST | — | — | sondes disk, ai, database, audit-partitions, normalization actives sur la recette (19-12) |
| P12-18 Performance | P1 | NON COMMENCÉ | — | P12-05 (pas de charge sur VPS saturé) | — |
| P12-19 DR et sécurité | P1 | NON COMMENCÉ | — | second hôte | — |
| P12-20 Enterprise et UX | P1 | NON COMMENCÉ | — | P12-18, P12-19 | — |

### Clôture de la phase 12 (réconciliée le 22-12-2026)

Le tableau ci-dessus garde l'état du 19-12. État final, preuve par PR fusionnée (9/9 contrôles) ou document :

| Lot | Statut final | Preuve | Reste |
|---|---|---|---|
| P12-01 Présentation | **LIVRÉ** | démonstration `0c144291` installée le 21-12, `demo verify` 41/41 ([P13-14](../audit/final99-phase13/P13-14_EXPLOITATION_2026-12-21.md)) | — |
| P12-02 Hors ligne iPhone | BLOQUÉ (terrain) | — | essai sur appareil du propriétaire |
| P12-03 Hors ligne Android | BLOQUÉ (terrain) | émulation CI (Pixel 7) | 2 appareils physiques |
| P12-04 Généralisation hors ligne | **FUSIONNÉ** | #1085, #1090 | qualification terrain (P12-02/03) |
| P12-05 Capacité OVH | **FAIT** | #1084 ; suivi #1112 | nettoyages partagés sur accord |
| P12-06 DSIG AI Gateway | BLOQUÉ (vitesse du modèle) | audit [P13-10](../audit/final99-phase13/P13-10_P13-11_IA_IOT_2026-12-22.md) : contrat compatible, 0,41 jeton/s sur Contabo | propriétaire et hébergeur |
| P12-07 Copilote (interface) | **FUSIONNÉ** | #1088 | — |
| P12-08 Centre de pilotage IA | **FUSIONNÉ** | #1088 | — |
| P12-09 RAG documentaire | NON COMMENCÉ | — | après P12-06 |
| P12-10 OCR | NON COMMENCÉ | — | après P12-06 |
| P12-11 Ingestion | **FUSIONNÉ** | #1089 (Alembic 0120) | — |
| P12-12 Data marts | **FUSIONNÉ** | #1087 (Alembic 0121) ; écran #1123 | — |
| P12-13 Rentabilité | BLOQUÉ (méthode) | #1003 | décision financière |
| P12-14 GPS | **FUSIONNÉ** | #1086, #1092 | seuils à qualifier par l'exploitation |
| P12-15 IoT / Smart Wheel | AUDITÉ | [P13-11](../audit/final99-phase13/P13-10_P13-11_IA_IOT_2026-12-22.md) | banc matériel |
| P12-16 Carburant, dispatch, prédictif | PARTIEL | #1094 (mesure des données, sans modèle), #1106 | données représentatives |
| P12-17 Observabilité | EN TEST | sondes actives sur la recette | alerte éprouvée par incident injecté |
| P12-18 Performance | NON COMMENCÉ | — | hôte de banc (swap saturé) |
| P12-19 DR et sécurité | PARTIEL | #1093 ; restauration isolée 23,2 s et 26 s | second hôte |
| P12-20 Enterprise et UX | **FUSIONNÉ** | #1091 ; réconcilié en P13-15 (#1127) | — |

## Phase 13 — Enterprise Recovery, Functional Completion & QA (21 et 22 décembre 2026)

Baseline du 21-12 matin : `main` rouge (galerie dépendante de l'ordre), recette `11fff2b4` (0119), démonstration
`0c144291` gelée. Lots partagés avec une autre session (#1110). Fusion autorisée seulement à 9/9 contrôles sur la
tête exacte. Score officiel **89/100**, verdict **NO-GO commercial** : inchangés. Audit détaillé :
[AUDIT_P13_ETAT_2026-12-21.md](../audit/final99-phase13/AUDIT_P13_ETAT_2026-12-21.md).

| Lot | Statut | PR / preuve | Reste |
|---|---|---|---|
| P13-01 tenant-isolation | **FAIT** | #1103, #1108, #1111 | — |
| P13-02 dépendances backend | **FAIT** | #1096, #1101 | — |
| P13-03 TypeScript 7 | **FAIT** (report documenté) | #1102 | quand openapi-typescript acceptera TS 7 |
| P13-04 autres mises à jour | **FAIT** | #1095, #1097, #1098, #1100, #1104, #1105 | — |
| P13-05 hors ligne | PARTIEL | #1120 ; #1130 (4 tests datés qui auraient cassé le 22-12 et le 25-12) | qualification physique : NOT_RUN |
| P13-06 données | PARTIEL | #1121 ; #1123 (écran d'analyse et export) | EXPLAIN sur base dimensionnée |
| P13-07 GPS et dispatching | PARTIEL | #1107, #1121 | traceur physique : NOT_RUN |
| P13-08 carburant et maintenance | PARTIEL | #1106 | modèle prédictif : données représentatives |
| P13-09 tour de contrôle et rapports | **FAIT** (testable) | #1123, #1124 (cockpits = cartes du serveur pour 8 rôles, refus sans lecture) | méthode de marge : direction |
| P13-10 IA DSIG | AUDITÉ | #1129 | activation : propriétaire |
| P13-11 IoT et Smart Wheel | AUDITÉ | #1129 | banc matériel : NOT_RUN |
| P13-12 UX et recette | **FAIT** (testable) | #1111, #1125, #1126, #1128 ; matrice [MATRICE_ECRANS_ROLES_FORMATS.md](../qa/MATRICE_ECRANS_ROLES_FORMATS.md) | essai sur vrai téléphone |
| P13-13 sécurité | **FAIT** (testable) | #1109, #1114–#1120 | audit externe : propriétaire |
| P13-14 exploitation et DR | PARTIEL | #1112, #1113, #1115 | second hôte, essai de charge : NOT_RUN |
| P13-15 livraison et pilote | **FAIT** (documentaire) | #1127 ([DOSSIER_LIVRAISON_PILOTE.md](../enterprise/DOSSIER_LIVRAISON_PILOTE.md)) | décisions humaines |

Défauts corrigés pendant la phase : D1–D7 (audit du 21-12), puis **D8** (P2) : quatre tests hors ligne à date
fixe, dont un a rendu `frontend` rouge sur toutes les branches le 22-12 à 07:00 UTC (#1130 ; recherche des autres
cas par horloge avancée de 30, 90 et 365 jours). Aucun P0 ni P1 ouvert sur le périmètre testé.

Mise à jour de la recette vers `main` : **en attente de l'accord du propriétaire**, après la démonstration du 22-12.
Index des preuves et plan de release : [INDEX_PREUVES_ET_RELEASE_P13.md](../audit/final99-phase13/INDEX_PREUVES_ET_RELEASE_P13.md).
