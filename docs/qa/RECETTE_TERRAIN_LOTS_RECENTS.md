# Cahier de recette terrain — lots clos en CI (#618 → #633)

## Scénario 7 — Parcours d'administration d'une société fictive (#633)

| | |
|---|---|
| Référence CI | `e2e/administration.spec.ts` — câblé le 30 nov dans le job `e2e-isolation` (étape dédiée, preuve CI 9/9) |
| Prérequis | compte **TENANT_ADMIN** fictif (`minefleet seed-fictif`) ; enforcement MFA désactivé sur l'environnement de recette |
| Étapes | 1) connexion interface TENANT_ADMIN ; 2) créer un site ; 3) inviter un utilisateur (suffixe unique) ; 4) gérer ses rôles ; 5) retrouver l'action dans le journal d'audit |
| Attendu | chaque écriture visible en interface **et** dans le journal d'audit ; données uniques par exécution |
| Preuve à consigner | exécution CI verte + journal d'audit de la société fictive |

## Scénario 8 — Saisie du parc et du personnel par l'interface (#633)

| | |
|---|---|
| Référence CI | `e2e/saisie.spec.ts` — câblé le 30 nov (même étape) |
| Prérequis | compte **TENANT_ADMIN** fictif ; environnement sans données du tenant cible |
| Étapes | 1) créer un véhicule **sans passer par l'API** (immatriculation flotte `UI-…` unique) ; 2) immobiliser puis remettre disponible ; 3) créer le personnel ; 4) affecter le résultat |
| Attendu | le parcours interface complet aboutit à une affectation cohérente avec le parc créé |
| Preuve à consigner | exécution CI verte + constat d'affectation sur les données fictives |

## Scénario 9 — Double authentification (MFA) réelle, après réparation de la spec (#633 puis réparation du 30 nov)

| | |
|---|---|
| Référence CI | `e2e/mfa.spec.ts` — **hors CI : dérive avérée en trois défauts** révélés par la CI (sélecteur navigation ambigu → corrigé `exact: true` ; doublon `role=status` → corrigé `p[role="status"].success` ; ③ après connexion en deux étapes le lien « Sécurité » n'est pas trouvé — shell non garanti après le succès affiché par la page de connexion). Deux correctifs réels livrés, recâblage en attente d'une exécution locale par le propriétaire de la spec |
| Prérequis | compte **WORKSHOP_CHIEF** fictif utilisé par aucun autre scénario ; application d'authentification réelle sur un téléphone de recette |
| Étapes | 1) activer la MFA en interface (mot de passe + secret TOTP) ; 2) conserver les 10 codes de récupération ; 3) se déconnecter ; 4) se reconnecter **avec le code à 6 chiffres** ; 5) vérifier qu'un code erroné est refusé ; 6) désactiver avec mot de passe + code d'un pas non encore utilisé |
| Attendu | activation, connexion en deux étapes, refus des codes erronés ou déjà utilisés, désactivation propre (retour à l'état initial) |
| Preuve à consigner | exécution CI verte après réparation + le parcours rejoué avec une vraie application d'authentification (la CI simule le TOTP, la recette terrain valide l'usage réel) |

## Mapping vers les prérequis GO pilote (`docs/qa/GO_NO_GO.md`)

| Scénario de ce cahier | Prérequis GO alimenté |
|---|---|
| 1 (reset staging) | recette staging (prérequis de tout le reste) |
| 3 (profil 4 yeux) | qualification des profils techniques miniers |
| 4-5 (quarantaine, tardif) | fraîchette GPS réelle sur traceur qualifié (prérequis traceur physique) |
| 6 (rapport/revues/publication) | cycle d'approbation minier en conditions réelles |
| 7-8 (administration, saisie) | revue et recette des items marqués COMPLET ET VÉRIFIÉ (DEV) |
| 9 (MFA) | durcissement sécurité compte (C-03) en conditions réelles |
| — (coffre R1) | prérequis n° 3, hors périmètre de ce cahier (`docs/ops/DISASTER_RECOVERY_EVIDENCE.md`) |
| — (juriste) | prérequis n° 1, hors périmètre de ce cahier (`docs/audit/LEDGER_BRUT_RETENTION_OPTIONS.md`) |

**Après chaque scénario** : cocher la ligne matrice correspondante (§4 du document de continuité) et
dater la preuve ; un scénario non rejouable sur staging reste COMPLET ET VÉRIFIÉ (DEV), jamais « vérifié
terrain ».
