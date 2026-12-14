# Ingestion HTTP des passerelles IoT (FINAL99 P04-A / P04-C)

État : développée et testée sur PostgreSQL isolé avec des équipements **fictifs**. Désactivée par défaut, non déployée, sans qualification matérielle. L'activer sur un serveur exposé exige une décision du propriétaire.

## Chaîne

`POST /api/v1/iot/telemetry/tpms` → limite par adresse → jeton machine → type de contenu → corps borné (4 Kio, 10 s) → authentification de la passerelle → décodage strict → capteur résolu **dans** la passerelle → horodatage → débit par identifiant → écriture idempotente → observations à revoir → accusé → écran Smart Wheel (routes `history` et `reviews`).

Mesure et observations sont validées dans une seule transaction. Aucune transaction n'est ouverte pendant la réception du corps.

## Requête

`Authorization: Bearer iot_<tenant>.<identifiant>.<secret>`, `Content-Type: application/json` :

```json
{"sensor_external_id": "AV-G", "external_event_id": "evt-000123",
 "measured_at": "2026-12-13T10:00:00Z", "pressure": 7.5, "unit": "bar", "temperature_c": 41.5}
```

Tout autre champ est refusé, notamment `tenant_id`, `site_id` et `source_kind`, qui appartiennent au serveur. C'est un contrat interne MineFleet, pas un format constructeur.

| Réponse | Sens | Conduite de la passerelle |
|---|---|---|
| 200 `ACCEPTED` | mesure enregistrée | suivante |
| 200 `REPLAYED` | même événement, même contenu | suivante (renvoi sûr après perte de réponse) |
| 401 | jeton absent, inconnu, expiré ou révoqué, passerelle retirée, site ou société inactifs (cas non distingués) | arrêter, alerter l'exploitant |
| 404 | route désactivée, ou capteur inconnu de cette passerelle | ne pas renvoyer |
| 409 | même `external_event_id`, autre contenu ; la première mesure est conservée | ne pas renvoyer |
| 422 | message invalide, trop gros, trop lent, ou horodatage hors fenêtre | ne pas renvoyer |
| 429 | budget dépassé, `Retry-After: 60` | attendre puis renvoyer |

L'accusé ne contient ni observation ni seuil : l'équipement ne doit rien commander à partir de cette réponse. Les observations sont des éléments à revoir par une personne, pas des alarmes certifiées.

## Configuration

| Variable | Défaut | Rôle |
|---|---|---|
| `MF_IOT_TELEMETRY_ENABLED` | `false` | route absente (404) sinon |
| `MF_IOT_REVIEW_MIN_PRESSURE_KPA`, `MF_IOT_REVIEW_MAX_PRESSURE_KPA`, `MF_IOT_REVIEW_MAX_TEMPERATURE_C` | aucun | obligatoires à l'activation : l'API refuse de démarrer sans eux. À approuver par HSE et l'atelier |
| `MF_IOT_FUTURE_TOLERANCE_SECONDS` | 30 | avance d'horloge tolérée |
| `MF_IOT_MAXIMUM_AGE_SECONDS` | 3600 | âge maximal accepté |

## Identifiants machine

Permission `iot.credential.manage` : TENANT_ADMIN, et OPS_MANAGER sur ses sites. L'atelier ne l'a pas.

- `POST /iot/gateways/{id}/credentials` `{"expires_in_days": 1..365}` : 256 bits aléatoires ; jeton affiché **une seule fois**, empreinte SHA-256 seule conservée. Passerelle PHYSICAL en service, site actif et provisionnement IoT ouvert exigés.
- `GET /iot/gateways/{id}/credentials` : états `USABLE`, `EXPIRED`, `REVOKED`, sans secret ni empreinte.
- `POST /iot/gateways/{id}/credentials/{identifiant}/revoke` : effet à la requête suivante, rejouable, possible même provisionnement coupé.

Rotation : émettre le second identifiant, reconfigurer la passerelle, révoquer le premier. Deux identifiants utilisables au maximum. Une réponse d'émission perdue laisse un identifiant inconnu de l'exploitant : il apparaît dans la liste et se révoque. Audit : `iot.credential.issue` et `iot.credential.revoke`.

Écran : **Smart Wheel Safety → Passerelles → Identifiants**, visible des seuls rôles ci-dessus. Le jeton complet s'affiche une fois après l'émission ; il n'est gardé ni dans le stockage du navigateur ni dans un cache, et disparaît en quittant le panneau. La révocation demande une confirmation, qui prévient quand l'identifiant est le dernier utilisable. Les identifiants qui expirent dans 14 jours ou moins sont signalés dans la liste ; aucun rappel n'est envoyé.

## Limites de débit

- 60 messages par minute et par identifiant, comme les traceurs GPS. À un message par minute et par roue, une passerelle couvre 60 roues (dix engins à six roues). Tout message authentifié compte une fois, valide ou non.
- 1 000 requêtes par minute et par adresse avant authentification, soit le maximum de la fonction `app.auth_limit`. Clé distincte du GPS : derrière un même NAT, l'un ne bloque pas l'autre.
- **Plafond partagé** : les compteurs `tokens` sont limités à 10 000 clés actives, communes au GPS, à l'IoT et aux jetons de compte. Au-delà, toute nouvelle clé est refusée (429). L'enregistrement prend aussi un verrou global par espace de noms. C'est suffisant pour un pilote ; à mesurer, puis à séparer par migration, avant plusieurs milliers d'équipements.

## Limites connues

1. Seuils uniques pour toute l'instance. Un pneu de tombereau et un pneu de véhicule léger n'ont pas les mêmes : des seuils par site ou par type de pneu demandent une migration et des valeurs approuvées.
2. Une passerelle hors réseau au-delà de `MF_IOT_MAXIMUM_AGE_SECONDS` perd ses mesures (422). L'ingestion différée n'existe pas.
3. Un seul événement par requête ; capteurs `TPMS` seulement (pas `COMBINED`, température de moyeu ni desserrage).
4. Une société suspendue est refusée, comme pour le GPS. **Arbitrage HSE attendu** : la suspension commerciale doit-elle couper la surveillance des roues ?
5. L'écran des identifiants n'indique pas qui a émis ou révoqué : cette information est au journal d'audit.
6. Aucun modèle constructeur qualifié. Il faut un banc avec passerelle, capteurs et manomètre étalon.

## Retour arrière

`MF_IOT_TELEMETRY_ENABLED=false` coupe la route. Aucune migration : le lot utilise les tables 0095 à 0102.

Tests : `backend/tests/test_iot_telemetry_http.py`.
