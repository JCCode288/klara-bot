# CLAUDE.md — Klara redevelopment rules

Authoritative engineering rules for rewriting Klara. **The specification in `plan/` is the
contract; this file is how you implement it.** Both override habit and convenience.

## 0. Source of truth

| Need | Read |
|---|---|
| Module catalogue, dependency rules, facades, event contracts | `plan/klara-architecture-sources/03_modules.md` |
| Providers, matching, player engine | `plan/klara-architecture-sources/04_player.md` |
| Schemas, every table, event log design, consistency | `plan/klara-architecture-sources/05_data.md` |
| State machines per entity | `plan/klara-architecture-sources/06_states.md` |
| Runtime scenarios + pattern catalogue | `plan/klara-architecture-sources/07_runtime_patterns.md` |
| Budgets, SLOs, scaling triggers | `plan/klara-architecture-sources/08_performance.md` |
| Security, privacy, observability, deployment | `plan/klara-architecture-sources/09_security_ops.md` |
| Repo layout, phases, standards, fitness functions | `plan/klara-architecture-sources/10_impl_maint.md` |
| Context, characteristics, chosen style | `plan/klara-architecture-sources/02_context.md` |
| Process contract, image, stack, Makefile | `plan/klara-deploy/` |

Rules:

1. Before writing code in an area, read the chapter that owns it. Do not infer the design from
   the legacy `bot/` or `log_service/` code — that code is what is being replaced.
2. The spec wins. If code and spec disagree, the code is wrong unless an ADR says otherwise.
3. If the spec is marked `[DECIDE]`, `[VERIFY]`, or silent on something that changes the design,
   **stop and ask**. Do not invent a boundary, a table, or an event name.
4. Changing the design means writing an ADR under `docs/architecture/adr/NNN-title.md`
   (context / decision / consequences) in the same change. Index it in chapter 19.
5. Never edit files under `plan/` as part of implementation work. It is the input, not the output.
   The living copy of the document lives at `docs/architecture/` once P0 lands.

## 1. Target repository layout

Exactly this shape (chapter 16.1). New top-level directories need an ADR.

```
klara/
  main.py                  # composition root: --role bot|web|worker|all
  platform/                # shared kernel: config, secrets, ids, clock, errors,
                           #   events (envelope, EventBus port, upcasters), db (pool, UnitOfWork),
                           #   observability, outbox (file)
  modules/<name>/          # one package per module, see §2
  adapters/discord/        # client, intents, command groups, views, presenters
  adapters/web/            # app, routes, templates, static
  adapters/worker/         # subscription runner, scheduler, job registry
  providers/               # SourceProvider implementations used by catalog infrastructure
docs/architecture/         # document sources, ADRs, diagrams/gen.py
deploy/                    # stack, dev compose, backup (from plan/klara-deploy)
tests/{architecture,contract,integration,load}/
```

Modules, and only these ten plus `activity`: `identity`, `guilds`, `catalog`, `playback`,
`library`, `history`, `insights`, `recommendations`, `enrichment`, `privacy`, `activity`.
A new module needs an ADR.

Legacy `bot/`, `log_service/` are strangled, not patched: each phase moves behaviour into
`klara/` and deletes the legacy path it replaced in the same change. Do not add features to the
legacy tree; do not import from it inside `klara/`.

## 2. Module internals — ports and adapters, no exceptions

```
klara/modules/<name>/
  api.py              # the facade: commands + queries, DTOs only
  events.py           # published event payload types, versioned
  subscriptions.py    # handlers for events this module consumes
  domain/             # aggregates, value objects, state machines, domain errors
  application/        # ports.py + one use case per file
  infrastructure/     # SQL repositories against this module's schema, migrations/
  tests/
```

Hard rules, enforced by `tests/architecture/` (fitness functions F1–F8):

1. **Dependency direction:** `domain` imports nothing but `platform` primitives.
   `application` imports `domain`. `infrastructure` imports `application` + `domain`.
   Nothing imports upward. Adapters import `api`/`events` only.
