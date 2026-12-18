# Disque du VPS partagé : inventaire du 18 décembre 2026 (P9-28)

Inventaire **en lecture seule**, fait le 18-12-2026 vers 11:31 UTC avec `df -h`, `docker system df` et
`docker system df -v`, `docker images`, `docker ps -a`, `docker inspect` (montages et étiquettes uniquement)
et `du -sh` sur des dossiers sans secret. **Rien n'a été supprimé, arrêté ni modifié.** `docker buildx history`
n'a pas été utilisé (cette commande a déjà fait planter Docker sur ce serveur). Les autres projets hébergés ne
sont décrits qu'en nombres.

Inventaire précédent : [STOCKAGE_VPS_2026-12-17.md](../audit/preuves/staging/STOCKAGE_VPS_2026-12-17.md)
(P8-03). Sondes associées : [OBSERVABILITE_SONDES.md](OBSERVABILITE_SONDES.md).

## 1. Comparaison avec le 17 décembre

| Élément | 17-12 07:05 (avant P8-03) | 17-12 07:30 (après) | **18-12 11:31** |
|---|---|---|---|
| Disque `/` (96 Go) | 86 Go, 90 % | 79 Go, 83 % | **75 Go utilisés, 21 Go libres, 79 %** |
| Images Docker | 94, 29,6 Go (22,9 Go non utilisés) | — | 82, 26,0 Go (16,3 Go récupérables selon Docker) |
| Conteneurs | 87 (57 actifs), 66 Mo | — | 84 (49 actifs), 26 Mo |
| Volumes | 99, 10,5 Go (6,3 Go non rattachés) | — | 71, 9,3 Go (4,8 Go non rattachés) |
| Cache de construction | 5,0 Go | — | **9,4 Go** (2,5 Go récupérables) |
| Journaux systemd | 280 Mo | — | 24 Mo |
| `/var/log` | 590 Mo | — | 675 Mo |
| `/tmp` | 2,4 Go | — | 2,8 Go |
| Copies de travail MineFleet `~/mf-wt` | 5,0 Go | 2,0 Go | 3,8 Go (80 entrées) |
| `/opt/minefleet` (recette) | 4,7 Go | — | 4,7 Go |

L'objectif de moins de 75 % n'est **pas atteint** : il manque environ 3,1 Go (72 Go utilisés au plus). Depuis le
17-12, le cache de construction a presque doublé (+4,4 Go, tous projets confondus) et les copies de travail
MineFleet ont repris 1,8 Go.

## 2. Répartition par grande catégorie (18-12)

### Images

| Propriétaire | En service | Non utilisées | Taille propre des non utilisées* |
|---|---|---|---|
| MineFleet | 4 (recette `3965c691`, présentation `00d2534d`) | 4 | 0,77 Go |
| Images de base communes (PostGIS, Mailpit, Playwright) | 2 | 1 (Playwright `v1.64.1`) | 3,6 Go |
| Autres projets | 34 | 37, dont 6 étiquetées « rollback » | 5,3 Go (13,1 Go en taille apparente) |

\* Taille propre (« unique size ») : ce qu'une suppression libérerait réellement. Les couches partagées avec une
image conservée ne sont pas libérées.

### Volumes

| Propriétaire | Rattachés à un conteneur | Non rattachés |
|---|---|---|
| MineFleet | 5 : base de la recette, base de la démo, base de test jetable des copies de travail (1,5 Go), boîtes à lettres de capture | 4 : 0,22 Go |
| Autres projets (volumes nommés) | 34 : 2,7 Go | 12 : 0,9 Go |
| Volumes anonymes, propriétaire inconnu | 2 (vides) | **14 : 3,7 Go**, créés du 13 au 17-12 |

### Autres

| Élément | Taille | Propriétaire |
|---|---|---|
| Fonds de carte hors ligne `/opt/minefleet/infra/deploy/basemap` | 4,6 Go | MineFleet (recette) |
| Sauvegardes locales de la recette | 6,4 Mo | MineFleet (recette) |
| Conteneurs arrêtés | 35, quelques Mo | autres projets uniquement (aucun de MineFleet) |
| Cache de construction | 9,4 Go | partagé par tous les projets |
| Dossiers personnels | 28 Go | 22 dossiers MineFleet, dont les 5 principaux mesurés font ≈ 4,5 Go ; le reste appartient pour l'essentiel aux autres projets |

## 3. Correction importante par rapport au 17-12

L'inventaire du 17-12 présentait les volumes `minefleet-reset-20261125t090739z_*` et `…093602z_*` comme
« restes d'une remise à zéro du 25 novembre » et candidats à suppression. C'est **faux pour l'un d'eux** :
le conteneur de base de la recette (`minefleet-db-1`, en service) monte
`minefleet-reset-20261125t093602z_db-data`. **Ce volume est la base de la recette. Il ne faut jamais le
supprimer**, même s'il porte le nom d'une remise à zéro. À l'inverse, le volume `minefleet_db-data` du projet
compose d'origine (créé le 26-10, 133 Mo) n'est plus rattaché à rien. Il contient la base d'avant la remise à
zéro.

## 4. À préserver absolument

