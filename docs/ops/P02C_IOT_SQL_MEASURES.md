# P02-C — Mesures SQL des lectures Smart Wheel (13 décembre 2026)

Mesures locales sur machine partagée (6 vCPU), PostgreSQL 16 en conteneur (2 Gio, 3 CPU, `fsync=off`), en processus, sans HTTP ni concurrence. Elles comparent un avant et un après ; **ce n'est pas une capacité de production**.

Volume synthétique : 1 site, 240 capteurs, 31 jours à une mesure par 10 minutes, soit 1 071 360 mesures (634 Mo), 53 638 observations et 10 793 décisions. Lectures sous `mf_app`, RLS active.

## Constat

psycopg prépare les requêtes répétées. Après une dizaine d'appels sur une même connexion, PostgreSQL peut retenir un plan générique, choisi sans connaître les bornes de dates ni le capteur. Les connexions du pool restant ouvertes, la dégradation est durable.

Même lecture, 16 appels successifs (ms) : `68 22 35 33 54 43 25 29 26 30 | 572 457 426 470 454 430`. `pg_prepared_statements` confirme la bascule : 5 plans spécifiques, puis 6 génériques. Un `EXPLAIN` isolé ne la montre pas.

## Correction

`plan_cache_mode=force_custom_plan` sur les connexions de l'API (`app/core/db.py`).

| Lecture | p50 avant | p50 après | p95 avant | p95 après |
|---|---:|---:|---:|---:|
| Historique 31 j, limite 500 | 85,0 ms | 19,2 ms | 136,1 ms | 25,8 ms |
| Observations 7 j, limite 100 | 68,0 ms | 15,1 ms | 113,9 ms | 21,8 ms |
| Observations 31 j, limite 500 | 497,1 ms | 27,2 ms | 842,7 ms | 36,9 ms |
| Décisions 31 j, limite 500 | 136,2 ms | 21,7 ms | 191,4 ms | 27,5 ms |

Contrepartie mesurée : la planification à chaque appel ajoute environ 0,3 ms par requête simple (clé primaire 0,77 → 1,15 ms ; chargement des droits 0,98 → 1,25 ms).

## Décisions

- Aucun index ajouté : avec le bon plan, aucune de ces lectures ne dépasse 50 ms au p95 sur deux passages.
- À surveiller : les observations d'un capteur lisent toutes celles du site sur la période, puis filtrent. Au-delà d'environ 500 000 observations par site et par mois, porter `sensor_id` dans `iot_wheel_review_event` (migration) serait à mesurer.
- Non mesuré : écritures concurrentes, pool sous charge, autres modules.

## Reproduire

Sur une base **jetable** `minefleet_<lot>_test` migrée : `psql -f scripts/iot/bench_sql.sql` en super-utilisateur, puis, depuis `backend/`, `python ../scripts/iot/bench_reads.py --plans`.

# Compilation JIT coupée (13 décembre 2026)

## Constat

La Tour de contrôle mettait 3,9 s pour 23 010 signaux ouverts. `EXPLAIN (ANALYZE)` attribue 3 526 ms sur 3 937 à la compilation JIT de 209 fonctions. PostgreSQL l'active dès que le coût **estimé** dépasse 100 000 et la refait à chaque exécution.

## Correction

`jit=off` sur les connexions de l'API. Volume synthétique : 10 sites, 100 000 alertes GPS, 50 000 OT, 100 000 mesures de roue, 20 000 revues jamais résolues. Deux passages alternés de 15 appels, machine partagée chargée ; médianes :

| Lecture | JIT actif | JIT coupé |
|---|---:|---:|
| Liste, page 1 | 3 923 / 3 895 ms | 363 / 336 ms |
| Liste, page 100 | 4 491 / 3 913 ms | 448 / 348 ms |
| Liste, signaux du jour (661) | 99 / 125 ms | 126 / 129 ms |
| Liste, un site (301) | 48 / 45 ms | 67 / 51 ms |
| Synthèse des 10 sites (P03-B) | 542 / 497 ms | 321 / 270 ms |

