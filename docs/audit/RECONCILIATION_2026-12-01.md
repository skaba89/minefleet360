# Réconciliation des preuves — 1er décembre 2026

Base : `main@19b3cd21`. Sources : dépôt, API GitHub, lecture de code. **Aucun accès au VPS** pendant cet audit.
Score officiel **86/100 inchangé**, verdict de `docs/qa/GO_NO_GO.md` inchangé. La suite backend n'a pas été rejouée
ici : l'état backend repose sur la CI.

## 1. Affirmations reçues, confrontées aux preuves

| Affirmation | Constat | État |
|---|---|---|
| Candidat `19b3cd21` | dernier commit de `main`, 9/9 contrôles CI verts ; aucune PR ni issue ouverte au début de l'audit | Confirmé |
| Images signées (Cosign, SLSA) | `release-images` 46515106711 réussi sur `19b3cd21`, le 30 nov. 21:17 UTC, api et web | Confirmé (CI) ; signature non revérifiée ici |
| 7 116 tests backend | consigné dans `MINEFLEET360_PROGRESS.md` §5 | Documenté, non rejoué |
| 27/28 specs Playwright | 28 fichiers présents ; `ui-gallery` manuelle par conception | Confirmé pour le décompte |
| Migration candidate 0094 | tête `0094_gps_future_quarantine` | Confirmé |
| Migration active 0076 | preuves staging du 24 nov. ; état actuel de l'hôte non vérifié | Documenté |
| Migration isolée 0094 réussie, 125 tables | aucun rapport dans le dépôt | **Sans preuve versionnée** |
| Sauvegarde Backblaze B2 et restauration réelle réussies | aucune occurrence de Backblaze ; `DISASTER_RECOVERY_EVIDENCE.md` vierge ; §9.3 du suivi indique R1 absente | **Sans preuve versionnée** |
| Deux organisations fictives de recette | aucun rapport d'exécution sur l'hôte | **Sans preuve versionnée** |

Les trois dernières lignes ne sont pas déclarées fausses : leur preuve doit être versée au dépôt, sans secret.

## 2. Incohérences documentaires

- `MINEFLEET360_PROGRESS.md` §10 donne rc.6 (schéma 0072) en service ; `RELEASE_STAGING_2026-11-24_aab109e.md`
  décrit un hôte en 0076. Le document le plus récent doit être confirmé par une lecture sur l'hôte.
- L'étiquette `v0.1.0-rc.8` désigne un commit antérieur à la quarantaine GPS : le candidat n'a pas d'étiquette.
- `INEFLEET360_PROGRESS.md` (racine) est vide, ajouté par #614. Suppression proposée, non faite (règle 7).
- `FUNCTIONAL_COVERAGE.md` date du 12 nov. et ignore notamment les sous-traitants livrés ensuite.

## 3. Matrice d'audit

| Domaine | Fonctionnalité | État réel | Preuve | Écart | Risque | Priorité | Action | Acceptation |
|---|---|---|---|---|---|---|---|---|
| Exploitation | Restauration externe | Non démontrée | modèle R1 vierge | rapport, RPO/RTO | perte de données | P0 | remplir R1 | 14 contrôles datés |
| Exploitation | Release 0094 en REC | Candidat prêt | images 19b3cd21 | bascule non approuvée | retard REC | P0 | plan de cutover, étape ④ | reçu, santé, rollback |
| Sécurité | Protection du dépôt public | Absente | API : secret scanning, push protection et mises à jour Dependabot de sécurité désactivés | Gitleaks agit après le push | fuite de secret | P0 | activer dans GitHub | API `enabled` |
| Sécurité | Exposition d'informations | Dépôt public | adresse du staging et audits lisibles | visibilité non arbitrée | reconnaissance d'attaque | P0 | décider public ou privé | décision écrite |
| Sécurité | Jeton transmis par chat | À révoquer | suivi §9.6 | révocation non attestée | accès indu | P0 | révoquer | attestation |
| GPS | Traceurs constructeurs | Absent | registre limité à `minefleet-json-v1` | essai matériel | promesse fausse | P0 | essai modèle et firmware | L1–L9, T1–T10 |
| Mobile | Android réel | Non validé | émulation seule | appareils | perte de saisies | P0 | 2 appareils, 10 scénarios | rapport daté |
| Juridique | Géolocalisation des salariés | En attente | dossier Q1–Q7 | avis juriste | non-conformité | P0 | mandater | avis écrit |
| Télématique | IoT | Registre seul | `backend/app/iot/router.py` : aucune ingestion | ingestion, SIM, firmware | — | P2 | après choix matériel | banc d'essai |
| Dispatch | Recommandations | Interne, non exposé | `smart_recommendations.py` (« not an HTTP contract ») | route, écran, temps d'attente mesuré | décision mal fondée | P2 | exposer avec validation humaine | tests et recette |
| Carburant | Gestion | Présent | tests fuel | pompes et sondes | — | P2 | qualifier une sonde | rapport |
| Pneus | Cycle de vie | Présent | `test_tyres.py` | TPMS | — | P2 | qualifier un capteur | rapport |
| Vision, prédictif, BI, ERP | — | Absent | aucun module | tout | — | P3 | après pilote | — |
| Commercial | Site vitrine | Développé | PR #641 | coordonnées, avis juridique, captures | promesse fausse | P1 | compléter `site.json` | barrière de publication |
| Commercial | Prospects | Développé | PR #642 | interface, sauvegarde | — | P1 | fixer la conservation | recette |
| Commercial | CMS | Absent | contenu versionné seulement | édition, rôles, médias | — | P1 | choisir l'outil | ADR puis tests |
| Commercial | Démonstration publique | Partiel | seed et parcours démo en CI | base, réseau et expiration dédiés | fuite entre environnements | P1 | lot 13 | isolation testée |

## 4. Lots et dépendances

`A (ce document)`, `#641 site` et `#642 prospects` n'ont aucun fichier commun. Ordre de fusion : #641, #642, A.
Ensuite : CMS (dépend de #641 et du choix d'outil), démonstration isolée (dépend de la REC), captures produit
(dépendent de la démonstration), supports commerciaux (dépendent des textes validés).

Le benchmark concurrentiel n'a pas été refait : `AFTECH_POSITIONNEMENT_2026-11-30.md` et
`MARCHE_MINE_VERIFICATION_2026-11-30.md` datent de la veille. SOGIS, Kawtal et Targa Telematics restent à étudier.
