# Klara

Discord music bot with a public landing site and a dashboard. It plays music in voice channels,
keeps personal playlists, records every listening event, derives what people like (per song and
per genre), and turns that into stats and recommendations.

**Status: phases P0 and P1 are implemented.** Foundations (platform, the `activity` event log,
migrations, fitness functions, deploy) and the listening MVP (`catalog` with the yt-dlp provider,
the `playback` actor with `LocalFfmpegEngine`, a `guilds` subset, slash commands, queue
persistence, degraded mode) live under [`klara/`](klara/). The legacy tree (`bot/`,
`log_service/` — prefix commands, Redis queue, Neo4j logging) was deleted in the same change that
replaced it; phases P2–P7 are still ahead.

The living specification is [`docs/architecture/`](docs/architecture/) with its decision records
in [`docs/architecture/adr/`](docs/architecture/adr/); [`plan/`](plan/) keeps the original input
and is never edited by implementation work. Engineering rules are in
[`CLAUDE.md`](CLAUDE.md) and apply to every change.

## Architecture in one page

A **modular monolith**: one codebase and one container image, run as three deployable roles —
`bot`, `web`, `worker` — with an **event log inside PostgreSQL** as the backbone between modules.
Every module owns its own database schema, exposes a synchronous facade (`api.py`) and
asynchronous integration events (`events.py`), and never touches another module's tables. Each
module is therefore extractable into its own service later by replacing an in-process call with a
network call.

| Domain | Modules | Role |
|---|---|---|
| Listening | `playback`, `catalog`, `library` | the real-time path: what plays, from where, from which playlist |
| Insight | `history`, `insights`, `recommendations`, `enrichment` | derived from events; delay-tolerant, CPU/IO heavy |
| Community & trust | `guilds`, `identity`, `privacy` | settings, people, permissions, compliance |
| Platform | `activity` (event log), shared kernel | infrastructure every module relies on |

Design decisions worth knowing before reading code:

- **One actor per guild.** `GuildPlayer` processes `PlayerCommand`s one at a time through an
  explicit state machine — no locks, no races.
- **Media sources behind a strategy.** yt-dlp is wrapped as one interchangeable provider
  (YouTube, SoundCloud, Bandcamp, …); Spotify is metadata-only and matched to a playable source;
  direct URLs are probed by FFmpeg. Caching, rate limiting, circuit breaking and metrics are
  decorators around providers.
- **Audio behind a strategy too.** `LocalFfmpegEngine` with Opus pass-through now, an external
  audio node later, without touching player logic.
- **Canonical recordings.** The same song counts once whether it was played from a Spotify link
  or a YouTube search.
- **Transactional outbox.** State and events commit in the same transaction; consumers are
  idempotent, so at-least-once delivery has exactly-once effect.
- **Degraded mode.** If PostgreSQL is unreachable, music keeps playing from memory and events go
  to a local file outbox that replays in order on recovery.
- **Slash commands only**, intents `guilds` + `voice_states`, no privileged intents, no stored
  Discord tokens.

Full detail: [modules and contracts](docs/architecture/03_modules.md) ·
[player and providers](docs/architecture/04_player.md) ·
[data and event log](docs/architecture/05_data.md) ·
[state machines](docs/architecture/06_states.md) ·
[runtime scenarios and patterns](docs/architecture/07_runtime_patterns.md) ·
[security and ops](docs/architecture/09_security_ops.md) ·
[decision records](docs/architecture/adr/) ·
[`Klara-Software-Architecture-v1.0.pdf`](plan/Klara-Software-Architecture-v1.0.pdf)

## Tech stack (target)

Python 3.13 · discord.py 2.7 (voice) · yt-dlp + Deno (`yt-dlp-ejs`) · PostgreSQL 18 ·
psycopg 3 + Alembic · aiohttp/FastAPI + Jinja2 · structlog · Docker Swarm ·
Cloudflare Tunnel · GitHub Actions with a self-hosted runner.

Everything lives in PostgreSQL: event log, queues, playlists, analytics. No broker, no second
database, no extra service until a scaling trigger in
[chapter 12.7](docs/architecture/08_performance.md) actually fires.

## Repository layout

```
klara/
  main.py                  # composition root: --role bot|web|worker|all
  platform/                # config, ids, clock, errors, event envelope, db, observability, outbox
  modules/<name>/          # api.py, events.py, domain/, application/, infrastructure/
  adapters/{discord,web,worker}/
  providers/               # SourceProvider implementations
docs/architecture/         # the document, ADRs, diagrams/gen.py
deploy/                    # stack, dev compose, backup, dev secrets
tests/{unit,regression,architecture,integration}/
```

Modules built so far: `activity`, `catalog`, `guilds`, `playback`. The remaining seven arrive in
their phases; `tests/architecture/test_layout.py` fails the build if one appears early.

## Running it

### Development

Secrets always come from files (`*_FILE`, Docker/Swarm secrets). `deploy/dev_secrets.py`
materialises them from `.env`, so development uses the same contract as production.

```bash
./deploy/dev.sh                # secrets from .env, then postgres:18 + migrations + role "all"
./deploy/dev.sh --detach       # same, in the background, waits for /health
./deploy/dev.sh --db-only      # only postgres + migrations (what integration tests need)
./deploy/dev.sh --logs         # follow the app logs
./deploy/dev.sh --down         # stop (add --purge to drop the database volume)
```

