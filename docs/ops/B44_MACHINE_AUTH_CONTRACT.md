# B44 — Machine authentication and ingestion acceptance

Status: proposed security contract; no credential provisioning or exposed ingestion endpoint.

- Authenticate each gateway individually using a revocable credential over TLS.
- Resolve tenant and gateway from the authenticated credential, never from request scope.
- Resolve the sensor using its external identifier within the authenticated gateway.
- Reject inactive gateways, sensors, sites, tenants and missing ingestion entitlement.
- Keep physical and simulated provenance server-owned and distinct.
- Store only credential verifiers; never log raw credentials or payload secrets.
- Support rotation, revocation, rate limits and auditable credential lifecycle.
- Establish transaction-local tenant context before accessing protected measurements.
- Enforce the migration 0095 unique event key; concurrent identical submissions must not create duplicates.
- Preserve the original measurement on conflicting replay; return a bounded error without leaking another tenant's data.
- Reject cross-gateway and cross-tenant sensor references.
- Test missing, invalid, expired and revoked credentials and concurrent replay against isolated PostgreSQL.

No production activation until these controls and physical hardware interoperability are verified.

## Qualification P04-C (13 décembre 2026)

Statut : propriétés qualifiées par des tests exécutés sur PostgreSQL isolé ; toujours **aucune route publique d'ingestion IoT** ni matériel physique activé. Tests : `backend/tests/test_iot_ingestion_contract.py` (contrat pur) et `backend/tests/test_iot_machine_ingestion_security.py` (PostgreSQL réel, multi-sessions).

| Propriété | Preuve | Statut |
|---|---|---|
| Secret jamais en base, ni dans le SQL émis, ni dans les journaux | capture `before_cursor_execute`, `caplog` DEBUG, `row_to_json` des lignes identifiant et mesure | prouvée |
| Empreinte SHA-256 seule stockée, comparaison à temps constant | `hmac.compare_digest` sur deux empreintes de 64 caractères (espion) | prouvée |
| Identifiant d'un autre tenant, d'une passerelle sœur ou capteur d'un autre tenant | refus sans écriture | prouvée |
| Expiration (borne exclusive), identifiant pas encore valide, date naïve | refus | prouvée |
| Révocation immédiate (même transaction et sessions suivantes) | registre append-only `iot_credential_revocation` | prouvée |
| Rotation | second identifiant puis révocation de l'ancien ; les deux restent valides jusqu'à la révocation explicite (recouvrement choisi par l'exploitant, borné par `expires_at`) | prouvée, sans service dédié (écart) |
| Passerelle ou capteur RETIRED | refus | prouvée |
| Tenant suspendu, site désactivé | refus d'authentification (aligné sur le GPS) | **corrigée** |
| Limitation de débit | 60 requêtes authentifiées par minute et par identifiant, compteurs PostgreSQL partagés existants (`FailureLimiter`, espace `tokens`, clé `iot-gateway-credential:`), `RATE_LIMITED` 429 et `Retry-After: 60` ; les échecs d'authentification ne consomment pas le budget | **corrigée** |
| Rejeu identique, contenu divergent | `REPLAY` ou `CONFLICT` avec l'identifiant de la première mesure, jamais d'écrasement | prouvée |
| Rejeu concurrent identique ou divergent (deux sessions, barrière) | une seule ligne | prouvée |
| Horodatage trop ancien ou trop futur | `ValueError` avant écriture, aucune ligne | prouvée |
| Unité explicite obligatoire (kPa, bar, psi) et conversions | comparaison aux définitions exactes (1 psi = 0,45359237 × 9,80665 / 0,0254² Pa) à 10⁻⁹ près | prouvée |
| Chaîne ou booléen converti en valeur mesurée | `strict=True` sur pression, température et desserrage | **corrigée** |
| Pression hors plage après conversion, date sans fuseau | erreur de validation dès `TpmsRequest` (et non exception tardive) | **corrigée** |
| Corps trop volumineux, clé JSON répétée, NaN/Infinity, champ inconnu ou de périmètre | `decode_tpms_payload` : 4 Kio maximum, `VALIDATION_ERROR` 422 sans écho du contenu | **corrigée** (décodeur disponible, aucune route) |
| Source simulée produisant une mesure PHYSICAL | CHECK et clés étrangères composites refusent identifiant, capteur ou mesure PHYSICAL d'une source simulée, même en SQL direct ; `source_kind` refusé dans le corps | prouvée |

### Écarts documentés
- Aucun service ni route d'émission, de rotation ou de révocation d'identifiant, donc aucun événement d'audit de cycle de vie : à livrer avec la future route, sous permission et audit.
- Aucune fenêtre de recouvrement automatique : `UPDATE` est refusé au rôle applicatif ; le recouvrement résulte de l'émission d'un second identifiant avant la révocation de l'ancien.
- La limite de taille du corps HTTP et la limite par adresse source (GPS : 1 000 par minute avant authentification) devront être appliquées par la future route ; seul le décodeur borné existe.
- Les erreurs de fenêtre temporelle sortent en `ValueError` interne : la future route devra les traduire en `VALIDATION_ERROR`.
- Le facteur psi (6,894757293168) est tronqué à 4·10⁻¹⁴ près ; le modifier changerait les empreintes de rejeu déjà calculées.
- Refuser l'ingestion d'un tenant suspendu suit B44 et le GPS ; l'ADR demande de ne pas masquer une alerte active pour une suspension commerciale : politique à arbitrer avec HSE (les alarmes embarquées restent autonomes).
- Aucune compatibilité constructeur ni preuve matérielle : banc et pilote terrain restent requis.

## Suite P04-A / P04-C (13 décembre 2026)

La route HTTP d'ingestion, désactivée par défaut, et les routes d'émission, de liste et de révocation auditées sont décrites dans `docs/ops/IOT_HTTP_INGESTION.md`. Elles lèvent les quatre premiers écarts ci-dessus : cycle de vie, rotation bornée à deux identifiants, limites de taille et d'adresse, erreurs temporelles traduites en 422. Restent ouverts : l'arbitrage HSE sur la suspension et la qualification matérielle.
