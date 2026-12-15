# Qualité des données (P05-B)

Écran `/qualite-donnees`, menu « Performance & coûts ». `GET /api/v1/data-quality/report?site_id=&period_days=30` (1 à 90 jours). Lecture seule : le rapport constate, il ne corrige rien et ne calcule **aucun score**.

| Contrôle | À revoir quand | Permission du module |
|---|---|---|
| `VEHICLE_WITHOUT_METER_READING` | engin non retiré, de catégorie à compteur, sans aucun relevé | `fleet.meter.read` |
| `VEHICLE_METER_READING_STALE` | engin déjà relevé, mais pas pendant la période | `fleet.meter.read` |
| `VEHICLE_WITHOUT_RATED_PAYLOAD` | charge utile absente : surcharge non détectable | `fleet.vehicle.read` |
| `WEIGHING_ENTERED_MANUALLY` | bon non annulé saisi en mode dégradé | `dispatch.weighing.read` |
| `GPS_CLOCK_SUSPECT` | au moins une position à l'horloge suspecte, par engin et par site | `fleet.vehicle.read` |
| `PHYSICAL_SENSOR_WITHOUT_WHEEL` | capteur physique actif sans roue associée | `iot.registry.read` |

## Règles
- `supervision.quality.read` ouvre le rapport, aucune donnée. Chaque contrôle exige en plus la permission ci-dessus, sur ses sites.
- `not_authorized` liste les contrôles non exécutés. L'administrateur de société, qui ne lit pas les pesées, voit donc `WEIGHING_ENTERED_MANUALLY` dans cette liste.
- `NO_DATA` : rien à examiner. Ce n'est pas un résultat conforme.
- `to_review` est complet ; `examples` est limité à 5 lignes.
- Une sortie de carburant sans compteur n'est pas contrôlée ici : l'API la refuse déjà pour les engins équipés.
- Un constat n'est pas une faute : une pesée dégradée approuvée reste signalée.

## Synthèse
Le bouton « Rédiger une synthèse » produit un texte calculé à partir du rapport, éventuellement reformulé par la passerelle IA si elle est activée : [AI_GATEWAY.md](AI_GATEWAY.md).

## Mesure
Contrôle GPS, le plus lourd : 309 ms pour 864 100 positions synthétiques sur 60 jours (PostgreSQL local, période de 30 jours). Aucun index ajouté. À remesurer avant d'interroger le rapport en continu.