| Ressource | Pourquoi |
|---|---|
| Images de la recette `3965c691` (API `cf64d76d…`, web `03b0305f…`) | en service |
| Images de retour arrière de la recette `0c144291` (API `6d8d6fc1…`, web `a337a58b…`) | désignées par `rollback` dans le reçu de release ; présentes en local |
| Images de la présentation `00d2534d` (API `b9146604…`, web `7807c208…`) | démo du 22-12 |
| Volume `minefleet-reset-20261125t093602z_db-data` | **base de la recette** (§3) |
| Volume `minefleet-demo_db-data` | base de la démo |
| Fonds de carte (4,6 Go) et sauvegardes locales (6,4 Mo) | recette ; régénération des fonds longue, sauvegardes irremplaçables |
| Base de test jetable des copies de travail (volume anonyme de `mf-final99-db`, 1,5 Go) | utilisée par les agents de la phase 9 pendant la campagne |
| Dépendances JavaScript de `~/mf-wt/p8-18` | partagées par lien symbolique avec les autres copies |
| Images, volumes et sauvegardes des autres projets | relèvent de leurs propriétaires |

## 5. Candidats au nettoyage (aucun n'a été traité)

Aucune commande globale (`docker system prune`, `docker volume prune`, `docker image prune -a`) n'est
recommandée. Chaque ligne demande une décision explicite de son propriétaire, puis une suppression nominative.

| # | Candidat | Propriétaire présumé | Gain estimé | Risque | Décision requise |
|---|---|---|---|---|---|
| C1 | Images MineFleet `29d34f26` (API `2a9d4efa…`) et `d476717f` (web `2c191c73…`), sans conteneur ni reçu | MineFleet | 0,38 Go | faible : récupérables depuis le registre (à revérifier avant) | propriétaire MineFleet |
| C2 | Dépendances JavaScript de 4 copies de travail fusionnées et propres (`p8-07`, `p8-09`, `p8-13`, `cand`) | MineFleet (coordination) | ≈ 1,0 Go | faible : régénérables par `npm ci` ; vérifier qu'aucun agent n'y travaille | coordinateur FINAL99 |
| C3 | Image Playwright `v1.64.1-noble`, sans conteneur | MineFleet (tests navigateur locaux) | 3,6 Go | faible à moyen : 3,6 Go à retélécharger si des essais navigateur locaux reprennent ; la règle actuelle les interdit sur le VPS | propriétaire MineFleet |
| C4 | Volumes `minefleet-reset-20261125t090739z_db-data` (82 Mo) et `…_mail-capture` (vide), non rattachés | MineFleet | 0,08 Go | moyen : données d'une remise à zéro abandonnée, suppression irréversible ; faire un `pg_dump` hors serveur avant | propriétaire MineFleet |
| C5 | Volume `minefleet_db-data` (base d'avant la remise à zéro, 26-10), non rattaché | MineFleet | 0,13 Go | **élevé** : seule copie connue de cet état | conserver par défaut ; archivage hors serveur possible, sur décision écrite |
| C6 | Cache de construction | tous les projets | jusqu'à 2,5 Go (estimation Docker) | faible : constructions suivantes plus lentes ; jamais `docker buildx history` | tous les propriétaires, avec une fenêtre sans construction en cours |
| C7 | Images non utilisées des autres projets (37) | autres projets | jusqu'à 5,3 Go | variable : 6 sont des images de retour arrière | chaque propriétaire |
| C8 | Volumes anonymes non rattachés (14) | **inconnu** | 3,7 Go | **élevé** : contenu inconnu | identifier le propriétaire avant toute décision |
| C9 | Volumes nommés non rattachés des autres projets (12) | autres projets | 0,9 Go | élevé : données | chaque propriétaire |
| C10 | `/tmp` | inconnu, plusieurs utilisateurs | jusqu'à 2,8 Go | moyen : fichiers peut-être en cours d'utilisation | propriétaires du VPS |

### Pour passer sous 75 %

- **C1 + C2 + C3** (MineFleet seul, faible risque) : environ 5,0 Go, soit environ 70 Go utilisés, **≈ 73 %**.
- Sans C3 : environ 1,4 Go, soit **≈ 77 %**. Il faut alors ajouter C6 (cache de construction, décision
  collective) pour approcher 75 %.
- C8 (3,7 Go) suffirait seul, mais seulement après identification de son propriétaire.

Le cache de construction et les copies de travail regrossissent à chaque campagne. La sonde `disk` (§2 de
OBSERVABILITE_SONDES.md) signalerait ce dépassement par un avertissement à 75 % et une alerte à 90 %, si elle
est activée.

## 6. Commandes utilisées (lecture seule)

```
df -h /
docker system df
docker system df -v
docker images --digests --format '{{.Repository}}|{{.Tag}}|{{.ID}}|{{.Digest}}|{{.Size}}'
docker ps -a --format '{{.Names}}|{{.Image}}|{{.Status}}'
docker inspect --format '{{range .Mounts}}…{{end}}' <conteneur de base>
docker image inspect --format '{{json .Config.Labels}}' <image>
docker volume inspect --format '{{.Name}} {{.CreatedAt}} {{json .Labels}}' <volume>
du -sh <dossiers sans secret>
journalctl --disk-usage
```

Les identifiants d'images et de volumes MineFleet ont été rapprochés des reçus de release
(`release-state/current.json`, rubrique `rollback`, et reçus archivés hors dépôt), sans en lire aucun secret.
