#!/usr/bin/env bash
# Start Klara's development stack.
#
#   ./deploy/dev.sh                 build and run in the foreground (Ctrl+C stops it)
#   ./deploy/dev.sh --detach        start in the background and wait for /health
#   ./deploy/dev.sh --db-only       only Postgres + migrations (what integration tests need)
#   ./deploy/dev.sh --no-build      skip the image build
#   ./deploy/dev.sh --logs          follow the app logs
#   ./deploy/dev.sh --down [--purge]  stop (with --purge, also drop the database volume)
#
# Everything runs inside the image: the host needs neither Python 3.13 nor ffmpeg nor Deno.
# Works in Git Bash on Windows and in a POSIX shell on the server.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="$ROOT/deploy/compose.dev.yml"
HEALTH_URL="http://127.0.0.1:8081/health"
HEALTH_TIMEOUT_S=90

detach=0
db_only=0
no_build=0
logs=0
down=0
purge=0

for arg in "$@"; do
  case "$arg" in
    --detach|-d) detach=1 ;;
    --db-only)   db_only=1 ;;
    --no-build)  no_build=1 ;;
    --logs)      logs=1 ;;
    --down)      down=1 ;;
    --purge)     purge=1 ;;
    -h|--help)   sed -n '2,12p' "${BASH_SOURCE[0]}" | cut -c3-; exit 0 ;;
    *) printf 'unknown option: %s (try --help)\n' "$arg" >&2; exit 2 ;;
  esac
done

step()  { printf '\033[36m==> %s\033[0m\n' "$1"; }
warn()  { printf '\033[33m%s\033[0m\n' "$1"; }
fail()  { printf '\033[31merror: %s\033[0m\n' "$1" >&2; exit 1; }
compose() { docker compose -f "$COMPOSE_FILE" "$@"; }

command -v docker >/dev/null 2>&1 || fail 'docker is not on PATH — start Docker Desktop first'
docker info --format '{{.ServerVersion}}' >/dev/null 2>&1 \
  || fail 'the Docker daemon is not responding — start Docker Desktop'

cd "$ROOT"

if [ "$down" -eq 1 ]; then
  step 'stopping the dev stack'
  if [ "$purge" -eq 1 ]; then
    compose down --volumes
    warn 'database volume removed'
  else
    compose down
  fi
  exit 0
fi

if [ "$logs" -eq 1 ]; then
  compose logs -f klara
  exit 0
fi

# Secrets come from files in development too (09_security_ops §13).
step 'writing secrets from .env'
python="$(command -v python || command -v python3 || command -v py || true)"
[ -n "$python" ] || fail 'python is not on PATH (needed only to read .env)'
"$python" deploy/dev_secrets.py || fail 'could not write secrets/ — set DISCORD_TOKEN in .env'

if ! grep -Eq '^[[:space:]]*KLARA_DEV_GUILD_ID[[:space:]]*=[[:space:]]*[^[:space:]]' .env; then
  warn 'note: KLARA_DEV_GUILD_ID is not set in .env — slash commands sync globally, which can'
  warn '      take up to an hour. Set it to your test guild id for an instant sync.'
fi

up=(up)
[ "$no_build" -eq 1 ] || up+=(--build)
if [ "$detach" -eq 1 ] || [ "$db_only" -eq 1 ]; then up+=(--detach); fi
[ "$db_only" -eq 0 ] || up+=(postgres migrate)

if [ "$db_only" -eq 1 ]; then
  step 'starting postgres + migrations'
else
  step 'starting the dev stack'
fi
compose "${up[@]}"

# A foreground run has already finished by the time compose returns.
if [ "$detach" -eq 0 ] && [ "$db_only" -eq 0 ]; then
  exit 0
fi

if [ "$db_only" -eq 1 ]; then
  compose ps --format 'table {{.Service}}\t{{.Status}}'
  printf '\n\033[32mintegration tests:\033[0m\n'
  printf '  docker build --target test -t klara-test .\n'
  printf '  docker run --rm --network klara-dev_default \\\n'
  printf '    -e "KLARA_TEST_DSN=host=postgres user=klara dbname=klara password=$(cat secrets/pg_password.txt)" \\\n'
  printf '    klara-test pytest -m integration\n'
  exit 0
fi

step 'waiting for /health'
read_health() {
  if command -v curl >/dev/null 2>&1; then
    curl -fsS --max-time 3 "$HEALTH_URL"
  else
    "$python" -c "import sys,urllib.request;sys.stdout.write(urllib.request.urlopen('$HEALTH_URL',timeout=3).read().decode())"
  fi
}

deadline=$(( $(date +%s) + HEALTH_TIMEOUT_S ))
while [ "$(date +%s)" -lt "$deadline" ]; do
  if report="$(read_health 2>/dev/null)"; then
    printf '\033[32mhealth:\033[0m %s\n\n' "$report"
    printf 'logs:    ./deploy/dev.sh --logs\n'
    printf 'stop:    ./deploy/dev.sh --down\n'
    printf 'metrics: http://127.0.0.1:8081/metrics\n'
    exit 0
  fi
  sleep 2
done

warn "health did not answer within ${HEALTH_TIMEOUT_S}s; recent logs:"
compose logs --tail 40 klara
exit 1
