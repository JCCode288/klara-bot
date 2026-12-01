## 16. Implementation

### 16.1 Repository layout

```
klara/
  main.py                      # composition root: --role bot|web|worker|all
  platform/                    # shared kernel: config, ids, clock, errors, events (envelope, EventBus, upcasters),
                               #   db (pool, UnitOfWork base), observability, outbox (file)
  modules/
    identity/ guilds/ catalog/ playback/ library/ history/ insights/ recommendations/ enrichment/ privacy/
    activity/                  # event log, subscriptions, inbox, dead letters, relay
  adapters/
    discord/                   # client, intents, command groups, views (buttons), presenters
    web/                       # FastAPI app, routes (public, auth, dashboard, api), templates, static
    worker/                    # subscription runner, scheduler, job registry
  providers/                   # optional home for provider implementations used by catalog's infrastructure
docs/architecture/             # this document (Markdown), ADRs, diagrams/gen.py
deploy/                        # stack, compose (dev), backup (from the deployment doc)
tests/
  architecture/                # import-linter config, schema-isolation test, diagram drift test
  contract/                    # per-port contract tests run against fakes and real adapters
  integration/                 # Postgres (testcontainers or the dev compose), event log, migrations
  load/                        # S1 load profile
```

### 16.2 Delivery plan

Effort is in focused developer-weeks (assumption: one developer). Each phase ends with a deployable release (Strangler-style replacement of the current bot).

| Phase | Scope | Exit criteria | Effort |
|---|---|---|---|
| P0 Foundations | platform, activity (event log + subscriptions), composition root, CI with fitness functions, migrations, deploy pipeline (already scaffolded) | empty roles deploy; architecture tests green; event round-trip test | 1.5 |
| P1 Listening MVP | catalog (yt-dlp provider, caches, registry), playback actor + LocalFfmpegEngine, slash commands, queue persistence, playback events, degraded mode | parity with today's bot; bugs P-05/P-07/P-12 have regression tests; chaos test (kill DB) passes | 3 |
| P2 Library & guilds | playlists, settings, control policies, now-playing buttons, audit | playlist commands + ➕ work; settings apply < 1 s | 2 |
| P3 History & insights | projections, interest model, recording stats, `/top`, `/stats` | rebuild from log equals incremental result | 2 |
| P4 Web | landing + Terms + Privacy, OAuth login, dashboard read views, settings, privacy (export/forget saga) | verification checklist complete | 3 |
| P5 Enrichment & recommendations | identification, genres, audio model, similarity, `/recommend` | ≥ 80 % of played recordings have genres; recommendation job < 10 min at S1 | 3 |
| P6 More providers | Spotify metadata + matching, direct URLs | match precision ≥ 90 % on a 100-track sample | 1.5 |
| P7 Hardening | load test at S1, off-site backups, WAL archiving, alerts, runbooks, Discord verification submission | SLOs met at S1 load; restore drill done | 2 |
| **Total** | | | **≈ 18 weeks** |

### 16.3 Coding standards

Python 3.13, type hints everywhere (`mypy --strict` on `modules/*/domain` and `application`), `ruff` lint/format, frozen dataclasses for DTOs and events, no ORM in the domain, SQL in repositories (SQLAlchemy Core or plain psycopg), async throughout except yt-dlp/Essentia in pools, one use case per file, errors as domain exceptions mapped to user messages in adapters, configuration only through `platform.config`.

### 16.4 Testing strategy

| Level | Target | Tooling |
|---|---|---|
| Domain unit | all rules, state machines (every transition and illegal transition), interest maths | pytest, hypothesis (property tests for queue ordering, decay) |
| Application | use cases with fake repositories/gateways | pytest, in-memory fakes |
| Contract | every port: fake and real implementation pass the same suite (e.g. SourceProvider, Repository) | pytest parametrised |
| Integration | repositories, event log ordering/gap test, migrations up/down, outbox replay | Postgres 18 in Docker |
| Architecture | dependency rules, schema isolation, event schema compatibility | import-linter, SQL checks, JSON-Schema diff |
| End-to-end | `/play` in a private test guild, dashboard login | scheduled smoke job |
| Load / chaos | S1 profile; DB kill during playback; worker kill mid-batch | custom asyncio load driver |

### 16.5 Fitness functions (automated architecture checks)

| # | Check | Protects |
|---|---|---|
| F1 | import-linter: `modules.*` may import only `platform`, their own package, and other modules' `api`/`events`; adapters may not import `infrastructure` | modularity |
| F2 | import-linter "independence": no cycles between modules; layer contract domain → application → infrastructure | acyclic graph |
| F3 | SQL: no foreign key whose referencing and referenced schemas differ; no view referencing two schemas | data ownership |
| F4 | Event schemas: new version must be backward compatible or carry an upcaster | replayability |
| F5 | Diagram drift: generate the actual import graph (pydeps) and compare with the allowed edges in `gen.py`; fail on unknown edges | docs = reality |
| F6 | Latency budgets in CI integration tests (e.g. facade calls < 50 ms with fakes) | performance regressions |
| F7 | Synthetic probe in production: `/play` of a known track every 30 min in a private guild | playback SLO |
| F8 | Privacy: every table with a `user_id` column is listed in the forget handler of its module | compliance |

