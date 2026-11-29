# Runbook — remise à zéro du staging (issue #532)

Procédure d'effacement intégral des données métier et des comptes d'un environnement
**staging**, puis reconstruction progressive avec re-bootstrap du compte plateforme.
Le mécanisme est `minefleet staging-reset` ; ce runbook encadre son exécution humaine.

## Garanties du mécanisme (implémentées et testées)

- **Refuse production** : `MF_ENV=production` → refus immédiat, avant toute connexion.
- **Plan par défaut** : sans `--apply`, la commande ne fait que classer les tables et
  afficher le code de confirmation. Aucune écriture.
- **Double confirmation** : `--apply` exige `--confirm <code>`, où le code est dérivé du
  nom de la base, du nombre de tables à effacer et du volume de lignes constaté. Changer
  de cible ou de volume entre le plan et l'apply invalide le code.
- **Une seule transaction contrôlée** : l'effacement (enfants FK d'abord, passes répétées
  avec SAVEPOINT par table) est suivi de vérifications fermées avant commit — toutes les
  cibles vides **sauf le squelette d'identité plateforme** (le tenant `00000000-0000-4000-
  8000-000000000001` est conservé : le re-bootstrap du compte s'y rattache), référentiels
  et `alembic_version` intacts, politiques RLS et garde-fous append-only restaurés à
  l'identique, sinon **rollback** et code `STAGING_RESET_*` en sortie.
- **Classification fermée** : toute table non classable (ni `tenant_id`, ni référentiel
  listé) fait échouer le plan. Une évolution de schéma exige une mise à jour explicite
  de `backend/app/staging_reset.py` (KEEP_TABLES / DELETE_GLOBAL_TABLES).
- **Jamais** : `DROP DATABASE`, `alembic downgrade -v`, `TRUNCATE ... CASCADE` global,
  suppression du volume. Les partitions d'audit sont vidées par `DELETE` sur la table mère.
- **Journal JSONL sans secrets** : `staging-reset-<horodatage>.json` dans le répertoire
  courant (cible, nombre de tables, lignes supprimées, passes, durée, résultat) — aucune
  donnée de ligne n'y figure jamais.

## Prérequis (fenêtre de maintenance)

1. Accès au conteneur API du staging avec `MF_OWNER_PASSWORD` chargé (le mécanisme
   traverse les politiques RLS du rôle applicatif, comme les migrations).
2. L'accès PostgreSQL de contrôle (psql) pour les étapes de sauvegarde et de vérification.
3. L'accord explicite de la suppression (GO) et une fenêtre créneauée : le staging est
   partagé avec d'autres projets du VPS.

## Étape 1 — sauvegarde immédiate et vérifiable

```bash
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
pg_dump --format=custom --file="/home/ubuntu/minefleet-backups/minefleet-pre-staging-reset-${STAMP}.dump" "$DATABASE_URL"
sha256sum "/home/ubuntu/minefleet-backups/minefleet-pre-staging-reset-${STAMP}.dump" | tee "/home/ubuntu/minefleet-backups/minefleet-pre-staging-reset-${STAMP}.sha256"
pg_restore --list "/home/ubuntu/minefleet-backups/minefleet-pre-staging-reset-${STAMP}.dump" > /dev/null && echo "Archive lisible"
```

## Étape 2 — restauration de contrôle (avant tout effacement)

Ne jamais considérer la sauvegarde restaurable sans l'avoir restaurée :

```bash
bash infra/deploy/verify-restore.sh   # restauration isolée + contrôle ACL/RLS/API
```

Note : le smoke de `verify-restore.sh` prouve la restauration, **pas** le nettoyage ni le
bootstrap — les étapes suivantes les prouvent séparément.

## Étape 3 — gel des écritures et des producteurs GPS

- Arrêter les envois GPS des producteurs (côté clients) ou couper le worker d'ingestion.
- Arrêter l'API (`docker compose stop api`) : le reset est exécuté par le conteneur CLI,
  aucun autre accès d'application pendant la fenêtre.

## Étape 4 — plan (aucune écriture)

```bash
docker compose exec api minefleet staging-reset
# Cible : minefleet_staging — 115 table(s) à effacer, 10 conservée(s).
# Volume : N ligne(s) métier.
# Tables conservées : public.alembic_version, public.role, public.saas_plan, …
# Code de confirmation : XXXXXXXX
```

Vérifier : le nombre de tables, le volume, la liste des conservées (10 référentiels et
marqueurs de schéma). Toute surprise (table inconnue, volume aberrant) = arrêt.

## Étape 5 — apply avec double confirmation

```bash
docker compose exec api minefleet staging-reset --apply --confirm <CODE_AFFICHÉ>
# Effacement terminé : N ligne(s), k passe(s), 115 table(s) vidée(s).
# Journal : /app/staging-reset-<horodatage>.json
```

En cas de `STAGING_RESET_PROGRESS_STALLED` ou `STAGING_RESET_KEEP_MODIFIED` : la
transaction a été annulée, la base est intacte — collecter le journal et l'erreur, ne pas
retenter aveuglément.

## Étape 6 — validation des comptes et de l'API

1. Re-bootstrap du compte plateforme (mot de passe éphémère injecté sans affichage) :

```bash
MF_BOOTSTRAP_PASSWORD="$(openssl rand -base64 24)" \
  docker compose exec api minefleet create-platform-admin --email admin@example.com --name "Admin Plateforme"
