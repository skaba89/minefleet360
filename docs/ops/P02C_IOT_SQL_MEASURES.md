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

Les traitements qui ouvrent leur propre connexion ne sont pas concernés. Non mesuré : requêtes simultanées et gros rapports d'autres modules, seuls susceptibles de tirer profit du JIT.

## Reproduire

Base jetable migrée et vide : `psql -f scripts/control_tower/bench.sql`, puis, depuis `backend/`, `python ../scripts/control_tower/bench_reads.py --plans`.