Example import-linter contract:

```ini
[importlinter:contract:modules-use-facades]
name = Modules talk only through api/events
type = forbidden
source_modules = klara.modules.playback
forbidden_modules =
    klara.modules.catalog.domain
    klara.modules.catalog.application
    klara.modules.catalog.infrastructure
    klara.modules.guilds.domain
    klara.modules.guilds.application
    klara.modules.guilds.infrastructure
```

### 16.6 Generating the diagrams

All figures are diagrams-as-code (`docs/architecture/diagrams/gen.py`, Graphviz). CI runs `python gen.py` and F5; the PDF of this document is rebuilt from the Markdown sources on every change to `docs/architecture/`. Module, component, quantum, ERD and state diagrams therefore change in the same pull request as the code they describe.

## 17. Maintenance difficulties and risks

### 17.1 Risk register

L = likelihood, I = impact (H/M/L).

| # | Risk | L | I | Mitigation | Early warning |
|---|---|---|---|---|---|
| R1 | YouTube changes break yt-dlp; playback stops | H | H | yt-dlp pinned but updated weekly by automated PR + smoke test; provider strategy allows a fallback provider; circuit breaker gives clear messages | provider error rate |
| R2 | YouTube rate-limits or blocks the home IP | M | H | caching, rate limiting, no bulk prefetch, dedicated egress host later (T4) | 403/429 rate |
| R3 | Spotify restricts the endpoints needed for link metadata (Development Mode: Premium owner, five users) | M | M | Spotify is optional metadata; fall back to page/oEmbed title + search; feature-flagged | API 403s |
| R4 | Discord API/voice protocol changes (e.g. encryption updates) require library upgrades | M | H | keep discord.py current; voice behind AudioEngine; staging guild smoke test | deprecation notices, voice connect failures |
| R5 | One maintainer, many modules: cognitive load, slower changes | H | M | thin modules, strict templates, generated docs, ADRs, fitness functions; do not build modules before their phase (YAGNI) | lead time per change |
| R6 | **Over-engineering for current scale** (1 server) | M | M | implement facades in-process only; no broker, no extra services until a trigger fires; review each phase for unneeded abstraction | code volume vs features |
| R7 | Boundary erosion ("just one join") | H | H | F1–F3 block it in CI; code review checklist | linter exceptions requested |
| R8 | Event schema evolution over years of retained logs | M | H | versioned payloads, upcasters, compatibility check F4, replay test from oldest partition yearly | upcaster count |
| R9 | Recording merge complexity (re-keying history/interest) | M | M | merges are events applied idempotently; rebuild-from-log as last resort | merge failures in dead letters |
| R10 | Interest model tuning becomes guesswork | M | L | weights in config, rebuild job, offline evaluation notebook on the event log | user feedback on recommendations |
| R11 | Heavy ML dependency (Essentia/TensorFlow) blocks Python/base-image upgrades | M | M | isolated `worker` image target; enrichment extractable; audio model optional (metadata first) | build failures on upgrade |
| R12 | Licensing: Essentia AGPL, model weights CC BY-NC-SA, AcoustID non-commercial | L now / H if monetised | H | keep Klara non-commercial or replace components before monetising | business model change |
| R13 | Home hardware/network failure; no failover | M | H | nightly dumps → off-site copy; WAL archiving; documented restore; later second node | backup age alert |
| R14 | Postgres major upgrades (19 due 19 Nov 2026) and partition maintenance | M | M | upgrade after first minor release; pg_upgrade rehearsal on a dump; partition job with alert | job failures |
| R15 | Long transactions stall the event log | L | H | `idle_in_transaction_session_timeout`, no I/O inside transactions, lag alert | subscription lag |
| R16 | Privacy erasure across an append-only log is incomplete | L | H | F8 check; saga acknowledgements; scrubbing covered by tests | escalated requests |
| R17 | GIL caps audio streams per process | L now / H at S2 | M | shards per process, Opus pass-through, RemoteAudioNodeEngine | frame-delay p99 |
| R18 | Abandoned dependencies (e.g. a metadata library) | M | L | ACL adapters make swaps local; prefer maintained, popular libraries (Kùzu-style archival shows the risk) | release inactivity |

### 17.2 Maintenance cost hotspots

| Module | Why it costs | How the design limits it |
|---|---|---|
| catalog (providers) | External sites change constantly | ACL per provider, contract tests with recorded fixtures, weekly dependency updates |
| playback | Concurrency, voice networking, Discord changes | actor model, explicit state machine, AudioEngine seam, chaos tests |
| activity | Ordering, idempotency, retention, upcasting | one well-tested implementation used by all; no module-specific variants |
| enrichment | ML stack, rate limits, taxonomy mapping | optional stages, mapping table versioned, extractable |
| web | Security surface, UI churn | server-rendered, small JS, CSP, few dependencies |

### 17.3 Technical-debt guardrails

