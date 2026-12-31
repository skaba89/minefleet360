# P14-04 — Données, analytique et performances SQL (2026-12-25)

Périmètre : `backend/app/marts` (`/analytics/production`, `fuel`, `maintenance`, `availability`, `rotations` et leurs
exports CSV), vues des migrations 0116 et 0121. Aucune migration, aucun index créé. Ce document n'est pas un
engagement de service.

## 1. État

| Objet | État |
|---|---|
| Rapprochement des KPI avec leurs sources | Fait ; un défaut prouvé et corrigé (§3) |
| Tests ajoutés | `backend/tests/test_analytics_reconciliation.py` : 5 réussis localement, base jetable |
| `EXPLAIN (ANALYZE, BUFFERS)`, p50 / p95 sur base dimensionnée | **NOT_RUN** : VPS saturé, commandes lourdes arrêtées sur consigne (§5) |
| Scripts de mesure `scripts/marts/` | Écrits, **jamais exécutés** |

## 2. Contrat par KPI

Règles communes : jour = jour **local** du site (fuseau du site, sinon de la société) ; société isolée par la RLS ;
sites filtrés par l'API selon la permission ; montants, litres et durées en décimal exact (chaînes dans le JSON,
mêmes chaînes dans le CSV) ; inconnu = `null` au JSON, cellule vide au CSV.

| Fait | Mesure | Source | Unité | Jour | Absence de donnée |
|---|---|---|---|---|---|
| Production | `rotations_completed` | `rotation` terminée ; site et matière de la `mission` | nombre | déchargement | Pas de ligne pour un jour sans rotation |
| Production | `measured_net_kg`, `measured_rotations` | `weighing_ticket` non annulé : pont-bascule, ou saisie dégradée approuvée | kg, nombre | déchargement | `measured_net_kg` = 0 si rien n'est pesé : à lire avec `measured_rotations` et `unweighed_rotations` (§4) |
| Production | `pending_net_kg`, `pending_rotations` | saisie dégradée non approuvée | kg, nombre | déchargement | Séparé du mesuré, jamais additionné |
| Production | `unweighed_rotations` | rotation sans pesée vivante | nombre | déchargement | C'est le compteur de l'inconnu ; aucune estimation |
| Production | `cycle_seconds_total` | déchargement − début de chargement | s | déchargement | Bornes garanties par la base |
| Rotations | `cycle_seconds` et étapes | `rotation` | s | déchargement | Rotation abandonnée absente ; aucune étape absente pour une rotation terminée |
| Carburant | `approved_liters`, `pending_liters` | `fuel_issue`, `fuel_issue_decision` | L (3 décimales) | demande, site de la sortie | Sans décision : en attente ; rejet compté à part, sans litres |
| Maintenance | `work_orders_closed`, `corrective_repair_seconds` | `work_order` clôturé, hors rejeté ou annulé | nombre, s | clôture, site **actuel** de l'engin | Pas de ligne sans clôture |
| Maintenance | `labour_minutes` | `work_order_labour` | min | clôture de l'OT | 0 = aucune saisie : non distingué d'un temps nul (§4) |
| Maintenance | `parts_cost_known`, `parts_currency` | `spare_part_movement` `ISSUE` lié à l'OT | devise du mouvement | clôture de l'OT | `null` si plusieurs devises, ou si aucune sortie n'est valorisée ; partiel si `parts_issues_unvalued` > 0 ; 0 sans aucune sortie |
| Disponibilité | `service_seconds`, `downtime_seconds`, `failures` | `vehicle`, `work_order` | s, nombre | jour civil local, site **actuel** | Jour à venir absent ; jour en cours partiel ; sans date de mise en service, engin réputé en service |

## 3. Rapprochement

**Défaut corrigé.** Un jour dont toutes les sorties de pièces sont non valorisées rendait `parts_cost_known = 0`,
sans devise : la vue 0116 fait la somme d'un ensemble vide. Test rouge avant (`assert ('0' is None)`), vert après.
Correction dans `backend/app/marts/read.py` (`_unknown_cost`), donc commune à l'API, au CSV et à `mart-read`. La vue
elle-même rend toujours 0 à qui la lit en SQL direct : la corriger demanderait une migration.

Cas ajoutés, sans autre écart trouvé :

