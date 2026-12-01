## 13. Security and privacy design

| Area | Design |
|---|---|
| Discord permissions | Invite permissions `3165184` (View Channels, Send Messages, Embed Links, Connect, Speak); gateway intents `guilds` + `voice_states`; no privileged intents |
| Dashboard login | OAuth2 authorization code with `state` and PKCE; scopes `identify guilds`; access/refresh tokens discarded after login |
| Sessions | Random 256-bit token in a `Secure; HttpOnly; SameSite=Lax` cookie; only its hash stored; 7-day sliding expiry; revoke on logout/forget |
| CSRF | Synchroniser token on every state-changing request (`/api/*` POST/PUT/DELETE) plus `SameSite=Lax` |
| Authorisation | identity.access: may view a guild if it is in the user's OAuth guild list **and** the bot is in it; may manage if permissions include Manage Server or Administrator; checked on every request |
| Input safety | Slash-command options validated by type; URLs: scheme allow-list, private/loopback ranges blocked for the direct-HTTP provider (SSRF), max duration and size; HTML escaped by Jinja2 autoescape; CSP header |
| Secrets | Swarm secrets via `*_FILE`; never logged; rotation documented |
| Database | No published port; socket for the bot; per-module (later) or per-container roles with schema grants; `pg_hba` scram-sha-256 everywhere |
| Transport | Cloudflare terminates TLS; tunnel to `web`; origin unreachable from the internet; real client IP from `CF-Connecting-IP`, stored hashed |
| Rate limiting | Cloudflare rules on `/auth/*`, `/api/*`; per-user command cooldowns in the bot (e.g. 5 `/play` per 10 s) |
| Privacy | Data minimisation (no message content, no member lists, no tokens), opt-out without losing features, export as JSON, forget-me saga with verifiable acknowledgements, retention table (8.6), Privacy Policy generated from the data inventory |
| Supply chain | Pinned dependencies with hashes, weekly update PRs, image built in CI, base images pinned by digest |

## 14. Observability

| Signal | Implementation |
|---|---|
| Logs | structlog JSON to stdout: `ts, level, role, module, event, guild_id, correlation_id`; no personal data beyond IDs; Docker log rotation |
| Metrics | Prometheus-format endpoint per role (`/metrics`, internal only): RED per facade method, interaction ack latency, `/play` timings, frame-send delay, active streams, resolver pool usage, provider errors by type, circuit states, subscription lag, dead letters, DB pool usage |
| Tracing | correlation ID from interaction → facade → events → handlers (OpenTelemetry optional later) |
| Health | `/health` per role: `ok` / `degraded` (DB down but music playing) / `failed`; Swarm restarts only on `failed` |
| Dashboards & alerts | Grafana (optional container) or simple alert script: event lag > 5 min, dead letters > 0, provider error rate > 5 %, ack p99 > 2 s, disk > 70 %, backup older than 26 h |

## 15. Deployment view

![Figure 25 — Modules mapped to containers](d06_deployment.png)

Detailed in `deployment/docker-deployment.md` (tested). Summary: one image, two build targets (`app`, `worker`); Swarm stack with `bot` (host network, pinned to the DB node), `web`, `worker`, `postgres` (no published port), `backup`, `cloudflared`; GitHub Actions builds and a self-hosted runner deploys; bot updates are stop-first (one owner per shard), others start-first with automatic rollback.
