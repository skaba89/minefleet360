#!/usr/bin/env bash
# Remise en service de MineFleet sur un HÔTE NEUF à partir d'un objet du coffre (P9-27,
# docs/ops/DR_NOUVEL_HOTE.md). Entrées, et rien d'autre :
#   - ce dépôt, extrait au SHA de la version à remettre en service ;
#   - un objet du coffre minefleet-AAAAMMJJTHHMMSSZ.dump.gpg et son empreinte .sha256 (même dossier) ;
#   - le fichier de la phrase de déchiffrement (mode 600 ou 400) ;
#   - les images API et web (références par digest, tirées si absentes, ou images locales) ;
#   - un fichier de compte FICTIF de contrôle (format de business-smoke.py, mode 600 ou 400).
# Il monte une instance complète (PostGIS neuf, restauration, contrôles RLS et schéma, API, web) sous un
# projet Compose NEUF « mfdr-… », publiée sur 127.0.0.1 seulement, puis la contrôle et écrit un rapport
# chronométré sans secret.
#
# Refus (code 3), avant toute action sur Docker : projet, réseau, conteneur ou volume du projet déjà
# présents ; port local déjà pris ; dossier de travail existant ; empreinte refusée ; révision d'image
# inattendue. Après restauration : tête Alembic différente de celle de l'image API (code 3).
# Le script ne touche JAMAIS un autre projet (minefleet, démo, autres SaaS) : toutes ses commandes
# Compose portent « -p <projet mfdr-…> ». La suppression (down -v) ne vise que son propre projet, et
# seulement avec --teardown (projet créé par cette exécution) ou --destroy (projet étiqueté par lui).
#
# Usage :
#   dr-rebuild-host.sh --project mfdr-<nom> --object /abs/minefleet-….dump.gpg --passphrase-file /abs/f \
#     --api-image REF --web-image REF --smoke-credentials /abs/f \
#     [--api-port 18300] [--web-port 18380] [--workdir /abs/dossier-neuf] [--env staging|production] \
#     [--expected-head 0113] [--expected-revision <sha>] [--expected-fingerprint /abs/f] \
#     [--operator-env /abs/f] [--teardown]
#   dr-rebuild-host.sh --destroy --project mfdr-<nom> --workdir /abs/dossier
# Codes : 0 remise en service contrôlée ; 1 échec ; 2 usage ; 3 refus.
set -euo pipefail
umask 077

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_dir="$(cd -- "$script_dir/../.." && pwd)"
prod_compose="$script_dir/docker-compose.prod.yml"
dr_compose="$script_dir/docker-compose.dr.yml"
postgis_image="postgis/postgis:16-3.4"
# Une variable d'environnement Compose héritée ne doit jamais rediriger les commandes vers un autre projet.
unset COMPOSE_PROJECT_NAME COMPOSE_FILE COMPOSE_PROFILES COMPOSE_ENV_FILES

usage() {
  sed -n '/^# Usage :/,/^# Codes :/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
  exit 2
}
fail_usage() { echo "FAIL: $*" >&2; exit 2; }

project="" object="" passphrase_file="" api_image="" web_image="" smoke_credentials=""
api_port="18300" web_port="18380" workdir="" target_env="staging" expected_head=""
expected_revision="" expected_fingerprint="" operator_env="" teardown=0 destroy=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --project) project="${2:-}"; shift 2 ;;
    --object) object="${2:-}"; shift 2 ;;
    --passphrase-file) passphrase_file="${2:-}"; shift 2 ;;
    --api-image) api_image="${2:-}"; shift 2 ;;
    --web-image) web_image="${2:-}"; shift 2 ;;
    --smoke-credentials) smoke_credentials="${2:-}"; shift 2 ;;
    --api-port) api_port="${2:-}"; shift 2 ;;
    --web-port) web_port="${2:-}"; shift 2 ;;
    --workdir) workdir="${2:-}"; shift 2 ;;
    --env) target_env="${2:-}"; shift 2 ;;
    --expected-head) expected_head="${2:-}"; shift 2 ;;
    --expected-revision) expected_revision="${2:-}"; shift 2 ;;
    --expected-fingerprint) expected_fingerprint="${2:-}"; shift 2 ;;
    --operator-env) operator_env="${2:-}"; shift 2 ;;
    --teardown) teardown=1; shift ;;
    --destroy) destroy=1; shift ;;
    -h|--help) usage ;;
    *) fail_usage "argument inconnu : $1" ;;
  esac
