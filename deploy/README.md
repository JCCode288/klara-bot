# Klara — deployment

One image (three build targets), PostgreSQL, Cloudflare Tunnel, on Docker Swarm.
Runs on a single on-prem Ubuntu machine today; the layout is ready for more nodes.

```
                       Cloudflare (dashboard hostname)
                                   │ outbound tunnel, no open ports
   ┌──────────────── Ubuntu host (swarm node, label klara.db=true) ─────────────────┐
   │                                                                                │
   │  cloudflared ──edge──► web :8080 ──db──┐                                       │
   │                        worker ─────db──┼──► postgres  (overlay "db", internal, │
   │                                        │              no port on the host)     │
   │  bot (HOST network: Discord voice) ────┘ via unix socket volume "pgsocket"     │
   │  backup ── pgsocket ──► pg_dump nightly → volume "backups"                     │
   └────────────────────────────────────────────────────────────────────────────────┘
```

## Files

| File | Purpose |
|---|---|
| `../Dockerfile` | Targets `app` (bot/web/all), `worker` (Essentia, phase 5), `test` (lint + pytest) |
| `docker-stack.yml` | Production stack for `docker stack deploy` |
| `compose.dev.yml` | Local development: Postgres, one-shot `migrate`, role `all` |
| `dev_secrets.py` | Writes `secrets/*.txt` from `.env` so dev uses the same `*_FILE` contract |
| `backup/backup.sh` | Nightly `pg_dump`, 14-day retention, `now` for an immediate dump |
| `../Makefile` | `dev`, `migrate`, `test`, `lint`, `deploy`, `rollback`, `restore`, `logs`, … |
| `../.github/workflows/` | `ci.yml` (lint, fitness functions, tests), `deploy.yml` (build → GHCR → swarm) |

## Local development

```bash
python deploy/dev_secrets.py     # reads DISCORD_TOKEN from .env; generates a dev PGPASSWORD
make dev                         # postgres:18 + migrations + role "all"
curl -s 127.0.0.1:8081/health    # {"status": "ok", ...}
curl -s 127.0.0.1:8081/metrics
```

Set `KLARA_DEV_GUILD_ID` in `.env` to sync the slash commands to one test guild
immediately (a global sync can take an hour).

## First-time setup on the server

```bash
make swarm-init            # single-node swarm
make label                 # this node hosts postgres + bot + backup
make secrets               # prompts for discord_token, pg_password, tunnel_token, ...
docker login ghcr.io       # read-only token, so restarts can pull images later
# Cloudflare Zero Trust → Tunnel → public hostname → service http://web:8080
IMAGE_TAG=<git-sha> make deploy
make migrate-prod
make ps
```

Day to day: push to `master` → GitHub builds both images → the self-hosted runner applies
migrations and runs `docker stack deploy`. A new version that fails its health check is rolled
back automatically (`failure_action: rollback`).

Schema changes follow **expand → migrate → contract** so the old and new code can run side by
side during a rolling update (05_data §8.1).

## Known constraints and how the stack handles them

- **Swarm can't bind a published port to `127.0.0.1`** — so Postgres publishes no port and the
  host-networked bot uses the socket volume. Consequence: **bot and Postgres run on the same
  node** (placement label).
- **Postgres uses `endpoint_mode: dnsrr`** (no virtual IP), so long-idle pooled connections are
  not dropped by the swarm load balancer.
- **Postgres 18 image layout:** the volume mounts at `/var/lib/postgresql`.
- **yt-dlp needs Deno** for YouTube since 2025.11.12 — installed in the image, plus `yt-dlp-ejs`.
- **Swarm configs are immutable:** after editing `backup.sh`, bump `klara_backup_sh_v1` → `_v2`.
- **Bot updates cause a short voice gap** (stop-first): unavoidable while one bot owns the shard.
- **`degraded` health answers HTTP 200**: when Postgres is down the bot keeps playing from memory
  and buffers events to the outbox volume, so Swarm must not restart it (10.8).

## High availability

- **Today (one machine):** Swarm restarts crashed services; nightly dumps keep 14 days.
- **Next cheap step:** copy `/backups` off the machine (`rclone` to R2 or another disk).
- **Point-in-time recovery:** add WAL archiving (pgBackRest or WAL-G); `wal_level=replica` is set.
- **Automatic failover** needs a second Postgres and a failover manager; only worth it when
  downtime during a hardware failure becomes unacceptable.
