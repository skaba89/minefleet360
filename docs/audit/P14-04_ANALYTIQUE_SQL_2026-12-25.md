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

## 5. Mesures SQL : NOT_RUN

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
