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
