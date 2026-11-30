# Cahier de recette terrain — lots clos en CI (#618 → #623)

- **Objet** : les lots ci-dessous sont **COMPLET ET VÉRIFIÉ (DEV)** — prouvés par la CI et la suite locale
  (7 116 passés / 0 échec au 29 nov, 35 tests miniers, contrat GPS 3 scénarios). La matrice de reprise
  (`MINEFLEET360_PROGRESS.md` §4) réclame pour chacun une **recette terrain sur staging** : ce cahier
  donne les scénarios à rejouer à la main, l'attendu exact, et le test automatisé qui sert de référence
  en cas d'écart.
- **Prérequis communs** : staging opérationnel selon `docs/ops/RECETTE_STAGING_VALIDATION.md` (phases A/B
  consignées), comptes de recette rôles variés (MFA selon réglage), données 100 % virtuelles (seed 42),
  `MINEFLEET_STAGING_URL` régulier. Chaque scénario est consigné dans un journal horodaté — jamais de
  secret ni de donnée réelle dans les preuves.
- **Règle d'écart** : un écart entre l'attendu et le staging prime sur la CI (divergence consignée dans
  le rapport, ticket ouvert) — la CI ne remplace pas la recette.

## Scénario 1 — Reset staging contrôlé (#618, staging-reset)

| | |
|---|---|
| Référence CI | `validate-staging-reset.sh`, runbook `docs/ops/STAGING_RESET_RUNBOOK.md` |
| Prérequis | approbateur désigné ; données de staging réputées jetables |
| Étapes | exécuter le reset scripté sur main ; vérifier : service health 200, seed démo présent (26 contrôles), environnements tenant isolés |
| Attendu | retour à un état connu reproductible, aucune trace de données précédentes |
| Preuve à consigner | horodatage, version déployée avant/après, sortie health, comptages seed |

## Scénario 2 — Traces d'échec e2e persistées (#619)

| | |
|---|---|
| Référence CI | workflow e2e (traces d'échec archivées comme artefacts) |
| Prérequis | accès aux artefacts de la dernière CI rouge (ou provoquer un échec bénin sur branche jetable) |
| Étapes | ouvrir l'artefact d'un run échoué ; retrouver le diagnostic d'étape (page, capture, journal) |
| Attendu | le diagnostic permet de nommer l'étape fautive sans rejouer à la main |
| Preuve à consigner | lien artefact, étapes fautive identifiée, temps de diagnostic |

## Scénario 3 — Cycle d'approbation du profil technique minier à 4 yeux (#620)

| | |
|---|---|
| Référence CI | `tests/test_mining_profile_approval.py`, `tests/test_mining_vehicle_profile.py` |
| Prérequis | deux comptes distincts (soumission + approbation, même société, pas le même humain) ; site avec profil technique versionné |
| Étapes | 1) soumettre le profil avec justification et échéance (`effective_until`) ; 2) vérifier le refus d'auto-approbation par le soumetteur ; 3) approuver depuis le second compte ; 4) pousser une date d'échéance passée et tenter une exploitation |
| Attendu | approbation double exigeante, profil expiré **rejeté**, résolveur avec repli vers la dernière version valide |
| Preuve à consigner | journal API (codes 2xx/4xx attendus), captures, horodatages des deux comptes |

## Scénario 4 — Quarantaine de l'horodatage futur (#621, migration 0094)

| | |
|---|---|
| Référence CI | `tests/test_gps_future_quarantine.py` |
| Prérequis | un traceur de recette (ou le transport téléphone) sur un véhicule de test ; politique GPS du site réglée |
| Étapes | 1) pousser une position horodatée **dans le futur** (recorded_at > now+2 min) ; 2) consulter la trace de quarantaine ; 3) pousser le même point à l'horodatage correct |
| Attendu | le point futur est **refusé/tracé hors rétention** (aucune position écrite), le point correct est accepté, horodatages jamais corrigés |
| Preuve à consigner | code retour du point futur, entrée de quarantaine (sans payload sensible), position saine ingérée |

## Scénario 5 — Contrat du tardif : silence puis reprise (#622)

| | |
|---|---|
| Référence CI | `tests/test_gps_late_state_contract.py` (3 politiques), `tests/test_gps_signal_loss.py` |
| Prérequis | traceur de recette ; `signal_loss_minutes` du site réglé (≥ 5) ; zones (géofence interdite + limite de site) créées |
| Étapes | 1) dernier point avant silence ; 2) attendre le délai et constater l'alerte SIGNAL_LOST (balayage) ; 3) reprendre l'émission : lot du silence dans l'ordre ; 4) lire les alertes de zone et SIGNAL_LOST |
| Attendu | SIGNAL_LOST fermé à la reprise au `max(opened_at, recorded_at)` ; transitions de zones datées du **temps mesuré** (`opened_at` = `recorded_at` du point), jamais de l'heure d'arrivée ; aucune alerte nouvelle pour un point plus ancien que le dernier |
| Preuve à consigner | alertes exportées (kind, opened_at, closed_at), horodatages bruts, comparaison arrivée vs mesure |

## Scénario 6 — Rapport de readiness, revues technique et HSE, publication (#623-preuve)

| | |
|---|---|
| Référence CI | `tests/test_mining_readiness_http.py` (6), services et verrous (8), concurrence (3), permissions (5) |
| Prérequis | comptes **OPS_MANAGER** et **HSE** distincts ; brouillon d'itinéraire minier prêt (révision avec graphique complet) ; tolérance qualifiée en vigueur |
| Étapes | 1) enregistrer le rapport de readiness (preuve d'état + tolérance) ; 2) revue **TECHNICAL** par OPS_MANAGER ; 3) tenter la revue HSE immédiatement (attendu : ordre imposé) puis la revue **HSE** ; 4) rejouer chaque revue (attendu : refus — chaque étape une fois) ; 5) publier ; 6) tenter une modification du graphique après publication |
| Attendu | publication avec **gel du graphe** (toute écriture sur révision publiée refusée), rejets documentés et audités, verrous invisibles mais effectifs (pas d'interblocage) |
| Preuve à consigner | journal complet des codes retour, historique des revues (`mining_review_read`), constat du gel |

## Mapping vers les prérequis GO pilote (`docs/qa/GO_NO_GO.md`)

| Scénario de ce cahier | Prérequis GO alimenté |
|---|---|
| 1 (reset staging) | recette staging (prérequis de tout le reste) |
| 3 (profil 4 yeux) | qualification des profils techniques miniers |
| 4-5 (quarantaine, tardif) | fraîchette GPS réelle sur traceur qualifié (prérequis traceur physique) |
| 6 (rapport/revues/publication) | cycle d'approbation minier en conditions réelles |
| — (coffre R1) | prérequis n° 3, hors périmètre de ce cahier (`docs/ops/DISASTER_RECOVERY_EVIDENCE.md`) |
| — (juriste) | prérequis n° 1, hors périmètre de ce cahier (`docs/audit/LEDGER_BRUT_RETENTION_OPTIONS.md`) |

**Après chaque scénario** : cocher la ligne matrice correspondante (§4 du document de continuité) et
dater la preuve ; un scénario non rejouable sur staging reste COMPLET ET VÉRIFIÉ (DEV), jamais « vérifié
terrain ».