- A module may skip internal layers only while it is a pure read model (e.g. recording_stats SQL) — documented in its README.
- Any `# noqa: architecture` exception needs an ADR.
- Each phase ends with a 1-hour architecture review against sections 6, 11, 16.5.
- Delete code paths behind feature flags within two releases after rollout.

## 18. Is the design logically sound? (consistency checks)

| Concern | Resolution |
|---|---|
| Discord's 3-second rule vs slow yt-dlp | defer first, resolve asynchronously, edit reply (10.1) |
| Two bots on one guild during deploy | stop-first updates; one actor per guild; shard ownership (deployment doc, verified) |
| Queue edits from several places | single writer: the guild actor; dashboard uses commands (10.12) |
| Stream URLs expire | resolved lazily, prefetched only for the next item, early refresh (9.5) |
| Spotify has no audio | metadata provider + matching to a playable source (7.4) |
| Same song from different providers | canonical recordings + merge events (7.3) |
| No privileged intents but need listener names | member objects arrive with voice-state updates; REST fetch of a single member as fallback |
| Event ordering with concurrent writers | `tx_id` + snapshot-xmin cursor (8.4) |
| Duplicates from at-least-once delivery | inbox per subscription (8.4) |
| DB outage during playback | degraded mode + file outbox (10.8) |
| Forget-me vs "keep all logs" | events kept, personal identifiers scrubbed; aggregates recomputed (8.6) |
| Settings changed on the web, bot cached them | version + NOTIFY invalidation (10.7) |
| Cross-module dashboard queries vs no joins | API composition or replicated read models (6.6) |
| Shared DB = single quantum | accepted now; schema isolation keeps the split cheap (5.2, 6.7) |
| Analytics load vs playback | analytics in worker; read replica trigger T8 |

## 19. Architecture decision records (index)

| ADR | Title | Status |
|---|---|---|
| 001 | Modular monolith with ten bounded contexts | Proposed |
| 002 | PostgreSQL as the only database | Accepted |
| 003 | Event log in PostgreSQL with xid8 snapshot cursors, inbox, dead letters | Proposed |
| 004 | Schema per module; no cross-module foreign keys or joins | Proposed |
| 005 | Slash commands only; intents `guilds` + `voice_states` | Accepted |
| 006 | SourceProvider strategy; yt-dlp wrapped, not re-implemented; Spotify metadata-only | Proposed |
| 007 | AudioEngine strategy; local FFmpeg with Opus pass-through now | Proposed |
| 008 | Actor per guild with State pattern for playback | Proposed |
| 009 | Canonical recordings keyed for interest and stats | Proposed |
| 010 | Server-rendered web (FastAPI + Jinja2 + htmx) | Open |
| 011 | Docker Swarm + Cloudflare Tunnel + self-hosted runner | Accepted |
| 012 | Discord OAuth tokens are not stored | Proposed |
| 013 | Interest derived from events; weights in configuration | Accepted |
| 014 | No sharding now; shard id/count from configuration | Accepted |
| 015 | Diagrams and this document generated from sources in the repo | Proposed |

## 20. Open decisions

1. Web stack: server-rendered (proposed) or single-page app.
2. Legal pages on `web` or on Cloudflare Pages (uptime when the home server is down).
3. Default control policy: anyone in the channel (proposed), DJ role, or vote-skip.
4. Playlist visibility default and whether others can play your playlist.
5. Repeat modes to ship (one, queue, both — design supports all).
6. Retention after a guild removes the bot (proposed 90 days) and for archived event partitions.
7. Personal-interest weight in recommendations (proposed 0.5).
8. Confirm host hardware and upload bandwidth (12.1) — they set triggers T1/T2.
9. Spotify support in v1 (depends on the [VERIFY] spike) or later.
10. Domain/hostname for the Cloudflare Tunnel.

## Appendix A — Glossary

| Term | Meaning |
|---|---|
| Actor | Object with a private mailbox that processes messages one at a time |
| Architecture quantum | Independently deployable unit with its own data and high cohesion |
| Bounded context / module | Part of the domain with its own model, data and contract |
| Facade | The public API of a module |
| Fitness function | Automated check that an architecture characteristic still holds |
| Guild | A Discord server |
| ISRC | International Standard Recording Code, identifies a recording across services |
| Recording | The canonical song, independent of where it is played from |
| Shard | One Discord gateway connection serving a subset of guilds |
| Track | One item on one provider (a YouTube video, a Spotify track, a URL) |
| Transactional outbox | Writing an event in the same transaction as the state change |
| Upcaster | Converts an old event version to the current one when read |

## Appendix B — References

Discord developer documentation (interactions, rate limits, OAuth2, sharding guidance, bot verification FAQ); yt-dlp announcement on the external JavaScript runtime (issue #15012); discord.py `FFmpegOpusAudio.from_probe` documentation; PostgreSQL documentation (snapshot functions, partitioning) and the transaction-ID outbox ordering technique (event-driven.io); Spotify February 2026 Web API migration guide; MusicBrainz API rate limiting; Docker Swarm port-publishing behaviour; M. Richards & N. Ford, *Fundamentals of Software Architecture* and N. Ford et al., *Software Architecture: The Hard Parts* (O'Reilly) for characteristics, quanta and fitness functions.
