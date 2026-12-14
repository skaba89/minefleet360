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

## Hors lot
Historique des résultats, seuils propres à un client, export.
