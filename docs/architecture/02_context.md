## 3. Context, scope and constraints

![Figure 1 — System context](d01_context.png)

### 3.1 Actors and surfaces

| Actor | Surface | What they do |
|---|---|---|
| Server member | Discord (slash commands, buttons) | Play music, manage the queue, save to their playlist, react ❤️/👎, see stats and recommendations |
| Server admin | Discord + dashboard | Change server settings (repeat mode, who may control playback, stats visibility), see audit log |
| Any Discord user | Dashboard | See personal stats, edit playlist, export or delete their data |
| Visitor / Discord reviewer | Landing site | Learn what Klara does, invite it, read Terms of Service and Privacy Policy |
| Operator (you) | Server, CI, logs | Deploy, back up, monitor |

### 3.2 External systems

| System | Used for | Interface | Notes |
|---|---|---|---|
| Discord Gateway + Voice | Commands, buttons, voice-state updates, audio | WebSocket + UDP (discord.py) | Intents: `guilds`, `voice_states` only |
| Discord REST + OAuth2 | Messages, dashboard login (`identify guilds`) | HTTPS | Global limit 50 requests/s; interaction responses excluded |
| YouTube and other media sites | Search, metadata, audio streams | yt-dlp library (+ Deno runtime) | Most fragile dependency (17) |
| Spotify Web API | Metadata of shared Spotify links | HTTPS, client credentials | **No audio**; 2026 Development Mode restrictions [VERIFY] |
| MusicBrainz, Last.fm, AcoustID | Song identification and genre tags | HTTPS | MusicBrainz ~1 request/s |
| Cloudflare | Tunnel to the web role, CDN, WAF | `cloudflared` | Only HTTP traffic; voice never passes through it |

### 3.3 Constraints

| Constraint | Source | Consequence |
|---|---|---|
| Initial interaction response within **3 seconds**; token then valid 15 minutes | Discord | Every command defers first, works asynchronously, edits the reply |
| One voice connection per guild per bot | Discord | Exactly one playback owner per guild (actor + shard ownership) |
| Sharding required at 2,500 guilds; plan from ~2,000; ~1 shard per 1,000 guilds | Discord | Shard id/count from config; all shared state in the DB |
| Verification to exceed 100 servers; Terms + Privacy pages | Discord | Landing site carries legal pages; dashboard provides data controls |
| Voice needs host networking under Swarm | Tested | Bot container on `host` network; reaches Postgres by socket |
| Single on-prem host, residential uplink | Environment | Capacity ceiling on upload bandwidth (12) |
| Python 3.13, discord.py 2.7 | Team skill / existing code | GIL limits per-process audio fan-out (12.5) |
| PostgreSQL only | [DECIDED] | Event log, queues, analytics in one engine |

### 3.4 In scope / out of scope (v1)

In scope: everything in the requirements baseline v0.6 plus multi-source playback (7). Out of scope for v1: editing the live queue from the dashboard (read-only now-playing/queue view; see 10.12), voice recording, lyrics, paid tiers, mobile app, multi-region.

## 4. Architecture characteristics

Characteristics are ranked; the top three drive structural decisions (the "driving characteristics").

| Rank | Characteristic | Definition for Klara | Measure / target | Fitness function (16.5) |
|---|---|---|---|---|
| 1 | **Evolvability / modularity** | Any module can be changed, replaced or extracted without touching others | 0 forbidden imports; 0 cross-schema FKs; extraction of one module ≤ 2 weeks | import-linter contracts, schema-isolation SQL check |
| 2 | **Playback reliability** | Music keeps playing; commands always answered | 100% interactions acknowledged < 3 s; < 1 audible gap per hour per stream; playback survives DB outage | synthetic `/play` probe, frame-delay metric |
| 3 | **Data integrity (no lost events)** | Every listening event is recorded exactly once in effect | 0 lost events in chaos test (DB kill); duplicate-apply rate 0 | outbox chaos test, inbox uniqueness |
| 4 | Performance | Fast commands and dashboard | `/play` first audio p95 ≤ 8 s (search), skip p95 ≤ 2 s, dashboard p95 ≤ 300 ms | latency histograms + alerts |
| 5 | Scalability | Grow 1 → 100 → 2,000 servers without redesign | S1 on current box; S2 by adding processes/hosts only | capacity test at S1 load |
| 6 | Privacy & compliance | Data minimisation, user control, verifiable deletion | forget-me completes ≤ 24 h; no Discord tokens stored | privacy saga test, data-inventory review |
| 7 | Security | Least privilege everywhere | no privileged intents; invite permissions 3165184; DB role per module | config lint, grant check |
| 8 | Observability | Know when and why things break | every module emits RED metrics; event lag visible | dashboard + alert rules exist |
| 9 | Deployability | Safe, boring deploys | deploy ≤ 5 min, automatic rollback on failed health | CI pipeline |
| 10 | Testability | Rules testable without Discord/DB | domain + application coverage ≥ 85% | coverage gate |
| — | Cost | Runs on existing hardware | €0 extra infra at S0–S1 | — |

Implicit characteristics accepted as trade-offs: *elasticity* (not needed: load is predictable, evening peak) and *multi-region availability* (single home server; target 99.5%).

## 5. Architecture style

### 5.1 Options considered

| Style | Fit for driving characteristics | Verdict |
|---|---|---|
| Layered monolith (today's shape) | Poor evolvability: technical layers cut across every feature | Rejected |
| **Modular monolith** (domain-partitioned) | High evolvability if boundaries are enforced; simplest operations; one database | **Chosen for now** |
| Service-based (a few coarse services, shared DB) | Good later step; extra deploy/ops cost today | Target shape when a trigger fires (6.7) |
| Microservices | Best independent scaling, worst cost for one maintainer and one server | Rejected (now) |
| Event-driven (broker-centric) | Great for analytics fan-out; heavy for request/response commands | Adopted **internally** via the event log, not as the whole style |

### 5.2 Architecture quanta

An architecture quantum is an independently deployable part with high functional cohesion and its own data. Because all three roles share one database today, **Klara is a single quantum** — a schema change can break any role. The design limits that coupling with schema-per-module and contract-only access, so splitting into separate quanta later is a deployment change plus a data move, not a redesign.

![Figure 2 — Architecture quanta today and target](d04_quanta.png)

### 5.3 Logical components (domain partitioning)

![Figure 3 — Logical components by domain](d02_components.png)

| Domain | Modules | Why grouped |
|---|---|---|
| Listening | playback, catalog, library | The real-time path: what plays, from where, from which playlist |
| Insight | history, insights, recommendations, enrichment | Derived from events; tolerant of delay; CPU/IO heavy batch work |
| Community & trust | guilds, identity, privacy | Configuration, people, permissions, compliance |
| Platform | activity (event log), shared kernel | Technical infrastructure every module relies on |
