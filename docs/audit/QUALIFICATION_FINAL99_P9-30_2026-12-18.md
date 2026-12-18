# Qualification FINAL99 — P9-30 — 18 décembre 2026

Base : `main` = `7018ade6` (#1067), tête Alembic 0116. Recette OVH sur `3965c691` (0113). Candidat de la présentation
du 22 : `0c144291`, inchangé. Grille : `docs/audit/COMMERCIAL_READINESS_CURRENT.md` §3 (grille imposée), mêmes règles
que les révisions du 17 novembre et du 14 décembre : seules comptent les preuves vérifiables et datées ; aucun point
pour une capacité non exercée sur le terrain, le matériel, un audit indépendant ou une validation juridique ou
commerciale.

**Score officiel : 89/100**, validé par le propriétaire le 18 décembre 2026 (« oui »), contre 86/100 depuis le
17 novembre. Verdict inchangé dans tous les cas : **NO-GO commercial, GO conditionnel pilote
fermé**.

## 1. Réconciliation des chantiers de la phase 9

| Catégorie | Chantiers | Preuve |
|---|---|---|
| Complet et qualifié | aucun chantier P9 | aucun lot P9 n'a été exercé en conditions réelles ; la recette porte `3965c691` (P9-01, P9-02, P9-05, P9-10 contrat, P9-14) sans recette métier dédiée |
| Complet côté code | P9-01 thème sombre, P9-08 qualité industrielle, P9-13 carburant, P9-15 GPS intelligence, P9-21 rapports (partie déterministe), P9-23 cockpits, P9-24 design résiduel, P9-25 sécurité | PR fusionnées, 9 contrôles verts : #1044, #1053, #1052, #1050, #1061, #1064, #1055, #1058, #1051, #1054, #1057 |
| Partiel | P9-05 journal d'ingestion, P9-06 normalisation, P9-07 data marts, P9-10 passerelle IA (contrat seul), P9-14 dispatching, P9-27 reprise (nouvel hôte en CI), P9-28 observabilité (sondes coupées) | #1048, #1056, #1063, #1045, #1047, #1067, #1062 ; restes au registre |
| En cours / en test | P9-02 hors ligne iPhone, P9-03 qualification Android et iOS, P9-04 présentation du 22 | iPhone **non résolu** sur l'appareil (essai du 18-12) ; parcours Android `hse-offline:161` intermittent en CI, diagnostic #1065 ; gel le 19-12 |
| Bloqué | P9-09 purge (durées), P9-11 copilote, P9-19 RAG, P9-20 OCR, P9-22 centre IA (passerelle non activée), P9-12 finance (méthode de coûts), P9-16 traceurs (matériel), P9-17 prédictif (labels), P9-18 Smart Wheel (seuils), P9-26 charge OVH (accès MFA), P9-29 commercial (tarifs, SLA, juridique) | décisions du propriétaire, matériel ou compétences externes |
| Non commencé | aucun | — |

## 2. Recalcul sur la grille imposée

| Axe | Poids | Ancien (17-11) | Officiel (18-12) | Preuve nouvelle depuis le 17 novembre |
|---|---:|---:|---:|---|
| Sécurité et isolation | 20 | 17 | 17 | isolation croisée **sur la recette réelle** : 164 lectures, 0 fuite (`docs/audit/preuves/staging/RELEASE_STAGING_2026-12-16_0c144291.md`, ligne G) ; contrôles P9-25, vues `security_invoker` vérifiées (#1063). Toujours **aucun audit de sécurité indépendant** : pas de point, par cohérence avec le 17-11 |
| Fiabilité et résilience | 20 | 15 | **16** | restauration depuis le **coffre externe réel** (Backblaze B2) le 16-12, clé récupérée et dump vérifié **hors hôte par le propriétaire**, 14 contrôles et 3 incidents conformes, RTO 23,2 s, RPO structurel 24 h (`docs/ops/DR_CAMPAGNE_R1_2026-12-16.md`) ; E3 et E4 corrigés ; remise en service sur hôte neuf exercée en CI (#1067, 15,6 s). Non compté : second hôte physique, E5 |
| Fonctionnalités métier | 20 | 18 | **19** | proposition du 14-12 (tour de contrôle, qualité des données, indicateurs, carburant jusqu'à l'atelier) confirmée et prolongée : cockpits, 8 rapports réconciliés chiffre à chiffre (22 tests), écarts et prévision carburant évalués, arrêts et attentes GPS, classement de dispatching explicable, data marts réconciliés. Pas 20 : prédictif, traceurs et Smart Wheel non qualifiés, coûts par contrat sans méthode |
| UX/UI et offline | 15 | 14 | 14 | thème sombre (25 paires ≥ 4,5:1), galerie 61 routes × 5 largeurs. **Essai iPhone non concluant le 18-12**, Android réel sur un seul appareil, défaut intermittent de session à la réouverture : pas de point |
| Exploitation DevOps/SRE | 15 | 14 | **15** | alertes **éprouvées sur la recette** : incident simulé, `ALERT` puis `RECOVERED` reçus par le propriétaire (16-12, `RELEASE_STAGING_2026-12-16_0c144291.md` et campagne R1 §3 n° 13) ; 2 mises à jour de recette par images signées avec sauvegarde et contrôles (16-12, 18-12). Non compté : charge sur la recette, sondes P9-28 non activées, disque à 79 % |
| Commercialisation SaaS | 10 | 8 | 8 | tarifs, contrat, SLA et revue juridique absents |
| **Total** | **100** | **86** | **89** | officiel depuis le 18-12 (validation du propriétaire) |

## 3. Objectifs 90, 95 et 99 : non atteints

Aucun des trois n'est atteignable sans preuve hors code. Conditions explicites, par axe :

| Pour atteindre | Condition nécessaire (non exécutable par le code seul) | Axe |
|---|---|---|
| **90** | iPhone et Android réels : essai hors ligne conforme sur 2 appareils (`docs/qa/PROTOCOLE_ESSAI_ANDROID_REEL.md`), défaut de session de P9-02 expliqué et corrigé | UX/UI +1 |
| | ou : test de charge sur la recette avec seuils signés (accès MFA du compte de charge) | DevOps (plafond atteint) / Fiabilité +1 |
| **95** | audit de sécurité indépendant sans constat critique ou élevé ouvert | Sécurité +2 |
| | exercice de reprise daté sur un **second hôte réel** avec le coffre B2, bascule DNS/TLS comprise | Fiabilité +1 |
| | traceur GPS physique qualifié (banc L1–L9, terrain T1–T10) | Métier +1 |
| | tarifs, contrat type et SLA approuvés | Commercial +1 |
| **99** | revue juridique guinéenne (géolocalisation, données des salariés, conservation) ; pilote fermé exécuté avec un client (`docs/ops/PROTOCOLE_PILOTE.md`) ; passerelle IA activée et qualifiée ; maintenance prédictive avec labels réels ou déclarée hors périmètre | tous |

## 4. Dernières conditions de la qualification industrielle

1. Pilote fermé signé et exécuté sur un site réel, avec données opérationnelles autorisées.
2. Revue juridique (Guinée) des traitements GPS et des données des salariés, durées de conservation fixées, purges activées.
3. Audit de sécurité indépendant.
4. Appareils réels : Android (2 appareils × 10 scénarios) et iPhone, hors ligne prouvé.
5. Traceur physique qualifié.
6. Second hôte réel et exercice de reprise de bout en bout.
7. Charge mesurée sur la recette et seuils signés.
8. Tarifs, contrat et SLA approuvés.