## Historique (FINAL99 P7, lot 08)
`POST /api/v1/data-quality/runs` (`supervision.quality.run` : administrateur de société, responsable d'exploitation de société ou de site), corps `{"site_id": null, "period_days": 30}`, en-tête `Idempotency-Key` **obligatoire**. L'exécution mesure les six contrôles et fige leurs totaux dans `data_quality_run` et `data_quality_result` (migration 0111, RLS forcée, ajout seul : modification et suppression refusées par trigger, même au propriétaire). Elle est journalisée (`data_quality.run`).

| État | Quand | Compteurs |
|---|---|---|
| `CONFORME` | au moins une donnée examinée, aucune anomalie | examinées > 0, anomalies = 0 |
| `NON_CONFORME` | au moins une anomalie | anomalies > 0 |
| `DONNEES_INSUFFISANTES` | rien à examiner : **jamais conforme** | 0 et 0 |
| `NON_AUTORISE` | l'exécutant ne lit pas le module sur **tout** le périmètre | absents |
| `NON_EVALUE` | temps d'exécution (60 s) épuisé avant ce contrôle | absents |
| `INDISPONIBLE` | requête en échec (`QUERY_FAILED`) ou plus longue que 15 s (`TIMEOUT`) | absents |

La contrainte `ck_data_quality_result_counts` impose ces couples état/compteurs dans la base. L'issue de l'exécution vaut `COMPLETE`, `PARTIAL` (au moins un contrôle `INDISPONIBLE` ou `NON_EVALUE` et au moins un mesuré) ou `FAILED` (rien de mesuré). Chaque contrôle tourne dans un point de sauvegarde : un échec n'annule pas les autres. Le message de la base n'est ni stocké ni renvoyé.

- **Périmètre** : un site (`site_id`) ou la société entière (`site_id` absent), réservée à une portée société ; un compte de site reçoit 422 sans `site_id`. Site hors portée, d'une autre société ou inconnu : 404 identique.
- **Contenu** : date, période, version de chaque contrôle (`check_version`), tables lues (`data_source`), nombre de données examinées et d'anomalies. Aucun exemple, aucune référence d'engin ni de personne. Le demandeur (`requested_by`) est gardé pour la traçabilité mais n'est jamais renvoyé ni exporté.
- **Rejeu** : même clé et même corps → même exécution, en-tête `Idempotency-Replayed: true`. Même clé, autre corps → 422 `IDEMPOTENCY_KEY_REUSED`. Deux envois simultanés de la même clé ne créent qu'une exécution (la seconde attend la première dans PostgreSQL).
- **Données tardives** : une exécution n'est jamais recalculée. Une donnée arrivée après elle n'apparaît que dans les exécutions suivantes ; la comparaison le montre.
- **Cohérence** : les contrôles d'une exécution sont mesurés l'un après l'autre (READ COMMITTED). Chacun décrit la base au moment de sa propre requête, pas un instantané commun.

### Lecture (`supervision.quality.read`)
- `GET /data-quality/history?check_code=&site_id=&executed_from=&executed_to=&page=&page_size=` : une ligne par exécution et contrôle, plus récentes d'abord, 200 lignes par page au plus. Sans `site_id`, toutes les exécutions lisibles : celles des sites de la portée, et celles de la société pour une portée société.
- `GET /data-quality/history/compare?site_id=&a_start=&a_end=&b_start=&b_end=` : par contrôle, nombre d'exécutions et d'états par période, dernier résultat, écart d'anomalies entre les derniers résultats mesurés (B − A). Par défaut, B = 30 derniers jours et A = même durée juste avant. Écart absent si l'un des deux côtés n'est pas `CONFORME` ou `NON_CONFORME`.
- `GET /data-quality/history/trend?site_id=&check_code=&start=&end=` : 60 derniers points par contrôle (90 jours par défaut) et un sens `HAUSSE`, `BAISSE`, `STABLE` ou `INDETERMINE`, du premier au dernier résultat mesuré. `DONNEES_INSUFFISANTES`, `INDISPONIBLE` et les autres états non mesurés n'entrent pas dans le sens. Il compte des anomalies, pas un taux : il ne dit pas si la situation est bonne.
- Comparaison et tendance portent sur un périmètre fixe : le site demandé, sinon les exécutions sur la société entière. Plages de 366 jours au plus.
- **Masquage** : un lecteur qui ne lit pas le module d'un contrôle sur le périmètre de l'exécution voit ce contrôle `NON_AUTORISE`, `masked: true`, sans compteur (ex. l'administrateur de société pour les pesées).

## Export (FINAL99 P7, lot 09)
`GET /data-quality/history/export` (`supervision.quality.export`, mêmes rôles que la lecture), mêmes filtres que l'historique. CSV UTF-8 avec BOM, séparateur « ; », cellules entre guillemets : conventions de `frontend/src/lib/csv.ts`. Colonnes : exécution, date d'exécution, début et fin de période (UTC), jours, périmètre (code du site ou « Société entière »), contrôle, libellé, version, domaine, résultat, données examinées, anomalies, erreur, provenance, issue de l'exécution, limites.

- Une cellule qui commence par `=`, `+`, `-`, `@`, une tabulation ou un retour chariot (après d'éventuels blancs) est préfixée d'une apostrophe, sauf un nombre ; les guillemets sont doublés.
- 5 000 lignes au plus ; `X-Export-Rows` et `X-Export-Truncated` le disent. `Cache-Control: no-store`.
- Chaque export est journalisé (`data_quality.history.export`) avec filtres, nombre de lignes et troncature.
- Ni compte, ni adresse, ni exemple : les masquages de la lecture s'appliquent.
- Pas de XLSX : aucune bibliothèque de tableur n'est dépendance du backend.

## Limites et hors lot
- **Seuils** : non configurables. Toute anomalie rend un contrôle `NON_CONFORME` et rien à examiner le rend `DONNEES_INSUFFISANTES`. Un seuil par client demanderait une table versionnée, une permission et un écran, et une valeur métier à faire approuver : hors lot.
- **Déclenchement** : par l'API seulement (bouton de l'écran). Aucune tâche planifiée et aucune commande en ligne : `trigger_source` n'accepte que `API`.
- **Retour arrière** de la migration 0111 : il supprime l'historique et n'est permis qu'en local, test ou CI (`guard_destructive`). Les autres données ne sont pas touchées (empreinte md5 vérifiée par `test_migration_round_trip_preserves_existing_data`).
- **Rétention** : aucune purge de l'historique.
- Aucune limite de fréquence : chaque exécution relance les six requêtes (voir « Mesure »).