| Cas | Résultat |
|---|---|
| Pesée annulée sans correctif, puis nouvelle pesée | La rotation redevient « sans pesée », puis compte une fois ; égal à `/dispatch-indicators` |
| Saisie dégradée approuvée puis annulée | Aucun tonnage |
| Renvoi à l'identique d'une pesée | Aucun double compte |
| Mission annulée pendant la 3e rotation | Les 2 rotations terminées restent, la 3e est absente |
| Même instant, deux sites de fuseaux différents | Deux jours distincts ; la réunion des filtres par site égale la lecture société ; un compte limité à un site ne lit que le sien |
| Carburant à minuit local, à la microseconde | Bon jour ; somme exacte au millilitre |
| OT clôturé de part et d'autre de minuit local ; OT annulé | Bon jour ; ni clôture, ni immobilisation, ni panne pour l'annulé |
| Changement d'heure (Europe/Paris) | 82 800 s et 90 000 s de service |
| Écran et CSV | Égaux cellule par cellule sur les cinq faits (disponibilité : jours révolus) |

Déjà couverts avant ce lot, non répétés : correction de pesée, IDOR, bornes de période, pagination, troncature et
journal de l'export, autre société, chevauchement d'immobilisations (`test_data_marts.py`, `test_analytics_api.py`,
`test_mart_rotation.py`).

## 4. Limites

- `measured_net_kg` et `labour_minutes` à 0 ne disent pas seuls « inconnu ». L'écran dispatch a la même convention
  pour le tonnage ; la changer toucherait le schéma d'API et le frontend, hors de ce lot.
- L'écran de fiabilité garde, pour les pièces, un montant connu de 0 avec `parts_cost_complete = false`.
- Changer le fuseau d'un site, ou le site d'un engin (maintenance, disponibilité), recalcule tout l'historique.
- `last_source_at` des rotations est l'heure du déchargement, pas celle de son enregistrement.

## 5. Mesures SQL : protocole (mesure synthétique au § 6)

Aucun plan, temps, p50 ou p95 n'a été relevé dans ce lot, et aucun volume synthétique n'a été chargé. Les seules
durées disponibles restent celles, fictives et anciennes, de `DATA_ENGINEERING_ARCHITECTURE.md` §10.5 (trois
exécutions, sans plan).

Pour rejouer, sur une machine disponible et une base `*_test` jetable, vide et migrée :

```
psql -v ON_ERROR_STOP=1 -1 -d minefleet_<lot>_test -f scripts/marts/bench.sql    # compte administrateur
cd backend && python ../scripts/marts/bench_reads.py --plans                      # compte mf_app, RLS active
```

`bench.sql` vise un peu moins de 100 000 lignes (deux sociétés, trois sites par société, 365 jours) ; compter les
lignes après chargement. `bench_reads.py` appelle les SELECT réels de l'API, 40 exécutions par cas. Pour la
disponibilité, `EXPLAIN` ne montre que l'appel de la fonction : son plan interne demande `auto_explain`.
Recréer la base vide ensuite.

**Depuis le 30-12 : workflow manuel `bench-marts`** (`.github/workflows/bench-marts.yml`). Il rejoue ces deux
commandes sur une base jetable d'un serveur de la CI, jamais sur l'hôte partagé, et conserve volumes, plans et
p50/p95 dans l'artefact `bench-marts` (30 jours). Lancement : `gh workflow run bench-marts.yml --ref main`. Mesure
synthétique à un seul client : elle ne vaut ni capacité ni engagement de service.

**Lecture du schéma, sans mesure.** Le filtre de jour porte sur une expression qui dépend du fuseau du site, et
`rotation` n'a aucun index sur `unloaded_at` (quatre index : clé primaire, rotation ouverte, séquence, identifiant
par société). Piste à éprouver, **non proposée comme décision faute de preuve** : index partiel
`rotation (tenant_id, unloaded_at) WHERE status = 'COMPLETED'`. Seul, il pourrait servir `last_source_at` et les
écrans dispatch, qui filtrent sur l'instant ; les faits n'en profiteraient qu'avec une borne supplémentaire sur
`unloaded_at` dans la requête.

## 6. Mesure synthétique du 30-12-2026 (workflow `bench-marts`, run 52701203110)

Commit `9119671b`, runner GitHub 4 vCPU et 15,7 Go, PostgreSQL/PostGIS 16 jetable, compte `mf_app`, RLS active,
40 exécutions par cas, un seul client, en processus (sans HTTP). Volume `bench.sql` après chargement : rotations
43 500, sorties de carburant 5 500, ordres de travail 1 500, engins 60 (deux sociétés fictives). **Ce n'est ni une
capacité, ni un engagement de service** : un seul client, cache chaud, données fictives, machine différente du serveur.

