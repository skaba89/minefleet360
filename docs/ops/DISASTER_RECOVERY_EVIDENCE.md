# Preuve de reprise après sinistre — rapport de campagne R1 (modèle)

- **Objet** : modèle de rapport exigé par `docs/ops/PROTOCOLE_RESTAURATION_EXTERNE.md` §3 (« à créer ») :
  il accueille la preuve datée de l'exercice réel « sauvegarde → coffre externe → restauration isolée »
  (14 contrôles), les incidents simulés et la procédure de reprise consensuelle. Un exercice qui échoue
  produit malgré tout ce rapport : il documente l'écart à corriger avant nouvelle campagne — jamais une
  « réussite partielle ».
- **Alimente** : `docs/qa/GO_NO_GO.md` condition n° 2 (et prérequis terrain n° 3 « Restauration externe R1 »),
  `docs/ops/PROTOCOLE_PILOTE.md` prérequis 2, `docs/audit/COMMERCIAL_READINESS_CURRENT.md` § inconnues n° 5.
- **Statut du modèle** : vide jusqu'à la première campagne réelle. Le round-trip synthétique automatisé
  en CI (chiffrement, transfert, checksum, restauration isolée, gates RLS — job `backup-restore`) prouve
  la **mécanique** ; ce rapport ne peut être rempli que par l'exercice **réel** du protocole (règle mission
  §5 : jamais de déclaration de compatibilité sans essai matériel réel). **Ne jamais pré-remplir de valeur
  mesurée.**

## 0. Cibles proposées (à figer par l'exploitant avant la campagne — signature requise)

| Cible | Proposition | Justification | Statut |
|---|---|---|---|
| **RPO** (perte de données maximale) | ≤ 24 h | sauvegarde quotidienne (`infra/deploy/backup.sh`, cron) ; la fenêtre de perte maximale est l'intervalle entre deux sauvegardes | proposition — à figer |
| **RTO** (durée de remise en service) | ≤ 4 h | durée mécanique mesurée en CI (dump→chiffre→transfert→restore→gates) largement inférieure ; la marge couvre téléchargement depuis le coffre, décryptage, probes et smoke API en conditions réelles | proposition — à figer |
| Profondeur de reprise locale | 7 points de récupération | rétention locale actuelle de `backup.sh` (7 fichiers) ; à recaler si la politique coffre diffère | proposition — à figer |

La campagne mesure le **réel** et le compare à la cible figée ; si la cible n'est pas tenue, le rapport
l'enregistre comme écart (§4) avec action corrective — pas comme un échec de restauration.

## 1. Pré-campagne (conditions préalables P1–P5 du protocole)

| Prérequis | Preuve consignée (référence + horodatage) |
|---|---|
| P1 — coffre configuré hors dépôt (`offsite.env`, mode 600/400) | |
| P2 — clé GPG récupérable hors hôte, testée sur un autre poste | |
| P3 — approbation explicite consignée (approbateur, date, périmètre) | |
| P4 — image API du SHA audité disponible localement | |
| P5 — espace disque suffisant (sorties `docker system df`, `df -h`) | |

## 2. Identification de la campagne

| Champ | Valeur |
|---|---|
| Date, opérateur, approbateur | |
| Environnement source (staging/…) et objet restauré | |
| Coffre utilisé (type, objet, checksums) — sans secret | |
| SHA audité / image API utilisée pour le smoke | |
| Cibles figées (RPO/RTO) au jour de la campagne | |

## 3. Exercice nominal — les 14 contrôles du protocole

Pour chaque contrôle : horodatage UTC début/fin, durée, exit code, référence de la preuve produite
(fichier journal, capture sans secret). Copier la table telle quelle depuis
`docs/ops/PROTOCOLE_RESTAURATION_EXTERNE.md` §1 et la remplir.

| # | Contrôle | Horodatages / durée | Exit code | Preuve |
|---|---|---|---|---|
| 1 | Sauvegarde opérationnelle (`time bash backup.sh`) | | | |
| 2 | Chiffrement (destinataire GPG attendu) | | | |
| 3 | Transfert externe (`upload-offsite-backup.sh`) | | | |
| 4 | Contrôle d'intégrité (checksums local vs coffre) | | | |
| 5 | Conservation (politique de rétention du coffre) | | | |
| 6 | Téléchargement depuis le coffre | | | |
| 7 | Décryptage | | | |
| 8 | Restauration sur instance isolée jetable | | | |
| 9 | Contrôle du schéma (tête Alembic restaurée) | | | |
| 10 | Contrôle RLS (gates fail-closed `verify-restore.sh`) | | | |
| 11 | Démarrage API (`/api/v1/health`, `/api/v1/ready`) | | | |
| 12 | Mesure RPO/RTO (définitions du protocole §1.12) | | | |
| 13 | Vérification des alertes (sonde fraîchette + incident) | | | |
| 14 | Procédure de reprise consensuelle (cf. §5) | | | |

## 4. Incidents simulés (au moins un par campagne, hors séquence nominale)

| Incident | Comportement constaté | Exit code | Détection (sonde/moniteur) |
|---|---|---|---|
| Archive absente du coffre | | | |
| Archive corrompue (1 octet altéré) | | | |
| Clé GPG absente | | | |

## 5. Procédure de reprise (le réflexe d'incident, écrit pendant la campagne)