2. **Facade only:** a module may import another module's `api` and `events`. Importing another
   module's `domain`, `application`, or `infrastructure` is a build failure.
3. **Acyclic:** the only allowed synchronous edges are
   `playback → {catalog, guilds}`, `library → catalog`, `enrichment → catalog`,
   `recommendations → {insights, catalog}`. Everything else talks via events.
4. **Upstream never calls downstream.** Information flows back only as events.
5. **Own schema only.** One writer per table, no cross-schema foreign keys, no cross-schema
   joins or views. References are by ID and validated through the owning facade at write time.
6. **DTOs cross boundaries, entities never do.** Facades return frozen dataclasses of primitives.
7. **Reach other modules through a gateway port you define** (e.g. `CatalogGateway` in
   `library/application/ports.py`), wired at the composition root. This is the extraction seam:
   going remote later changes only the gateway implementation.
8. **Adapters hold no business rules.** They translate input to a facade call and render the
   result. A conditional about music, queues, or permissions in an adapter is a bug.
9. **Shared kernel stays small:** IDs, clock, errors, event envelope, ports, config. No business
   concepts in `platform/`.

Read models may skip internal layers only while they are pure SQL reads, and only with a note in
the module's `README.md`.

## 3. Use cases and transactions

- One use case per file, one class, one `execute()`. Name it after the business action
  (`AddTrackToPlaylist`, not `PlaylistService.handle`).
- A use case: opens a Unit of Work, loads aggregates via repositories, applies domain rules,
  records events, commits. State and events commit in the **same transaction**
  (transactional outbox). No dual writes.
- **No I/O inside a transaction.** No provider call, no Discord call, no HTTP. Long transactions
  stall every event-log reader. Resolve first, then write.
- Every event consumer is an idempotent receiver: handler writes + `activity.inbox` insert
  (`ON CONFLICT DO NOTHING`) + cursor advance in one transaction. Assume at-least-once delivery.
- Domain errors are explicit exception types raised by the domain and mapped to user-facing
  messages in the adapter. Never return `None`/`False` to signal a rule violation; never let a
  provider or driver exception reach the adapter unwrapped.

## 4. Use these patterns where the spec says to (chapter 11)

| Pattern | Where it is mandatory |
|---|---|
| Facade | `api.py` per module; `PlayableResolver` for playback/library |
| Strategy | `SourceProvider`, `MatchingStrategy`, `AudioEngine`, `QueuePolicy`, `ControlPolicy` |
| Chain of Responsibility | `ProviderRegistry` URL routing (Spotify → yt-dlp → direct HTTP) |
| Decorator | `Metrics(CircuitBreaker(RateLimited(Caching(provider))))`; Shuffle over QueuePolicy |
| Bridge | player logic ↔ `AudioEngine` |
| Actor | one `GuildPlayer` per guild, an `asyncio.Queue` of `PlayerCommand` |
| State | `PlayerState` classes; illegal command → friendly answer, not an exception |
| Command | `PlayerCommand` objects; future dashboard queue commands |
| Observer | `ExposureTracker` on voice-state updates |
| Repository + Unit of Work | module `infrastructure` |
| Domain events + outbox | every state change |
| Idempotent Receiver | every subscription |
| Saga | forget-me across modules |
| Anti-Corruption Layer | every external client (yt-dlp, Spotify, MusicBrainz, Last.fm, AcoustID) |
| Upcaster | `activity` event reader |
| Composition root / DI | `klara/main.py` only |

Banned shapes, no matter how short they look:

- `if provider == "spotify"` / `if source == ...` chains where a Strategy exists.
- Boolean player flags (`is_playing`, `is_paused`) — the state machine is the state.
- Locks or shared mutable player objects — the actor serialises commands.
- Direct `discord.py` voice calls from player logic — go through `AudioEngine`.
- External JSON (yt-dlp dicts, Spotify payloads) passed beyond the ACL adapter.
- Globals, singletons, service locators, module-level clients. Inject dependencies.
- Reading config or env vars anywhere but `platform/config`.
- A second copy of ordering/idempotency/retry logic. `activity` owns it; reuse it.

