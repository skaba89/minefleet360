# Phase 14 — plan de mise à jour de la recette et verdicts (25-12-2026)

**Statut : PLAN. Rien n'a été appliqué.** Il complète le [plan P13](../final99-phase13/INDEX_PREUVES_ET_RELEASE_P13.md) (§ 2 :
séquence, migrations, retour arrière, critères d'arrêt).

## 1. Vérifié le 25-12, en lecture seule, sur la candidate `dbfab481`

| Contrôle | Résultat |
|---|---|
| Signature Cosign et provenance SLSA, API et web | vérifiées |
| SBOM SPDX signé, `MF_SIGNED_SBOM=require` | vérifié pour les deux images cibles ; absent des images de retour arrière (antérieures à #1114, attendu) |
| Images | api `sha256:e2215884…`, web `sha256:9ea3c9ca…` (run 51075586276) |
| Base de la recette | saine, Alembic 0119 ; cible 0121 |
| Sauvegarde | `minefleet-20261225T021701Z.dump.gpg`, envoi hors site confirmé |
| `staging-release.sh plan` | **PLAN OK non obtenu** : arrêt sur le chemin du fond de carte, car la commande a été lancée depuis un autre dossier que `/opt/minefleet` |

Le plan complet demande de placer `/opt/minefleet` sur le commit cible. Ce dossier sert aussi aux sauvegardes et aux
minuteries de la recette : ce changement attend l'accord.

**Rejoué le 26-12 à 07:10 UTC depuis `/opt/minefleet` placé sur `a6988b78` : `PLAN OK`, code 0.** Images du run 51913149183
(api `sha256:35e3ef5f…`, web `sha256:102983bb…`), signatures, SLSA et SBOM signés vérifiés. Rien n'a été appliqué : la
recette reste sur `11fff2b4`, Alembic 0119.

## 2. Candidate

`main` a avancé après ce contrôle (#1132 à #1137). La candidate est la tête de `main` après les fusions décidées, avec 9/9
contrôles et ses propres images signées. Aucune migration n'est ajoutée par les PR de la phase 14 : 0119 → 0121.

## 3. Conditions avant exécution

1. Accord écrit sur le commit et la fenêtre. **Pas avant la fin de la démonstration Gestion Scolaire du 26-12** : même hôte.
2. Charge inférieure à 8, au moins 1,5 Go de mémoire disponible et 10 Go de disque libre. Seuils de travail.
3. `plan` rejoué depuis `/opt/minefleet` : `PLAN OK`.
4. Sauvegarde de la nuit présente hors site.
5. Restauration isolée récente : la dernière prouvée date du 19-12 (26 s). À rejouer.

Ordre de grandeur relevé en décembre : l'application a duré quelques minutes ; l'API est indisponible pendant son
remplacement. Aucune durée n'est garantie.

## 4. Verdicts

| Environnement | Verdict | Motif |
|---|---|---|
| Développement (`main`) | GO si 9/9 sur la tête | contrôles requis |
| Recette | NO-GO aujourd'hui | `PLAN OK` obtenu sur `a6988b78` ; accord d'application et essai de restauration récent manquants |
| Pilote fermé | préparation seulement (GO conditionnel) | essais physiques, avis juridique, recette R1–R6 absents |
| Commercial | **NO-GO** | audit externe, second hôte, tarifs, contrat et SLA absents |

Score officiel : **89/100**, inchangé. Aucun critère de 90, 95 ou 99 n'est rempli par cette phase.
