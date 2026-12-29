# Mode économie de la CI (préparé le 29-12-2026, désactivé)

**État : désactivé.** Rien ne change tant que la variable de dépôt `MF_CI_ECONOMY` ne vaut pas `true`. À activer
seulement si le dépôt devient privé et que le quota de minutes GitHub Actions ne suffit plus. Décision du propriétaire.

## Pourquoi

Mesures du 29-12 sur ce dépôt (durées des jobs, API GitHub) :

| Cas | Minutes de jobs |
|---|---|
| Un envoi sur une PR | environ 70 |
| Une fusion sur `main` (mêmes suites rejouées) | environ 80 |
| PR #1151 (deux envois et la fusion) | plus de 200 |
| Exécutions du 22 au 29-12 | 146 sur PR, 98 sur `main` : de l'ordre de 6 000 minutes, estimation |

Un dépôt privé sur un compte gratuit dispose d'un quota mensuel bien plus faible (environ 2 000 minutes selon la grille
GitHub connue au 29-12, **à vérifier sur le compte**). Une fois le quota épuisé, les contrôles requis ne passent plus et
aucune fusion n'est possible (constaté sur un autre dépôt le 27-12).

## Ce que fait le mode économie

Suites lourdes : `backend` (et `backup-restore`, qui en dépend), `tenant-suite` (parcours et galerie), `demo-journeys`.

| Événement | Mode normal (défaut) | Mode économie |
|---|---|---|
| PR qui touche du code | tout | tout |
| PR de documentation seule (`docs/**` ou `*.md`) | tout | suites lourdes **non exécutées** |
| Fusion sur `main` | tout | suites lourdes **non exécutées** |
| Chaque nuit à 02:23 UTC sur `main` | rien | tout |
| Lancement manuel (`workflow_dispatch`) | tout | tout |

`frontend`, `browser-smoke`, `ops-monitoring` et `security-static` tournent toujours. Une suite non exécutée apparaît
« skipped » ; GitHub la compte comme satisfaite pour la protection de `main`. Le contrôle `tenant-isolation` l'écrit
noir sur blanc : « NOT_RUN : mode économie … ce n'est pas un PASS ».

## Ce qu'on perd

- Après une fusion, l'état exact de `main` n'est revérifié que la nuit suivante. Deux PR vertes séparément peuvent
  casser `main` ensemble (la protection n'exige pas une branche à jour) : le passage nocturne le révèle, avec retard.
- Une PR « documentation seule » ne lance pas les suites lourdes : un fichier `.md` lu par un test (rare) passerait.

## Activer, vérifier, revenir

```
gh variable set MF_CI_ECONOMY --body true --repo skaba89/minefleet360    # activer
gh variable list --repo skaba89/minefleet360                              # vérifier
gh variable delete MF_CI_ECONOMY --repo skaba89/minefleet360              # revenir au mode normal
```

Après activation : surveiller le passage nocturne (`gh run list --event schedule`) ; un échec nocturne bloque toute
nouvelle fusion jusqu'à correction.