## 5. DRY and decomposition

- Second occurrence of the same logic is extracted. There is never a third copy.
  Cross-cutting behaviour (caching, rate limiting, breaker, metrics, retry) is a **decorator or
  platform helper**, never pasted into providers or repositories.
- Common shapes that must exist exactly once: event envelope, UUIDv7/snowflake IDs, clock,
  Unit of Work base, subscription runner, lease logic, pagination DTO, error→message mapping,
  interest decay function, token-set similarity scoring.
- Split a file when it stops being scannable top-to-bottom or mixes responsibilities. One
  aggregate per domain file, one use case per application file, one provider per module in
  `providers/`.
- Delete code the rewrite replaces, in the same change. No `_old`, no commented-out blocks, no
  dead flags. Feature-flagged paths are removed within two releases.

## 6. Code standards (chapter 16.3)

- Python 3.13, `async` throughout. Blocking work (yt-dlp, Essentia, fpcalc) runs in a bounded
  pool sized from config — never on the event loop.
- Type hints everywhere. `mypy --strict` must pass on `modules/*/domain` and
  `modules/*/application`. `ruff` lints and formats the whole tree.
- Frozen dataclasses for DTOs and event payloads. No ORM in the domain; SQL lives in
  repositories (plain `psycopg`, or SQLAlchemy Core where it pays).
- Naming: modules and packages singular-domain nouns as in the catalogue; event types
  `noun.verb_past` (`play.ended`, `settings.changed`); facade methods are verbs
  (`resolve`, `enqueue_tracks`, `snapshot_for_queue`); DTOs end in `DTO`, ports end in
  `Repository`/`Gateway`, use cases are verb phrases.
- Comments: default none. Write self-documenting names and small functions. Comment only a
  non-obvious *why* — a platform constraint, a workaround, a gotcha (e.g. why cursors order by
  `(tx_id, position)`). Never narrate what the code already says.
- Logs are `structlog` JSON with `ts, level, role, module, event, guild_id, correlation_id`.
  No message content, no personal data beyond IDs, no secrets. Carry `correlation_id` from
  interaction through facade, events, and handlers.
- Every facade method emits RED metrics; every role serves `/metrics` and `/health`
  (`ok` / `degraded` / `failed` — Swarm restarts only on `failed`).

## 7. Data rules (chapter 8)

- One database `klara`, one schema per module, Alembic branch per schema.
- Discord IDs `bigint`; Klara IDs `uuid` v7; timestamps `timestamptz` in UTC.
- Guild-scoped tables start their primary key or index with `guild_id`.
- Breaking schema changes follow **expand → migrate → contract** so old and new code run side by
  side during a rolling deploy. Migrations are reversible and tested up/down.
- State transitions live in the domain layer; critical ones also get `CHECK` constraints.
- Events are additive within a version. Breaking payload change → `vN+1` plus an upcaster.
  Consumers ignore unknown fields.
- Every table with a `user_id` column must be handled by its module's forget-me handler (F8).

## 8. Reliability, performance, privacy — non-negotiable

- **Defer first.** Every Discord interaction is acknowledged in under 3 s, then worked
  asynchronously, then the reply is edited. Never block an interaction on a resolve.
- **Degraded mode:** when Postgres is unreachable, the actor keeps playing from memory, events go
  to the file outbox (fsync per write, replayed in order), and commands needing persistence answer
  "temporarily unavailable, current music continues". Health says `degraded`, not `failed`.
- Opus pass-through (`FFmpegOpusAudio.from_probe`); PCM only when volume or a non-Opus source
  forces it. Prefetch the next item's stream descriptor only.
- Respect the budgets: `/play` first audio p95 ≤ 8 s (search) / ≤ 3 s (cached), skip p95 ≤ 2 s,
  dashboard p95 ≤ 300 ms, event lag p95 ≤ 30 s. Connection pools: bot 5, web 10/replica,
  worker 5/replica.