| Cas | p50 (ms) | p95 (ms) | max (ms) | lignes |
|---|---|---|---|---|
| production, 30 j | 43,2 | 44,1 | 45,6 | 90 |
| production, 366 j | 172,0 | 175,0 | 181,9 | 1121 |
| production, 30 j, un site | 26,0 | 26,7 | 26,8 | 30 |
| production, dernière source | 57,9 | 59,1 | 59,3 | 1 |
| fuel, 30 j | 8,2 | 8,5 | 8,9 | 411 |
| fuel, 366 j | 36,3 | 36,8 | 55,4 | 4997 |
| fuel, 30 j, un site | 3,7 | 4,5 | 5,8 | 131 |
| fuel, 366 j, un engin | 2,4 | 2,8 | 3,8 | 100 |
| fuel, dernière source | 4,7 | 4,7 | 6,6 | 1 |
| maintenance, 30 j | 11,2 | 11,4 | 11,5 | 102 |
| maintenance, 366 j | 47,7 | 53,0 | 59,4 | 1350 |
| maintenance, 30 j, un site | 104,6 | 106,5 | 109,0 | 32 |
| maintenance, 366 j, un engin | 8,6 | 8,9 | 9,1 | 27 |
| maintenance, dernière source | 4,2 | 4,5 | 4,6 | 1 |
| availability, 30 j | 9,6 | 9,9 | 10,5 | 1500 |
| availability, 366 j | 105,3 | 107,2 | 113,3 | 18300 |
| availability, 30 j, un site | 11,1 | 11,5 | 11,8 | 480 |
| availability, 366 j, un engin | 96,7 | 99,2 | 113,3 | 366 |
| availability, dernière source | 1,2 | 1,3 | 1,7 | 1 |
| rotations, 30 j | 42,8 | 43,8 | 46,2 | 3200 |
| rotations, 366 j | 109,8 | 110,7 | 114,6 | 39000 |
| rotations, 30 j, un site | 27,6 | 28,7 | 44,6 | 1024 |
| rotations, 366 j, un engin | 13,0 | 13,5 | 13,6 | 780 |
| rotations, dernière source | 19,1 | 19,6 | 19,6 | 1 |
| rotations, 366 j, page 100 | 122,6 | 124,5 | 125,4 | 39000 |
| rotations, 366 j, export | 512,9 | 585,1 | 608,8 | 39000 |

Lecture :
- 25 cas sur 26 sous 180 ms au p95. L'export annuel des rotations (39 000 lignes) atteint 585 ms au p95.
- Anomalies à instruire : la maintenance filtrée sur **un site** (106 ms) est dix fois plus lente que sur toute la
  société (11 ms) ; la disponibilité d'**un engin** sur 366 jours (99 ms) coûte presque autant que la société entière
  (107 ms). Les plans montrent des estimations de lignes très basses (1 à 7 lignes prévues pour 1 350 réelles) qui
  conduisent à des boucles imbriquées : piste à éprouver, **aucun correctif proposé sans mesure ciblée**.
- La dernière source des rotations (59 ms) reste compatible avec l'absence d'index sur `unloaded_at` (§ 5) ; l'index
  partiel évoqué n'est toujours pas proposé comme décision.

Plans complets et volumes : artefact `bench-marts` du run (30 jours).

**Suite, maintenance par site** : cause trouvée dans le plan (auto-jointure du CTE `joined` sur son agrégat par
devise, CTE matérialisé sur tout l'historique et relu 1 350 fois). Corrigée par la migration 0122 (vue en une
passe, mêmes lignes, équivalence testée ; #1169). **Remesuré le 30-12** (run 52859176937, commit `805f2c8d`,
même runner, même volume) :

| Cas maintenance | p95 avant (0116) | p95 après (0122) | lignes |
|---|---|---|---|
| 30 j | 11,4 ms | 6,9 ms | 102 = 102 |
| 366 j | 53,0 ms | 11,4 ms | 1 350 = 1 350 |
| 30 j, un site | 106,5 ms | 6,1 ms | 32 = 32 |
| 366 j, un engin | 8,9 ms | 4,8 ms | 27 = 27 |

Les autres faits n'ont pas bougé (écarts de quelques pour cent, bruit du runner). Disponibilité
d'un engin : la fonction calculait toute la flotte puis l'appel filtrait l'engin ; corrigé par la migration 0123
(filtre engin dans la fonction, mêmes lignes, équivalence testée par engin ; #1172). **Remesuré le 31-12**
(run 52910910847, commit `10eeb33b`) : disponibilité d'un engin sur 366 jours **101,6 → 11,4 ms** au p95, 366 = 366
lignes. Ce passage du runner était plus lent dans l'ensemble : les faits NON modifiés (production, rotations)
prennent 11 à 17 % de plus, la flotte entière sur 366 jours aussi (111 → 129 ms) ; l'écart est attribué au
runner, pas au correctif, sans preuve plus forte qu'une comparaison sur deux passages.
