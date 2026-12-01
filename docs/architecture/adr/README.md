# Architecture decision records

The index in chapter 19 of the architecture document is authoritative; this directory holds the
records themselves. One file per decision, named `NNN-title.md`, each with context, decision and
consequences. Changing the design means adding or superseding a record in the same change
(CLAUDE.md §0).

| ADR | Title | Status |
|---|---|---|
| [001](001-modular-monolith.md) | Modular monolith with ten bounded contexts | Proposed |
| [002](002-postgresql-only.md) | PostgreSQL as the only database | Accepted |
| [003](003-event-log-in-postgres.md) | Event log in PostgreSQL with xid8 cursors, inbox, dead letters | Proposed |
| [004](004-schema-per-module.md) | Schema per module; no cross-module foreign keys or joins | Proposed |
| [005](005-slash-commands-only.md) | Slash commands only; intents `guilds` + `voice_states` | Accepted |
| [006](006-source-provider-strategy.md) | SourceProvider strategy; yt-dlp wrapped, Spotify metadata-only | Proposed |
| [007](007-audio-engine-strategy.md) | AudioEngine strategy; local FFmpeg with Opus pass-through | Proposed |
| [008](008-actor-per-guild.md) | Actor per guild with the State pattern for playback | Proposed |
| [009](009-canonical-recordings.md) | Canonical recordings keyed for interest and stats | Proposed |
| [010](010-server-rendered-web.md) | Server-rendered web (FastAPI/Jinja2/htmx) | Open |
| [011](011-swarm-cloudflare-tunnel.md) | Docker Swarm + Cloudflare Tunnel + self-hosted runner | Accepted |
| [012](012-no-stored-oauth-tokens.md) | Discord OAuth tokens are not stored | Proposed |
| [013](013-interest-from-events.md) | Interest derived from events; weights in configuration | Accepted |
| [014](014-no-sharding-now.md) | No sharding now; shard id/count from configuration | Accepted |
| [015](015-docs-generated-from-repo.md) | Diagrams and the document generated from sources in the repo | Proposed |
| [016](016-guilds-settings-subset-in-p1.md) | A guilds subset ships in P1 for repeat-mode parity | Accepted |
| [017](017-voice-transport-encryption-only.md) | Pin `davey` 0.1.x and wait for the DAVE session before streaming | Accepted |
| [018](018-duplicate-detection-in-the-queue.md) | Duplicate songs are detected on enqueue and offered as a promotion | Accepted |
