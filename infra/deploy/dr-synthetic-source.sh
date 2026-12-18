#!/usr/bin/env bash
# Source SYNTHÉTIQUE pour exercer dr-rebuild-host.sh (CI, essai jetable) : jamais de données réelles.
# Monte un projet Compose neuf « mfdr-… » avec docker-compose.prod.yml (même amorçage, mêmes migrations
# que la recette), charge le jeu FICTIF (`minefleet seed-fictif`), prend la sauvegarde comme backup.sh
# (pg_dump -Fc par le conteneur db) et l'empreinte de contenu, puis supprime ce seul projet.
# Sorties dans --out-dir (mode 700) :
#   minefleet-AAAAMMJJTHHMMSSZ.dump (600), source.fingerprint, smoke-credentials.env (600 : compte
#   DISPATCHER fictif de « fictif-minier », format de business-smoke.py ; jamais affiché).
# Usage : dr-synthetic-source.sh --project mfdr-<nom> --api-image REF --out-dir /abs/dossier
set -euo pipefail
umask 077

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
unset COMPOSE_PROJECT_NAME COMPOSE_FILE COMPOSE_PROFILES COMPOSE_ENV_FILES
project="" api_image="" out_dir=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --project) project="${2:-}"; shift 2 ;;
    --api-image) api_image="${2:-}"; shift 2 ;;
    --out-dir) out_dir="${2:-}"; shift 2 ;;
    *) echo "FAIL: argument inconnu : $1" >&2; exit 2 ;;
  esac
done
[[ "$project" =~ ^mfdr-[a-z0-9][a-z0-9-]{0,39}$ ]] || { echo "FAIL: --project mfdr-<nom> attendu" >&2; exit 2; }
[[ "$api_image" =~ ^[A-Za-z0-9][A-Za-z0-9._/:@-]+$ ]] || { echo "FAIL: --api-image invalide" >&2; exit 2; }
[[ "$out_dir" == /* && -d "$out_dir" && ! -L "$out_dir" && "$(stat -c '%a' -- "$out_dir")" == "700" ]] \
  || { echo "FAIL: --out-dir : dossier absolu existant en mode 700" >&2; exit 2; }
if [[ -n "$(docker ps -aq --filter "label=com.docker.compose.project=$project")" ]] \
  || docker volume inspect "${project}_db-data" >/dev/null 2>&1; then
  echo "REFUS: le projet $project existe déjà" >&2
  exit 3
fi

work="$(mktemp -d --tmpdir="$out_dir" source.XXXXXX)"
env_file="$work/compose.env"
created=0
compose() {
  docker compose -p "$project" -f "$script_dir/docker-compose.prod.yml" -f "$script_dir/docker-compose.dr.yml" \
    --env-file "$env_file" "$@"
}
cleanup() {
  local code=$?
  set +e
  if [[ "$created" == "1" ]]; then
    [[ "$code" != "0" ]] && compose logs --no-color --tail 60 >&2 2>/dev/null
    compose down -v --remove-orphans --timeout 10 >/dev/null 2>&1 || true
  fi
  rm -rf -- "$work"
  exit "$code"
}
trap cleanup EXIT

mkdir -m 755 "$work/basemap"
{
  printf 'MF_DR_PROJECT=%s\nMF_DR_API_PORT=1\nMF_DR_WEB_PORT=2\n' "$project"
  printf 'MF_DB_VOLUME=%s_db-data\nMF_BASEMAP_DIR=%s\n' "$project" "$work/basemap"
  printf 'MF_API_IMAGE=%s\nMF_ENV=staging\nMF_PUBLIC_WEB_URL=https://source.example.invalid\n' "$api_image"
  # Proxy autonome (profil standalone-proxy) jamais démarré : valeurs neutres exigées par l'interpolation.
  printf 'MF_DOMAIN=source.example.invalid\nMF_ACME_EMAIL=exploitation@example.invalid\n'
  printf 'POSTGRES_PASSWORD=%s\nMF_OWNER_PASSWORD=%s\nMF_APP_PASSWORD=%s\n' \
    "$(openssl rand -hex 24)" "$(openssl rand -hex 24)" "$(openssl rand -hex 24)"
  printf 'MF_JWT_SECRET=%s\nMF_RATE_LIMIT_KEY=%s\n' "$(openssl rand -hex 48)" "$(openssl rand -hex 48)"
  printf 'MF_MFA_ENCRYPTION_KEY=%s\n' "$(openssl rand -base64 32 | tr '+/' '-_' | tr -d '=\n')"
} > "$env_file"

created=1
compose up -d --no-build db >/dev/null 2>&1
for _ in $(seq 1 120); do
  if compose logs --no-color db 2>/dev/null | grep -Fq "PostgreSQL init process complete; ready for start up." \
    && compose exec -T db pg_isready -U postgres -d minefleet >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
compose exec -T db pg_isready -U postgres -d minefleet >/dev/null
compose --profile ops run --rm --no-deps migrate >/dev/null 2>&1
MF_BOOTSTRAP_PASSWORD="Fictif-$(openssl rand -hex 24)Aa1!" \
  compose run --rm --no-deps -e MF_BOOTSTRAP_PASSWORD api \
  minefleet create-platform-admin --email platform-admin@example.com --name "Administrateur fictif" >/dev/null 2>&1
# La sortie du seed contient les mots de passe fictifs : fichier privé, lu puis supprimé, jamais affiché.
compose run --rm --no-deps api minefleet seed-fictif > "$work/seed.out" 2>/dev/null
read -r smoke_email smoke_password < <(awk '$1 == "fictif-minier" && $2 == "DISPATCHER" { print $3, $4; exit }' "$work/seed.out")
rm -f -- "$work/seed.out"
[[ -n "${smoke_email:-}" && -n "${smoke_password:-}" ]] || { echo "FAIL: compte fictif DISPATCHER introuvable" >&2; exit 1; }
printf 'MF_SMOKE_WORKSPACE=fictif-minier\nMF_SMOKE_EMAIL=%s\nMF_SMOKE_PASSWORD=%s\n' \
  "$smoke_email" "$smoke_password" > "$out_dir/smoke-credentials.env"
chmod 600 "$out_dir/smoke-credentials.env"

dump="$out_dir/minefleet-$(date -u +%Y%m%dT%H%M%SZ).dump"
compose exec -T db pg_dump -U postgres -Fc minefleet > "$dump" </dev/null
[[ -s "$dump" ]] || { echo "FAIL: sauvegarde synthétique vide" >&2; exit 1; }
compose exec -T db psql -XqAt -v ON_ERROR_STOP=1 -U postgres minefleet \
  < "$script_dir/database-fingerprint.sql" > "$out_dir/source.fingerprint"
echo "OK: source synthétique $(basename -- "$dump") ($(stat -c '%s' -- "$dump") octets, $(wc -l < "$out_dir/source.fingerprint") tables à l'empreinte) ; le projet $project est supprimé à la sortie"
