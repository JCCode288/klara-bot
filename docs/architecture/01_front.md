# Klara — Software Architecture Specification

**Version 1.0 (draft for review) · 14 November 2026**

Status: proposal for review. Supersedes `design/klara-app-design.md` v0.1. Companion documents: `requirements/klara-bot-requirements-v0.md` (what the system must do) and `deployment/docker-deployment.md` (how it is deployed, with test results).

Decision legend used throughout: **[DECIDED]** agreed in design sessions · **[PROPOSED]** architect's recommendation, ready to implement unless challenged · **[DECIDE]** needs the product owner's call · **[VERIFY]** depends on an external fact that must be confirmed by a spike before implementation.

## 1. Executive summary

Klara is a Discord music bot with a public landing site and a dashboard (login with Discord). It plays music in voice channels, keeps personal playlists, records every listening event, derives what people like (per song and per genre) and turns that into stats and recommendations.

**Architecture style.** A **modular monolith** organised into ten business modules (bounded contexts) plus a platform layer, with an **event log inside PostgreSQL** as the backbone between modules. One codebase and one container image run as three deployable roles — `bot`, `web`, `worker` — on Docker Swarm behind a Cloudflare Tunnel. Every module owns its own database schema, exposes a facade (synchronous API) and integration events (asynchronous), and never touches another module's tables. That makes each module **extractable into its own service** later by replacing an in-process call with a network call, without rewriting business logic.

**Why this shape.** Today the bot serves one Discord server on one on-prem machine; a distributed system would cost more to run than it saves. The design still has to grow to the Discord verification threshold (~100 servers) and to the point where Discord requires sharding (2,500 servers), and you asked for clean separation so parts can be split later. A modular monolith delivers today's simplicity with tomorrow's seams.

**Key decisions.**

| # | Decision | Status |
|---|---|---|
| 1 | Modular monolith, ten business modules, schema-per-module, no cross-module foreign keys or table access | [PROPOSED] |
| 2 | PostgreSQL 18 is the only database; event log, queues, playlists, analytics all live there | [DECIDED] |
| 3 | Event log with transaction-ID ordered cursors (gap-free), inbox de-duplication, dead letters | [PROPOSED] |
| 4 | Media sources behind a `SourceProvider` **strategy**; yt-dlp (YouTube, SoundCloud, Bandcamp…), Spotify (metadata only, matched to a playable source), direct URLs | [PROPOSED] |
| 5 | Audio playback behind an `AudioEngine` **strategy**: local FFmpeg engine now (Opus pass-through), external audio node later | [PROPOSED] |
| 6 | One **actor** per guild for playback (serialised commands, State pattern) — removes today's race bugs | [PROPOSED] |
| 7 | Canonical **recording** identity across providers; interest and stats are per recording | [PROPOSED] |
| 8 | Slash commands only, no privileged gateway intents | [DECIDED] |
| 9 | Server-rendered web (FastAPI + Jinja2 + htmx) for landing and dashboard | [DECIDE] |
| 10 | Docker Swarm, Cloudflare Tunnel, self-hosted CI runner | [DECIDED] |

**Biggest risks** (section 17): YouTube extraction breaking or blocking the home IP; Spotify API restrictions for small apps; one maintainer carrying a design with many moving parts; home-network upload bandwidth at larger scale; event-schema evolution over years of retained logs.

## 2. How to read this document

| If you want… | Read |
|---|---|
| The big picture | 1, 3, 4, 5 |
| Module boundaries, dependencies, contracts | 6, 7 |
| Data model and every entity | 8 |
| How each kind of data changes over its life | 9 |
| End-to-end behaviour | 10 |
| Which design patterns are used where | 11 |
| Numbers: load, storage, latency, hardware | 12 |
| Security, privacy, observability, deployment | 13–15 |
| How to build it, in what order | 16 |
| What will be hard to maintain | 17–18 |
| Recorded decisions | 19–20 |

Diagrams are generated from code (Graphviz sources in `docs/architecture/diagrams/gen.py`) so they can be regenerated whenever the design changes (section 16.6).