On Windows run it from Git Bash; `make dev`, `make dev-db`, `make down` and `make logs-dev` call
the same script. Nothing needs to be installed on the host: ffmpeg, libopus, Deno and Python 3.13
all live in the image.

For a fast edit–restart loop there is a second script that runs Klara **on the host**, with no
image build:

```bash
./deploy/dev-local.sh --doctor       # what the host is still missing, changes nothing
./deploy/dev-local.sh                # venv + migrations + role "all"
./deploy/dev-local.sh --role bot     # just the bot
./deploy/dev-local.sh --local-db     # use the PostgreSQL installed on the host instead
```

It creates `.venv`, installs `requirements/dev.txt` when those files change, exports the same
`*_FILE` secrets, applies the migrations and starts the role. The database still comes from the
`postgres:18` container (pulled, not built) unless `--local-db` is given. Host tools it needs:

| Tool | Why | Install |
|---|---|---|
| ffmpeg + ffprobe | opening audio; `FFMPEG_PROBE_METHOD=fallback` avoids ffprobe | `winget install Gyan.FFmpeg` |
| Deno | yt-dlp's JavaScript runtime for YouTube | `winget install DenoLand.Deno` |

Freshly installed tools are not on PATH until the shell is reopened, so the script also looks in
the usual install directories (`FFMPEG_PATH` overrides). libopus needs nothing: discord.py ships
it on Windows. The native run binds `127.0.0.1:8090` (web) and `:8091` (health), because 8080 is
usually taken on Windows.

`KLARA_DEV_GUILD_ID` in `.env` is optional but worth setting: a *guild* is what Discord's API
calls a server, and its ID is the server's snowflake (an 18–19 digit number). Enable Developer
Mode in Discord (User Settings → Advanced), right-click your test server and choose "Copy Server
ID". With it set, `setup_hook` registers the slash commands on that one guild, which Discord
applies immediately; without it they are registered globally and can take up to an hour to appear.

The dev database listens on `127.0.0.1:15432` so it does not collide with a PostgreSQL already
installed on the host (`PGPORT_HOST` overrides it).

```bash
make test              # pytest inside the image (Python 3.13)
make test-integration  # the tests that need PostgreSQL (dev stack must be up)
make lint              # ruff + mypy --strict + import-linter contracts
make migrate           # apply every schema branch
```

Without `make` (Windows hosts), `./deploy/dev.sh` covers running it; the checks are:

```bash
docker build --target test -t klara-test .
docker run --rm klara-test pytest -m "not integration"
docker run --rm klara-test sh -c "ruff check klara tests && mypy klara && lint-imports"
docker run --rm --network klara-dev_default \
  -e "KLARA_TEST_DSN=host=postgres user=klara dbname=klara password=$(cat secrets/pg_password.txt)" \
  klara-test pytest -m integration
```

`./deploy/dev.sh --db-only` prints that last command with the password filled in.

### Production, on the swarm manager

```bash
make swarm-init                      # one-time: single-node swarm
make label                           # one-time: mark this node as the database node
make secrets                         # one-time: prompts for each secret, input hidden
IMAGE_TAG=$(git rev-parse --short HEAD) make deploy
make ps                              # where every task runs
make logs S=bot                      # follow one service
make backup-now                      # immediate pg_dump
make rollback                        # previous image for bot/web/worker
```

Push to `master` → GitHub builds both image targets (`app`, `worker`) → the self-hosted runner
deploys. A new version that fails its health check is rolled back automatically. Bot updates are
stop-first (one owner per shard), which causes a brief voice gap.

PostgreSQL publishes no host port: `web` and `worker` reach it over the internal overlay network,
and the host-networked `bot` (needed for voice UDP) reaches it through a shared unix socket
volume — so **bot and PostgreSQL must run on the same node**. Details and verification results:
[`deploy/README.md`](deploy/README.md).

### Commands

`/play` · `/skip` · `/pause` · `/resume` · `/stop` · `/queue` · `/nowplaying` · `/remove` ·
`/repeat` · `/join` · `/leave`, plus a ⏭ button on the now-playing message. ❤️ 👎 ➕ arrive with
`history` and `library` in phases 2 and 3.

## Contributing

Read [`CLAUDE.md`](CLAUDE.md) first — it is binding, not advisory. The short version:

- The specification in `docs/architecture/` is the contract (`plan/` is its immutable input).
  Read the chapter that owns an area before writing code in it; deviating needs an ADR under
  `docs/architecture/adr/`.
- A module may import another module's `api` and `events` — nothing else. No cross-schema foreign
  keys, joins, or views. One writer per table.
- Business rules live in `domain`, orchestration in `application` (one use case per file), SQL in
  `infrastructure`, nothing but translation in adapters.
- Type hints everywhere (`mypy --strict` on `domain` and `application`), `ruff` clean, frozen
  dataclasses for DTOs and events, no ORM in the domain.
- Tests ship with the change: every state transition and every illegal transition, use cases
  against fakes, contract tests per port, integration against real PostgreSQL. `domain` +
  `application` coverage ≥ 85%.
- CI enforces the architecture itself (import-linter contracts, schema isolation, event-schema
  compatibility, diagram drift). `# noqa: architecture` requires an ADR.
- Don't build a module before its phase, and don't add abstraction no current phase uses.

Build order: ~~P0 foundations~~ → ~~P1 listening MVP~~ → **P2 library & guilds** → P3 history &
insights → P4 web → P5 enrichment & recommendations → P6 more providers → P7 hardening
([chapter 16.2](docs/architecture/10_impl_maint.md)).