1. Déclenchement : qui décide, sur quel signal (sonde fraîchette, moniteur, alerte).
2. Séquence : ordre exact des étapes 6 → 11 du protocole avec commandes, durées mesurées et points de
   décision (rollback vers un point de récupération plus ancien si le checksum échoue).
3. Responsabilités : opérateur, approbateur, communication.
4. Post-incident : analyse de la cause, recalage éventuel des cibles, nouvelle campagne.

## 6. Mesures et décision

| Champ | Valeur |
|---|---|
| **RPO mesuré / cible figée** | / |
| **RTO mesuré / cible figée** | / |
| Gates RLS et schéma : résultats | |
| Écarts et actions correctives (PR/tickets) | |
| **Décision : preuve R1 acquise (oui/non)** — périmètre exact | |

- **Critère de fin** (protocole §3) : rapport daté complet avec RPO/RTO mesurés sur un environnement
  isolé réel. Un échec à une étape produit malgré tout le rapport.
- Après la campagne : consigner la ligne GO/NO-GO correspondante (condition n° 2 / prérequis n° 3) avec
  la référence de ce rapport, puis réévaluer `docs/audit/COMMERCIAL_READINESS_CURRENT.md`.

## Annexe A — Exercice préliminaire du 16 décembre 2026 (hors campagne R1)

**Ce n'est pas la campagne R1.** Les cibles du §0 ne sont pas signées, aucun incident n'a été simulé (§4) et la
procédure de reprise (§5) n'a pas été rédigée en séance. Cet exercice prouve seulement, sur l'hôte réel de recette
et avec le coffre réel, la chaîne « objet du coffre → téléchargement → décryptage → restauration isolée → API ».
Accord du propriétaire : 16 décembre 2026 (levée des blocages, stockage externe Backblaze B2).

| Élément | Mesure réelle |
|---|---|
| Hôte | VPS OVH de recette (partagé), instance `minefleet` (`MF_ENV=staging`, sociétés fictives uniquement) |
| Coffre | Backblaze B2, compartiment dédié MineFleet (distant `MF_OFFSITE_REMOTE` de `offsite.env`, préfixe `minefleet/staging`) |
| Objet restauré | `minefleet-20261216T021701Z.dump.gpg`, envoyé par la sauvegarde quotidienne (`backup.sh`, 02:17 UTC) ; empreinte publiée à l'envoi `6a19d4f7a805d5cbe48e05076db9b1faff714a8467fa005e952d1527c96b56e8` |
| Commande | `verify-offsite-backup.sh minefleet-20261216T021701Z.dump.gpg --api-image ghcr.io/skaba89/minefleet360/api@sha256:3b54142d…` (image de la version en service, tête 0076) |
| Début / fin | 2026-12-16 07:24:37 UTC → 07:25:01 UTC, code de sortie 0 |
| Durée mesurée (téléchargement → décryptage → restauration → API prête) | **24 s** (`OFFSITE_RESTORE_OK … duration_seconds=24`) |
| Âge de l'objet au début de l'exercice (RPO observé) | 5 h 07 min |
| Contrôles | 110 tables restaurées ; propriétaires, droits et RLS par société validés (gates de `verify-restore.sh`) ; API restaurée démarrée avec `mf_app`, `/health` et `/ready` en 200 |
| Instance jetable | réseau isolé, sans volume persistant ; aucun conteneur ni réseau restant après l'exercice (contrôlé) |
| Journal | conservé hors dépôt sur l'hôte, `~/minefleet-release/preuves/offsite-restore-20261216T0724Z.log`, SHA-256 `3a79d81c0737c9852c4b06b8d1922be002249d88a33e1198989b281e99a5b199` (aucun secret : contrôlé) |

Contrôles du §3 couverts par cet exercice : 6, 7, 8, 10, 11 et en partie 3 (objet présent dans le coffre) et 12
(durée et âge mesurés, cibles non figées). Non couverts : 1, 2, 4, 5, 9 (tête restaurée non relevée séparément),
13 et 14.

**Écart constaté (à corriger avant la campagne R1, contrôle 13).** Deux chaînes de sauvegarde externe coexistent
sur l'hôte. Celle du dépôt (`backup.sh` → `upload-offsite-backup.sh`) réussit chaque nuit. Une ancienne chaîne
installée hors dépôt le 23 novembre (crontab utilisateur : envoi à 02:35 UTC, contrôles à 03:05 et 03:08,
alertes à 03:10 et 03:40) **échoue tous les jours depuis le 26 novembre** : sa clé d'application n'est plus
autorisée que pour un autre compartiment. Elle émet donc chaque nuit des alertes (« confirmation Backblaze
absente », e-mail et Telegram) qui ne reflètent pas l'état réel de la sauvegarde. Décision attendue du
propriétaire : retirer l'ancienne chaîne et brancher la supervision sur celle du dépôt.

## Annexe B — Campagne du 16 décembre 2026

Rapport rempli : `docs/ops/DR_CAMPAGNE_R1_2026-12-16.md`. Cibles figées par le propriétaire (RPO 24 h, RTO 4 h),
14 contrôles et 3 incidents conformes, RTO mesuré 23,2 s. P2 prouvé le jour même (déchiffrement sur le poste du
propriétaire, empreinte identique) : **R1 acquise** sur le périmètre recette, instance isolée.