```

2. Le système **refuse le double bootstrap** si un admin actif existe déjà — c'est la
   preuve que le compte a été créé et qu'il est actif (comportement testé par
   `backend/tests/test_staging_reset.py`).
3. Connexion réelle via l'API (authentification et MFA selon la politique du compte) :

```bash
curl -sS -X POST "$MF_API_URL/api/v1/auth/login" -H 'Content-Type: application/json' \
  -d '{"tenant_code":"PLATFORM","email":"admin@example.com","password":"…"}'
```

4. Contrôles de complétude : aucune donnée métier résiduelle.

```bash
docker compose exec db psql -U mf_owner -d minefleet_staging -c \
  "SELECT 'tenants métier', count(*) FROM public.tenant WHERE tenant_id <> '00000000-0000-4000-8000-000000000001'
   UNION ALL
   SELECT 'comptes', count(*) FROM public.user_account UNION ALL
   SELECT 'sessions', count(*) FROM public.auth_session UNION ALL
   SELECT 'audit', count(*) FROM public.audit_event"
# attendu : 0 partout (le tenant plateforme subsiste : 1 squelette pour le re-bootstrap)
```

## Étape 7 — rollback base en cas d'échec

```bash
pg_restore --clean --if-exists --dbname "$DATABASE_URL" \
  "/home/ubuntu/minefleet-backups/minefleet-pre-staging-reset-${STAMP}.dump"
bash infra/deploy/verify-restore.sh   # contrôle post-rollback
```

Le rollback restaure **toutes** les données antérieures (c'est la sauvegarde de l'étape 1).
Aucun rollback applicatif n'existe : le mécanisme est atomique, tout échec est un retour à
l'état d'avant la commande.

## Étape 8 — reprise et reconstruction progressive

1. Redémarrer l'API (`docker compose start api`) ; vérifier `/healthz`.
2. Données fictives de recette si souhaité : `docker compose exec api minefleet seed-fictif`
   (refusé en production et si un tenant client existe déjà).
3. Créer les tenants et comptes réels de recette par l'API (invitations + acceptation).
4. Reprendre les producteurs GPS, puis vérifier l'ingestion (dernier point par véhicule).
5. Archiver le journal JSONL de l'opération avec la sauvegarde (même convention de nommage).

## GO / NO-GO (rappel de l'issue)

GO **uniquement** après : preuve du test complet sur environnement isolé (les tests
d'intégration `test_staging_reset.py` tournent en CI sur une base PostgreSQL/PostGIS
réelle), sauvegarde à jour **restaurée en contrôle**, stratégie de récupération des accès
validée, conséquences sur les producteurs GPS évaluées, autorisation explicite de la
suppression. Toute exécution réelle sur staging reste un geste opérateur humain — ce
dépôt ne déclenche jamais l'effacement tout seul.