- Provider politeness is built in, not optional: cache (search 24 h, metadata 30 d, descriptors
  until `expires_at − 5 min`, negatives 10 min), token-bucket rate limit, breaker after
  5 failures in 60 s. No bulk prefetch, no polling of Discord.
- Security: intents `guilds` + `voice_states` only, no privileged intents; invite permissions
  `3165184`; OAuth2 code + PKCE + `state`, tokens discarded, never stored; session cookie
  `Secure; HttpOnly; SameSite=Lax` with only the hash persisted; CSRF token on every
  state-changing request; URL scheme allow-list with private/loopback ranges blocked (SSRF);
  secrets via `*_FILE` and never logged.
- Privacy by default: no message content, no member lists, no tokens. Opted-out users keep full
  functionality; their events are recorded with `user_id = NULL`.

## 9. Testing (chapter 16.4) — part of the change, not a follow-up

Every change ships with its tests:

| Level | What |
|---|---|
| Domain unit | every rule; every state transition **and** every illegal transition; interest maths (hypothesis for queue ordering and decay) |
| Application | use cases against in-memory fake repositories and gateways |
| Contract | each port: fake and real implementation pass the same parametrised suite |
| Integration | repositories, event-log ordering/gap test, migrations up/down, outbox replay, on real Postgres |
| Architecture | import-linter contracts, schema-isolation SQL check, event-schema compatibility, diagram drift |
| Load / chaos | S1 profile; kill the DB during playback; kill a worker mid-batch |

Coverage gate: `domain` + `application` ≥ 85%. The regression tests for legacy bugs P-05, P-07,
P-12 must exist and stay green. A change that cannot be tested without Discord or Postgres is in
the wrong layer — move the rule into `domain`.

## 10. Build order (chapter 16.2) — YAGNI is a rule here

Build phases in order; each ends deployable. **Do not build a module before its phase** and do not
add abstraction that no current phase uses (risk R6).

| Phase | Scope |
|---|---|
| P0 | platform, activity (event log + subscriptions), composition root, migrations, CI with fitness functions, deploy pipeline |
| P1 | catalog (yt-dlp provider, caches, registry), playback actor + `LocalFfmpegEngine`, slash commands, queue persistence, playback events, degraded mode |
| P2 | library, guilds settings, control policies, now-playing buttons, audit |
| P3 | history projections, insights interest model, recording stats, `/top`, `/stats` |
| P4 | web: landing + legal pages, OAuth login, dashboard read views, settings, privacy export/forget saga |
| P5 | enrichment (identify, genres, audio model), recommendations similarity, `/recommend` |
| P6 | Spotify metadata + matching, direct URLs |
| P7 | load test at S1, backups/WAL, alerts, runbooks, verification submission |

No broker, no extra service, no second database until a trigger in chapter 12.7 actually fires.
Extraction follows the playbook in 6.7, not improvisation.

## 11. Working agreement

- Verify before assuming. Read the spec chapter, read the existing code, check library APIs
  against current docs (`context7`) even when confident — `discord.py` 2.7, `yt-dlp`, `psycopg` 3
  all move. Never build on a guessed API or a guessed table shape.
- Break work into steps, confirm each step holds before the next, and say which spec section each
  step implements. For multi-step design work, reason through the sequence before coding.
- Prefer finishing a thin vertical slice (adapter → facade → use case → domain → repository →
  event → test) over half-building several layers.
- Keep diagrams and docs in the same change as the code: `docs/architecture/diagrams/gen.py` is
  the source of the figures, and CI fails on drift (F5).
- Any `# noqa: architecture` requires an ADR. Boundary erosion ("just one join", "just read their
  table once") is rejected on sight — it is logged as risk R7 for a reason.
- Be pragmatic about scope, strict about boundaries: ship the smallest correct slice that keeps
  every rule in this file intact.
