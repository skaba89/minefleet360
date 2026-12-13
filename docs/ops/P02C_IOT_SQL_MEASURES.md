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
