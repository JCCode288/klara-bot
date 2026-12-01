#!/usr/bin/env bash
# Run Klara straight on the host — no image build, fast restarts.
#
#   ./deploy/dev-local.sh                    venv + migrations + role "all"
#   ./deploy/dev-local.sh --role bot         just the bot (no web, no worker)
#   ./deploy/dev-local.sh --no-install       skip the pip step (nothing changed)
#   ./deploy/dev-local.sh --local-db         use the PostgreSQL installed on the host
#   ./deploy/dev-local.sh --migrate-only     apply migrations and exit
#   ./deploy/dev-local.sh --doctor           report what is missing, change nothing
#
# The database still comes from a container by default (postgres:18, pulled not built), because
# the event log needs PostgreSQL 18-era features and that is one `docker run`, not an image build.
# Use deploy/dev.sh when you want the production-shaped container run instead.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="$ROOT/deploy/compose.dev.yml"
VENV="$ROOT/.venv"
STAMP="$VENV/.requirements-stamp"

role=all
no_install=0
local_db=0
migrate_only=0
doctor=0

for arg in "$@"; do
  case "$arg" in
    --role=*)       role="${arg#*=}" ;;
    --role)         shift; role="${1:-all}" ;;
    bot|web|worker|all) role="$arg" ;;
    --no-install)   no_install=1 ;;
    --local-db)     local_db=1 ;;
    --migrate-only) migrate_only=1 ;;
    --doctor)       doctor=1 ;;
    -h|--help)      sed -n '2,15p' "${BASH_SOURCE[0]}" | cut -c3-; exit 0 ;;
    *) printf 'unknown option: %s (try --help)\n' "$arg" >&2; exit 2 ;;
  esac
done

step() { printf '\033[36m==> %s\033[0m\n' "$1"; }
warn() { printf '\033[33m%s\033[0m\n' "$1"; }
ok()   { printf '\033[32m%s\033[0m\n' "$1"; }
fail() { printf '\033[31merror: %s\033[0m\n' "$1" >&2; exit 1; }

cd "$ROOT"

# ---------------------------------------------------------------- interpreter
host_python="$(command -v python || command -v python3 || command -v py || true)"
[ -n "$host_python" ] || fail 'python is not on PATH'
host_version="$("$host_python" -c 'import sys;print("%d.%d"%sys.version_info[:2])')"
case "$host_version" in
  3.13) ;;
  3.14) warn "note: the host runs Python $host_version; the image and CI use 3.13, so trust the" \
        && warn '      container run (./deploy/dev.sh) before deploying' ;;
  *) fail "Python 3.13 or newer is required, found $host_version" ;;
esac

if [ "$no_install" -eq 0 ] && [ "$doctor" -eq 0 ]; then
  if [ ! -x "$VENV/Scripts/python.exe" ] && [ ! -x "$VENV/bin/python" ]; then
    step 'creating .venv'
    "$host_python" -m venv "$VENV"
  fi
fi
if [ -x "$VENV/Scripts/python.exe" ]; then
  python="$VENV/Scripts/python.exe"      # Git Bash on Windows
elif [ -x "$VENV/bin/python" ]; then
  python="$VENV/bin/python"
else
  python="$host_python"
fi

if [ "$no_install" -eq 0 ] && [ "$doctor" -eq 0 ]; then
  current="$(cat requirements/base.txt requirements/dev.txt | "$python" -c 'import hashlib,sys;print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())')"
  if [ ! -f "$STAMP" ] || [ "$(cat "$STAMP")" != "$current" ]; then
    step 'installing dependencies into .venv'
    "$python" -m pip install --quiet --upgrade pip
    "$python" -m pip install --quiet -r requirements/dev.txt
    printf '%s' "$current" > "$STAMP"
  fi
fi

# ---------------------------------------------------------------- host tooling
# A freshly installed tool is not on PATH until the shell is reopened, so look in the
# usual install locations and put that directory on PATH for this run.
adopt_from_disk() {
  local tool="$1" dir found
  command -v "$tool" >/dev/null 2>&1 && return 0
  local roots=()
  if [ -n "${LOCALAPPDATA:-}" ]; then
    if command -v cygpath >/dev/null 2>&1; then
      roots+=("$(cygpath -u "$LOCALAPPDATA")/Microsoft/WinGet/Packages")
      roots+=("$(cygpath -u "$LOCALAPPDATA")/Programs")
    fi
  fi
  roots+=(/c/ProgramData/chocolatey/bin /c/ProgramData/scoop/shims "/c/Program Files" /c/"$tool")
  for dir in "${roots[@]}"; do
    [ -d "$dir" ] || continue
    found="$(find "$dir" -maxdepth 4 -name "$tool.exe" -type f 2>/dev/null | head -n 1)"
    if [ -n "$found" ]; then
      PATH="$(dirname "$found"):$PATH"
      export PATH
      return 0
    fi
  done
  return 1
}