done

# Préfixe imposé : un nom « minefleet », « kora », « gsp-demo »… est impossible par construction.
[[ "$project" =~ ^mfdr-[a-z0-9][a-z0-9-]{0,39}$ ]] \
  || fail_usage "--project doit être un nom neuf « mfdr-<minuscules, chiffres, tirets> »"
[[ -z "$workdir" ]] && workdir="${MF_DR_WORKDIR_PARENT:-$HOME/minefleet-dr}/$project"
[[ "$workdir" == /* ]] || fail_usage "--workdir doit être absolu"
env_file="$workdir/compose.env"

compose() {
  docker compose -p "$project" -f "$prod_compose" -f "$dr_compose" --env-file "$env_file" "$@"
}

# Ne détruit que le projet nommé, s'il est un projet DR étiqueté par ce script et décrit par son dossier.
destroy_own_project() {
  local ids id label
  if [[ ! -f "$env_file" || -L "$env_file" ]] \
    || ! grep -qx "MF_DR_PROJECT=$project" "$env_file"; then
    echo "REFUS: $env_file absent ou d'un autre projet ; rien n'est supprimé" >&2
    return 3
  fi
  ids="$(docker ps -aq --filter "label=com.docker.compose.project=$project")"
  for id in $ids; do
    label="$(docker inspect --format '{{ index .Config.Labels "com.minefleet.dr-rebuild" }}' "$id")"
    if [[ "$label" != "$project" ]]; then
      echo "REFUS: un conteneur du projet $project n'est pas étiqueté par dr-rebuild-host.sh ; rien n'est supprimé" >&2
      return 3
    fi
  done
  compose down -v --remove-orphans --timeout 20 >/dev/null 2>&1
  rm -f -- "$env_file"
  echo "OK: projet $project supprimé (conteneurs, réseau et volumes de ce seul projet)"
}

if [[ "$destroy" == "1" ]]; then
  command -v docker >/dev/null || { echo "FAIL: docker requis" >&2; exit 1; }
  destroy_own_project
  exit $?
fi

for value in "$object" "$passphrase_file" "$api_image" "$web_image" "$smoke_credentials"; do
  [[ -n "$value" ]] || usage
done
[[ "$api_port" =~ ^[0-9]{4,5}$ && "$api_port" -ge 1024 && "$api_port" -le 65535 ]] || fail_usage "--api-port invalide"
[[ "$web_port" =~ ^[0-9]{4,5}$ && "$web_port" -ge 1024 && "$web_port" -le 65535 ]] || fail_usage "--web-port invalide"
[[ "$api_port" != "$web_port" ]] || fail_usage "--api-port et --web-port doivent différer"
[[ "$target_env" == "staging" || "$target_env" == "production" ]] || fail_usage "--env : staging ou production"
[[ -z "$expected_head" || "$expected_head" =~ ^[0-9A-Za-z_]+$ ]] || fail_usage "--expected-head invalide"
[[ -z "$expected_revision" || "$expected_revision" =~ ^[0-9a-f]{40}$ ]] || fail_usage "--expected-revision : SHA de 40 caractères"
image_pattern='^[A-Za-z0-9][A-Za-z0-9._/:@-]+$'
[[ "$api_image" =~ $image_pattern && "$web_image" =~ $image_pattern ]] || fail_usage "référence d'image invalide"
[[ "$object" == /* && "$(basename -- "$object")" =~ ^minefleet-[0-9]{8}T[0-9]{6}Z\.dump\.gpg$ ]] \
  || fail_usage "--object : chemin absolu d'un objet canonique minefleet-AAAAMMJJTHHMMSSZ.dump.gpg"

restricted_file() {
  local path="$1" label="$2" mode
  [[ "$path" == /* && -f "$path" && ! -L "$path" ]] || fail_usage "$label : fichier absolu régulier attendu"
  mode="$(stat -c '%a' -- "$path")"
  [[ "$mode" == "600" || "$mode" == "400" ]] || fail_usage "$label : mode 600 ou 400 exigé (observé $mode)"
}
restricted_file "$passphrase_file" "--passphrase-file"
restricted_file "$smoke_credentials" "--smoke-credentials"
[[ -z "$operator_env" ]] || restricted_file "$operator_env" "--operator-env"
if [[ -n "$expected_fingerprint" && ( "$expected_fingerprint" != /* || ! -s "$expected_fingerprint" ) ]]; then
  fail_usage "--expected-fingerprint : fichier absolu non vide attendu"
fi
for tool in docker gpg python3 sha256sum openssl; do
  command -v "$tool" >/dev/null || { echo "FAIL: $tool requis" >&2; exit 1; }
done
docker compose version >/dev/null 2>&1 || { echo "FAIL: docker compose (v2) requis" >&2; exit 1; }
MF_SMOKE_CREDENTIALS_FILE="$smoke_credentials" python3 "$script_dir/business-smoke.py" --check-credentials >/dev/null \
  || fail_usage "--smoke-credentials incomplet (MF_SMOKE_WORKSPACE, MF_SMOKE_EMAIL, MF_SMOKE_PASSWORD)"

# ---------------------------------------------------------------- rapport et chronométrage
report_dir="${MF_DR_REPORT_DIR:-}"
created_project=0
work_ready=0
result="ECHEC"
reason=""
steps_file="" facts_file="" report_file="" plaintext=""
step_name="" step_started=0

now_ms() { date -u +%s%3N; }
fact() { [[ -n "$facts_file" ]] && printf '%s\t%s\n' "$1" "$2" >> "$facts_file"; return 0; }
step() {
  step_name="$1"
  step_started="$(now_ms)"
  echo "== $(date -u +%H:%M:%S) $step_name"
}
step_done() {
  local status="${1:-OK}"
  [[ -n "$step_name" && -n "$steps_file" ]] \
    && printf '%s\t%s\t%s\n' "$step_name" "$status" "$(( $(now_ms) - step_started ))" >> "$steps_file"
  step_name=""
}
refuse() {
  reason="$*"
  result="REFUS"
  step_done "REFUS"
  echo "REFUS: $*" >&2
  exit 3
}
die() {
  reason="$*"
  step_done "ECHEC"
  echo "FAIL: $*" >&2
  exit 1
}

finish() {
  local code=$?
  set +e
  [[ -n "$step_name" ]] && step_done "ECHEC"
  [[ -n "$plaintext" ]] && rm -f -- "$plaintext"
  if [[ "$code" != "0" && "$created_project" == "1" ]]; then
    echo "Journal des services du projet $project (échec) :" >&2
    compose logs --no-color --tail 80 >&2 2>/dev/null
  fi
  if [[ "$created_project" == "1" && "$teardown" == "1" ]]; then
    local started; started="$(now_ms)"
    destroy_own_project >/dev/null
    printf '%s\t%s\t%s\n' "nettoyage du projet (--teardown)" "OK" "$(( $(now_ms) - started ))" >> "$steps_file"
    fact "nettoyage" "projet et volumes $project supprimés (--teardown)"
  elif [[ "$created_project" == "1" ]]; then
    fact "instance" "projet $project laissé en service ; suppression : $0 --destroy --project $project --workdir $workdir"
  fi
  if [[ "$work_ready" == "1" ]]; then
    [[ "$code" == "0" ]] && result="REMISE_EN_SERVICE_CONTROLEE"
    fact "resultat" "$result"
    fact "code_sortie" "$code"
    [[ -n "$reason" ]] && fact "motif" "$reason"
    fact "fin_utc" "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    python3 "$script_dir/dr_rebuild_checks.py" report --steps "$steps_file" --facts "$facts_file" --out "$report_file"
    [[ -n "$report_dir" ]] && cp -- "$report_file" "$report_dir/rapport-$project.json"
    echo "Rapport (sans secret) : $report_file"
  fi
  exit "$code"
}
trap finish EXIT

# ---------------------------------------------------------------- 1. préconditions (aucune action)
# Le dossier de travail est neuf : jamais de reprise silencieuse d'une exécution précédente.
if [[ -e "$workdir" || -L "$workdir" ]]; then
  echo "REFUS: le dossier de travail $workdir existe déjà" >&2
  exit 3
fi
mkdir -p -- "$(dirname -- "$workdir")"
mkdir -m 700 -- "$workdir"
steps_file="$workdir/etapes.tsv"
facts_file="$workdir/faits.tsv"
report_file="$workdir/rapport.json"
work_ready=1
fact "projet" "$project"
fact "debut_utc" "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
fact "hote" "$(hostname)"
fact "depot_sha" "$(git -C "$repo_dir" rev-parse HEAD 2>/dev/null || echo inconnu)"
fact "environnement_cible" "$target_env"
fact "objet" "$(basename -- "$object")"

step "préconditions : projet, volumes, ports, empreinte"
if docker compose ls -a --format json 2>/dev/null | python3 -c '
import json, sys
names = {entry.get("Name") for entry in json.load(sys.stdin) or []}
sys.exit(0 if sys.argv[1] in names else 1)' "$project"; then
  refuse "le projet Compose $project existe déjà ; aucun projet existant n'est modifié"
fi
[[ -z "$(docker ps -aq --filter "label=com.docker.compose.project=$project")" ]] \
  || refuse "des conteneurs du projet $project existent déjà"
[[ -z "$(docker network ls -q --filter "label=com.docker.compose.project=$project")" ]] \
  || refuse "un réseau du projet $project existe déjà"
if docker volume inspect "${project}_db-data" >/dev/null 2>&1 \
  || [[ -n "$(docker volume ls -q --filter "label=com.docker.compose.project=$project")" ]]; then
  refuse "un volume du projet $project existe déjà (${project}_db-data ou volume étiqueté)"
fi
for port in "$api_port" "$web_port"; do
  if ! python3 - "$port" <<'PY'
import socket, sys
with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
    try:
        s.bind(("127.0.0.1", int(sys.argv[1])))
    except OSError:
        sys.exit(1)
PY
  then
    refuse "le port local 127.0.0.1:$port est déjà pris"
  fi
done
checksum="$object.sha256"
[[ -f "$object" && -s "$object" && ! -L "$object" ]] || refuse "objet du coffre absent ou vide"
[[ -f "$checksum" && ! -L "$checksum" ]] || refuse "empreinte $(basename -- "$checksum") absente : objet non authentifiable"
expected_digest="" expected_name="" extra=""
read -r expected_digest expected_name extra < "$checksum" || true
if [[ "$(wc -c < "$checksum")" -gt 256 || "$(wc -l < "$checksum")" != "1" || -n "$extra" \
  || "$expected_name" != "$(basename -- "$object")" || ! "$expected_digest" =~ ^[0-9a-f]{64}$ ]]; then
  refuse "empreinte mal formée"
fi
observed_digest="$(sha256sum -- "$object" | cut -d' ' -f1)"
fact "sha256_objet_chiffre" "$observed_digest"
[[ "$observed_digest" == "$expected_digest" ]] || refuse "empreinte refusée : l'objet chiffré ne correspond pas à son .sha256"
step_done

# ---------------------------------------------------------------- 2. images
step "images : présence, révision, tête Alembic attendue"
for image in "$postgis_image" "$api_image" "$web_image"; do
  if ! docker image inspect "$image" >/dev/null 2>&1; then
    docker pull --quiet "$image" >/dev/null || die "image indisponible : $image"
  fi
done
image_label() { docker image inspect --format "{{ index .Config.Labels \"$2\" }}" "$1" 2>/dev/null || true; }
api_revision="$(image_label "$api_image" org.opencontainers.image.revision)"
web_revision="$(image_label "$web_image" org.opencontainers.image.revision)"
image_head="$(image_label "$api_image" com.minefleet.alembic-head)"
fact "image_api" "$api_image"
fact "image_api_id" "$(docker image inspect --format '{{.Id}}' "$api_image")"
fact "image_api_revision" "$api_revision"
fact "image_web" "$web_image"
fact "image_web_id" "$(docker image inspect --format '{{.Id}}' "$web_image")"
fact "image_web_revision" "$web_revision"
if [[ -n "$expected_revision" ]]; then
  [[ "$api_revision" == "$expected_revision" ]] || refuse "révision de l'image API ($api_revision) différente de $expected_revision"
  [[ "$web_revision" == "$expected_revision" ]] || refuse "révision de l'image web ($web_revision) différente de $expected_revision"
fi
head_source="--expected-head"
if [[ -z "$expected_head" ]]; then
  expected_head="$image_head"
  head_source="étiquette com.minefleet.alembic-head de l'image API"
fi
[[ "$expected_head" =~ ^[0-9A-Za-z_]+$ && "$expected_head" != "unknown" ]] \
  || refuse "tête Alembic attendue inconnue (image sans étiquette et --expected-head absent)"
fact "alembic_tete_attendue" "$expected_head"
fact "alembic_tete_source" "$head_source"
step_done

# ---------------------------------------------------------------- 3. déchiffrement
step "déchiffrement de l'objet"
plaintext="$workdir/$(basename -- "$object" .gpg)"
gpg --batch --yes --quiet --no-symkey-cache --pinentry-mode loopback \
  --passphrase-file "$passphrase_file" --output "$plaintext" --decrypt "$object" 2>/dev/null \
  || die "déchiffrement impossible (phrase erronée ou objet altéré)"
chmod 600 "$plaintext"
fact "sha256_dump" "$(sha256sum -- "$plaintext" | cut -d' ' -f1)"
fact "taille_dump_octets" "$(stat -c '%s' -- "$plaintext")"
step_done

# ---------------------------------------------------------------- 4. configuration de l'instance
step "configuration du projet (secrets neufs, jamais affichés)"
mkdir -m 755 -- "$workdir/basemap"
{
  printf 'MF_DR_PROJECT=%s\n' "$project"
  printf 'MF_DR_API_PORT=%s\nMF_DR_WEB_PORT=%s\n' "$api_port" "$web_port"
  printf 'MF_DB_VOLUME=%s_db-data\n' "$project"
  printf 'MF_BASEMAP_DIR=%s\n' "$workdir/basemap"
  printf 'MF_API_IMAGE=%s\nMF_WEB_IMAGE=%s\n' "$api_image" "$web_image"
  printf 'MF_ENV=%s\n' "$target_env"
  printf 'MF_PUBLIC_WEB_URL=https://dr.example.invalid\n'
  # Proxy autonome (profil standalone-proxy) jamais démarré ici : valeurs neutres exigées par l'interpolation.
  printf 'MF_DOMAIN=dr.example.invalid\nMF_ACME_EMAIL=exploitation@example.invalid\n'
  printf 'POSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 24)"
  printf 'MF_OWNER_PASSWORD=%s\n' "$(openssl rand -hex 24)"
  printf 'MF_APP_PASSWORD=%s\n' "$(openssl rand -hex 24)"
  printf 'MF_JWT_SECRET=%s\n' "$(openssl rand -hex 48)"
  printf 'MF_MFA_ENCRYPTION_KEY=%s\n' "$(openssl rand -base64 32 | tr '+/' '-_' | tr -d '=\n')"
  printf 'MF_RATE_LIMIT_KEY=%s\n' "$(openssl rand -hex 48)"
} > "$env_file"
operator_keys=""
if [[ -n "$operator_env" ]]; then
  # Valeurs de l'exploitant (clé MFA d'origine, SMTP, URL publique…) lues comme des DONNÉES : liste fermée
  # de clés, aucune interpolation possible, jamais affichées. Elles remplacent les valeurs neuves.
  allowed='^MF_(MFA_ENCRYPTION_KEY|MFA_ENCRYPTION_KEY_PREVIOUS|SMTP_[A-Z_]+|MAIL_[A-Z_]+|PUBLIC_WEB_URL|ALLOWED_ORIGINS|MFA_ENFORCEMENT|ASSIGNMENT_SAFETY_POLICY|FORWARDED_ALLOW_IPS|API_WORKERS)$'
  while IFS= read -r line || [[ -n "$line" ]]; do
    [[ -z "$line" || "$line" == \#* ]] && continue
    key="${line%%=*}"
    value="${line#*=}"
    [[ "$line" == *=* && "$key" =~ $allowed ]] || die "--operator-env : clé non autorisée ($key)"
    [[ "$value" != *'$'* && "$value" != *'"'* && "$value" != *"'"* && "$value" != *'\'* ]] \
      || die "--operator-env : valeur de $key avec caractère interdit (\$, guillemet, barre oblique inverse)"
    grep -v "^$key=" "$env_file" > "$env_file.tmp" || true
    printf '%s=%s\n' "$key" "$value" >> "$env_file.tmp"
    mv -- "$env_file.tmp" "$env_file"
    operator_keys="$operator_keys $key"
  done < "$operator_env"
fi
chmod 600 "$env_file"
fact "cles_exploitant" "${operator_keys# }"
compose config --quiet || die "configuration Compose invalide"
step_done

# ---------------------------------------------------------------- 5. base PostGIS neuve
step "base PostGIS neuve (amorçage des rôles du dépôt)"
created_project=1
compose up -d --no-build --pull never db >/dev/null 2>&1 || die "démarrage de la base impossible"
db_ready=0
for _ in $(seq 1 120); do
  if compose logs --no-color db 2>/dev/null | grep -Fq "PostgreSQL init process complete; ready for start up." \
    && compose exec -T db pg_isready -U postgres -d minefleet >/dev/null 2>&1; then
    db_ready=1
    break
  fi
  sleep 1
done
[[ "$db_ready" == "1" ]] || die "la base neuve n'a pas démarré"
db_container="$(compose ps -q db)"
psql_admin() { compose exec -T -u postgres db psql -XqAt -v ON_ERROR_STOP=1 -U postgres "$@"; }
# La base « minefleet » vient d'être créée vide par 00_bootstrap.sh (extensions, schéma app). Elle est
# recréée vide pour accueillir le dump tel quel ; refus si elle contient le moindre objet applicatif.
user_objects="$(psql_admin -d minefleet -c "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE n.nspname IN ('public', 'app') AND c.relkind IN ('r', 'p', 'v', 'm', 'S')
    AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid AND d.deptype = 'e')")"
[[ "$user_objects" == "0" ]] || die "la base neuve contient déjà $user_objects objets : arrêt"
psql_admin -d postgres -c "DROP DATABASE minefleet" -c "CREATE DATABASE minefleet OWNER mf_owner" >/dev/null
psql_admin -d minefleet -c "REVOKE ALL ON DATABASE minefleet FROM PUBLIC" \
  -c "GRANT CONNECT ON DATABASE minefleet TO mf_app, mf_monitor" >/dev/null
step_done

# ---------------------------------------------------------------- 6. restauration
step "restauration du dump (propriétaires et droits conservés)"
docker cp -- "$plaintext" "$db_container:/tmp/restore.dump" >/dev/null
rm -f -- "$plaintext"
plaintext=""
compose exec -T -u root db sh -c 'chown postgres:postgres /tmp/restore.dump && chmod 600 /tmp/restore.dump'
if ! compose exec -T -u postgres db pg_restore --exit-on-error -U postgres -d minefleet /tmp/restore.dump >/dev/null; then
  die "pg_restore a échoué"
fi
compose exec -T -u root db rm -f /tmp/restore.dump
step_done

# ---------------------------------------------------------------- 7. contrôles de la base
step "contrôles : tables, tête Alembic, propriétaires, RLS"
table_count="$(psql_admin -d minefleet -c "SELECT count(*) FROM pg_catalog.pg_tables WHERE schemaname = 'public'")"
fact "tables_restaurees" "$table_count"
[[ "$table_count" =~ ^[0-9]+$ && "$table_count" -ge 10 ]] || die "trop peu de tables restaurées ($table_count)"
restored_head="$(psql_admin -d minefleet -c "SELECT string_agg(version_num, ',' ORDER BY version_num) FROM public.alembic_version")"
fact "alembic_tete_restauree" "$restored_head"
[[ "$restored_head" =~ ^[0-9A-Za-z_]+$ ]] || die "la base restaurée doit porter exactement une tête Alembic"
[[ "$restored_head" == "$expected_head" ]] \
  || refuse "tête Alembic restaurée $restored_head différente de la tête attendue $expected_head ($head_source)"
psql_admin -d minefleet >/dev/null < "$script_dir/restore-gates.sql" \
  || die "contrôles propriétaires, droits, RLS ou décisions immuables en échec"
fact "controles_rls" "OK"
if [[ -n "$expected_fingerprint" ]]; then
  restored_fingerprint="$(psql_admin -d minefleet < "$script_dir/database-fingerprint.sql")" \
    || die "empreinte de contenu non calculable"
  diff --unified=0 -- "$expected_fingerprint" - <<<"$restored_fingerprint" >&2 \
    || die "contenu restauré différent de l'empreinte de la source"
  fact "empreinte_contenu" "identique à la source ($(wc -l < "$expected_fingerprint") tables)"
else
  fact "empreinte_contenu" "non fournie, non comparée"
fi
step_done

# ---------------------------------------------------------------- 8. API et interface
step "démarrage de l'API et de l'interface"
compose up -d --no-build --pull never api web >/dev/null 2>&1 || die "démarrage de l'API ou de l'interface impossible"
step_done

step "contrôle API : /health et /ready"
api_result="$(python3 "$script_dir/dr_rebuild_checks.py" probe-api "http://127.0.0.1:$api_port" --timeout 150)" \
  || die "API non prête"
fact "controle_api" "$api_result"
step_done

step "contrôle web : page et script versionné servis"
web_result="$(python3 "$script_dir/dr_rebuild_checks.py" probe-web "http://127.0.0.1:$web_port")" \
  || die "interface web non servie"
fact "controle_web" "$web_result"
step_done

step "lecture métier authentifiée (compte fictif, API sous mf_app)"
business_result="$(MF_SMOKE_CREDENTIALS_FILE="$smoke_credentials" python3 "$script_dir/dr_rebuild_checks.py" \
  business-read "http://127.0.0.1:$api_port" --credentials "$smoke_credentials")" \
  || die "lecture métier en échec"
fact "controle_metier" "$business_result"
step_done

echo "OK: remise en service contrôlée du projet $project (API 127.0.0.1:$api_port, web 127.0.0.1:$web_port)"
echo "NOTICE: ni DNS, ni TLS, ni proxy public : la bascule du trafic reste une étape manuelle (DR_NOUVEL_HOTE.md)."
