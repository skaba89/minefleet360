# Stockage du VPS partagé — inventaire et nettoyage MineFleet (17 décembre 2026)

Chantier P8-03. Inventaire en lecture seule, puis nettoyage **réversible** limité aux ressources de MineFleet. Rien
d'un autre projet n'a été touché. Journal brut hors dépôt : `~/minefleet-release/preuves/p8-03-inventaire-20261217T0705Z.txt`.

## Avant (07:05 UTC)

| Élément | Valeur |
|---|---|
| Disque `/` | 96 Go, 86 Go utilisés, **90 %** |
| Images Docker | 94 images, 29,6 Go, dont 22,9 Go non utilisées par un conteneur, tous projets confondus |
| Volumes Docker | 99 volumes, 10,5 Go |
| Cache de construction | 5,0 Go |
| Journaux systemd / Docker | 280 Mo / 250 Mo |

## Ressources de MineFleet

| Ressource | Taille | Statut | Décision |
|---|---|---|---|
| Fonds de carte hors ligne (`/opt/minefleet/infra/deploy/basemap`) | 4,6 Go | utilisé par la recette | conservé |
| Copies de travail `~/mf-wt` (30) | 5,0 Go | branches fusionnées pour la plupart | dépendances JavaScript de 12 copies fusionnées et propres **retirées** (régénérables par `npm ci`) : 3,0 Go |
| Images de la recette (`0c144291`) et de la présentation (`00d2534d`) | ≈ 1,2 Go | en service | conservées |
| Images de retour arrière de la recette (`3b54142d…`, `12299700…`) | — | **absentes en local**, présentes dans le registre GHCR (vérifié) | à retirer du registre au moment d'un retour arrière ; à préchauffer avant toute nouvelle mise à jour |
| Anciennes images MineFleet `29d34f26` et `d476717f` | ≈ 0,6 Go | aucun conteneur | suppression possible (récupérables depuis le registre) — non faite, accord à donner |
| Volumes `minefleet-reset-20261125t090739z_*`, `…093602z_*` | ≈ 0,16 Go | restes d'une remise à zéro du 25 novembre ; l'un est encore rattaché à un conteneur arrêté | **non supprimés** (données, irréversible) — accord à donner |
| Image Playwright `v1.64.1` | 3,6 Go | tests navigateur locaux | conservée |
| Sauvegardes locales de la recette | 5,3 Mo (7 points) | rétention du script | conservées |

## Après (07:30 UTC)

Disque `/` : 79 Go utilisés, **83 %**. Une partie de la baisse vient d'autres projets, qui ont libéré de l'espace en
parallèle.

## Pour passer sous 75 %

Il faudrait libérer environ 7 Go de plus. MineFleet ne peut fournir qu'environ 0,8 Go supplémentaire (anciennes images
et volumes de novembre, avec accord). Le reste dépend des autres projets du VPS, notamment des 21 Go d'images non
utilisées, qui sont parfois des images de retour arrière, et des 6,5 Go de volumes non rattachés. Ce nettoyage relève
de leurs propriétaires : aucune commande globale (`docker system prune`, `docker volume prune`) n'est recommandée.