adopt_from_disk ffmpeg || true
adopt_from_disk deno || true

missing=0
check_tool() {
  local tool="$1" why="$2" hint="$3"
  if command -v "$tool" >/dev/null 2>&1; then
    ok "$tool: $(command -v "$tool")"
  elif [ "$tool" = "ffmpeg" ] && [ -n "${FFMPEG_PATH:-}" ] && [ -x "${FFMPEG_PATH}" ]; then
    ok "ffmpeg: $FFMPEG_PATH (from FFMPEG_PATH)"
  else
    warn "$tool is missing — $why"
    warn "    $hint"
    missing=1
  fi
}

step 'checking host tooling'
check_tool ffmpeg 'audio cannot be opened without it' \
  'winget install Gyan.FFmpeg, then reopen this shell (or export FFMPEG_PATH=/c/path/to/ffmpeg.exe)'
check_tool ffprobe 'needed by the native probe; FFMPEG_PROBE_METHOD=fallback avoids it' \
  'it ships with the same ffmpeg build'
check_tool deno 'yt-dlp needs a JavaScript runtime for YouTube' \
  'winget install DenoLand.Deno, then reopen this shell'
if [ "$missing" -eq 1 ] && [ "$role" != "web" ] && [ "$role" != "worker" ]; then
  warn 'the bot will start, but playback will fail until the tools above are available'
fi

# ---------------------------------------------------------------- database
if [ "$local_db" -eq 1 ]; then
  export PGHOST="${PGHOST:-127.0.0.1}" PGPORT="${PGPORT:-5432}"
  step "using the host PostgreSQL at $PGHOST:$PGPORT"
  : "${PGPASSWORD:?set PGPASSWORD (and create the klara role and database) to use --local-db}"
else
  command -v docker >/dev/null 2>&1 || fail 'docker is needed for the dev database (or pass --local-db)'
  if [ "$doctor" -eq 0 ]; then
    step 'starting postgres:18 (pull only, no image build)'
    docker compose -f "$COMPOSE_FILE" up -d postgres
    printf 'waiting for postgres '
    for _ in $(seq 1 30); do
      if [ "$(docker inspect -f '{{.State.Health.Status}}' klara-dev-postgres-1 2>/dev/null)" = healthy ]; then
        printf 'ok\n'; break
      fi
      printf '.'; sleep 1
    done
  fi
  export PGHOST=127.0.0.1 PGPORT="${PGPORT_HOST:-15432}"
fi

"$python" deploy/dev_secrets.py >/dev/null || fail 'could not write secrets/ — set DISCORD_TOKEN in .env'
export PGUSER="${PGUSER:-klara}" PGDATABASE="${PGDATABASE:-klara}"
if [ "$local_db" -eq 0 ]; then
  PGPASSWORD="$(cat "$ROOT/secrets/pg_password.txt")"
  export PGPASSWORD
fi

# Secrets still come from files, exactly as in production (09_security_ops §13).
export DISCORD_TOKEN_FILE="$ROOT/secrets/discord_token.txt"
export PY_ENV=development LOG_FORMAT="${LOG_FORMAT:-console}"
export OUTBOX_DIR="${OUTBOX_DIR:-$ROOT/.dev-outbox}"
# 8080 is often taken on Windows, so the native run uses its own ports.
export HTTP_ADDR="${HTTP_ADDR:-127.0.0.1:8090}" HEALTH_ADDR="${HEALTH_ADDR:-127.0.0.1:8091}"
mkdir -p "$OUTBOX_DIR"
# Read .env for the rest (KLARA_DEV_GUILD_ID and anything you add), without clobbering the above.
if [ -f "$ROOT/.env" ]; then
  while IFS='=' read -r key value; do
    case "$key" in ''|\#*) continue ;; esac
    key="${key// /}"
    [ -n "${!key:-}" ] && continue
    value="${value%\"}"; value="${value#\"}"
    export "$key=$value"
  done < "$ROOT/.env"
fi

if [ "$doctor" -eq 1 ]; then
  step 'configuration'
  printf '  role           %s\n' "$role"
  printf '  interpreter    %s (%s)\n' "$python" "$host_version"
  printf '  database       %s:%s/%s\n' "$PGHOST" "$PGPORT" "$PGDATABASE"
  printf '  health         http://%s/health\n' "$HEALTH_ADDR"
  printf '  dev guild      %s\n' "${KLARA_DEV_GUILD_ID:-<unset: commands sync globally>}"
  exit $missing
fi

step 'applying migrations'
"$python" -m alembic upgrade heads

if [ "$migrate_only" -eq 1 ]; then
  ok 'migrations are up to date'
  exit 0
fi

step "starting role $role (Ctrl+C stops it)"
printf 'health: http://%s/health   metrics: http://%s/metrics\n\n' "$HEALTH_ADDR" "$HEALTH_ADDR"
exec "$python" -m klara --role "$role"