Les petites lectures ne gagnent rien : leurs écarts sont du même ordre que le bruit entre passages. Le coût restant suit le nombre de signaux ouverts ; aucun index n'est ajouté.

Les traitements qui ouvrent leur propre connexion ne sont pas concernés. Accès simultanés : section suivante. Non mesuré : gros rapports d'autres modules, seuls susceptibles de tirer profit du JIT.

## Reproduire

Base jetable migrée et vide : `psql -f scripts/control_tower/bench.sql`, puis, depuis `backend/`, `python ../scripts/control_tower/bench_reads.py --plans`.

# Tour de contrôle sous accès simultanés (13 décembre 2026)

Même volume synthétique (23 010 signaux ouverts). Chaque client enchaîne 15 fois la liste puis la synthèse, **sans aucune pause**. PostgreSQL 16 plafonné à 3 processeurs et 2 Go, machine partagée chargée, sans HTTP. Deux passages :

| Clients | Liste p50 | Liste p95 | Synthèse p50 | Synthèse p95 | Débit |
|---:|---:|---:|---:|---:|---:|
| 1 | 351 / 348 ms | 917 / 669 ms | 303 / 312 ms | 436 / 406 ms | 2,8 / 2,9 par s |
| 5 | 671 / 603 ms | 1 389 / 1 551 ms | 577 / 472 ms | 977 / 835 ms | 7,5 / 8,1 par s |
| 10 | 1 296 / 1 347 ms | 2 342 / 2 506 ms | 962 / 1 121 ms | 1 925 / 1 761 ms | 8,2 / 7,5 par s |

**Lecture** : le débit plafonne vers 8 lectures par seconde dès 5 clients ; au-delà, les temps s'allongent sans erreur. C'est cohérent avec environ 0,35 s de calcul par lecture sur 3 processeurs, mais la saturation du processeur n'a pas été relevée pendant l'essai.

**Portée** : un écran ouvert relit la liste et la synthèse une fois par minute ; ces clients sans pause sont bien plus exigeants que des utilisateurs. Ce n'est pas une capacité garantie : ni HTTP, ni écritures concurrentes, ni matériel de production.

**Piste si le besoin se confirme** : le coût suit le nombre de signaux ouverts, ici surtout des revues de roue jamais résolues. Les traiter réduit le coût avant toute optimisation.

Reproduire : `python ../scripts/control_tower/bench_reads.py --clients 10` (10 au plus).

# Cinq sources supplémentaires (13 décembre 2026)

Même banc, complété de 3 000 pneus, 2 500 documents, 200 actions HSE, 500 échéances et 20 000 positions refusées (10 traceurs). Même base, deux passages alternés ; médianes :

| Lecture | 7 sources | 12 sources |
|---|---:|---:|
| Liste, page 1 | 315 / 351 ms | 388 / 343 ms |
| Liste, page 100 | 343 / 328 ms | 398 / 422 ms |
| Liste, signaux du jour | 121 / 95 ms | 146 / 187 ms |
| Liste, un site | 60 / 62 ms | 93 / 92 ms |
| Synthèse des 10 sites | 297 / 303 ms | 351 / 349 ms |
| Débit, 5 clients sans pause (un passage) | 9,4 par s | 7,6 par s |

La liste passe de 23 010 à 24 420 signaux. Aucun index ajouté.

# Indicateurs de la page d'accueil (13 décembre 2026)

Même banc (500 engins, 50 000 ordres de travail, dont environ 8 600 sur 30 jours). Médianes de 8 lectures :

| Lecture | 30 jours | 90 jours |
|---|---:|---:|
| Fiabilité, avant | 1 038 ms | 3 019 ms |
| Fiabilité, colonnes utiles et jointures | 263 ms | 547 ms |
| Coûts | 128 ms | 111 ms |
| Qualité des données | 91 ms | 101 ms |
| Carburant | 26 ms | 17 ms |
| Rotations | 11 ms | 11 ms |

Résultats de fiabilité identiques avant et après (empreinte de la réponse complète, deux périodes). Le banc ne contient
ni main-d'œuvre, ni pièces, ni pesées, ni carburant : ces lectures sont donc sous-estimées ici.
