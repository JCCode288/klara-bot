## 10. Key runtime scenarios

### 10.1 `/play <query>` (cold: not cached)

| # | Component | Action | Time budget |
|---|---|---|---|
| 1 | discord_adapter | Receive interaction, **defer** (ephemeral "thinking") | < 0.3 s (hard limit 3 s) |
| 2 | adapter → identity | `upsert_user` (cached 10 min) | < 10 ms |
| 3 | adapter → playback | `play(ctx, query)`; command enqueued to guild actor | — |
| 4 | actor | If Idle: start voice connect **in parallel** with step 5 | 0.5–1.5 s |
| 5 | playback → catalog | `resolve(query)` → registry → search provider (yt-dlp in pool) | 1.5–4 s |
| 6 | catalog | Upsert track + provisional recording; publish `track.discovered` (same tx) | < 20 ms |
| 7 | actor | Insert queue item, publish `song.requested` (same tx) | < 20 ms |
| 8 | actor | If nothing playing: `catalog.stream_for` → AudioEngine.play → `play.started`; post now-playing message with buttons | 0.3–0.8 s |
| 9 | adapter | Edit deferred reply: "Playing …" or "Added at position n" | < 0.2 s |

### 10.2 Song ends → interest updated

1. AudioEngine `on_end` → actor command `TrackEnded`.
2. Actor closes exposure intervals, publishes `play.ended` (listeners, played_ms, end_reason) and starts the prefetched next item.
3. Worker subscription `history` inserts `plays`, `play_listeners`.
4. Worker subscription `insights` applies signals per listener (heard / skipped / requested) with lazy decay; updates `interest`, `genre_interest` (using replicated recording genres), marks `recording_stats` dirty.
5. Every 5 minutes the stats job refreshes dirty `recording_stats` rows.

### 10.3 Now-playing buttons ❤️ 👎 ➕ ⏭

`custom_id = "np:<action>:<play_id>"` (persistent view, survives restarts). Adapter acknowledges (deferred update) → checks the play is still current for ❤️/👎/⏭ (➕ works on any past play) → `playback.react` / `library.add_track` / `playback.skip` → ephemeral confirmation.

### 10.4 `/playlist play`

Adapter → `library.snapshot_for_queue(...)` → list of `TrackRef` → `playback.enqueue_tracks(..., source=playlist)`. Orchestration lives in the adapter so library and playback stay independent. Streams are resolved lazily per item at play time.

### 10.5 Spotify link

`/play https://open.spotify.com/track/…` → registry routes to SpotifyProvider (metadata) → PlayableResolver → MatchingStrategy (cache → ISRC → score) → playable YouTube track; queue item stores `track_id` (YouTube) and `origin_track_id` (Spotify); both tracks share the recording via ISRC.

### 10.6 Dashboard login

`/auth/login` → identity.begin_login → redirect to Discord (`identify guilds`, `state`, PKCE) → `/auth/callback` → identity.complete_login (exchange code, fetch user + guilds, upsert user, create session; tokens discarded) → cookie → `/app`.

### 10.7 Admin changes a setting

web → identity.access (Manage Server bit) → guilds.update_settings(expected_version) → row + audit + `settings.changed` (same tx) + `NOTIFY settings_changed` → bot invalidates its cache within a second.

### 10.8 Database outage while music plays

Actor keeps playing from memory → events to file outbox → new `/play` and playlist edits answer "temporarily unavailable" → health endpoint reports degraded (not failed, so Swarm doesn't restart the bot) → DB back → outbox replays in order → queue re-persisted.

### 10.9 Forget-me

Section 9.7. Completion target ≤ 24 h; typical < 1 min.

### 10.10 Enrichment of a new track

`track.discovered` → enrichment job Pending → identify (yt-dlp metadata → title parsing → fingerprint via AcoustID) → MusicBrainz/Last.fm genres → (fallback) audio model → map to taxonomy → `recording.genres_updated` → insights refresh genre interest for listeners of that recording.

### 10.11 Nightly recommendations

Leased job per guild: `insights.export_interest(guild, min_score>0)` → cosine similarity over recordings with ≥ 3 interested users → keep top 20 per recording → swap table → `similarity.computed`.

### 10.12 Editing the live queue from the dashboard (not in v1)

Only the actor that owns the guild may change its queue. A future dashboard edit would write a **command** (`playback.commands` table + `NOTIFY`) that the owning bot instance consumes and executes through the actor — never a direct row update. Documented here so nobody implements the shortcut.

## 11. Design patterns catalogue

| Pattern | Where | Why | Rejected alternative |
|---|---|---|---|
| **Modular monolith / bounded contexts** | Whole system | Evolvability without distributed-system cost | Microservices |
| **Ports & Adapters (hexagonal)** | Inside every module | Business rules testable without Discord/DB | Active-record models with framework calls |
| **Facade** | `api.py` per module; PlayableResolver | One stable entry point; hides internals | Importing internals |
| **Strategy** | SourceProvider, MatchingStrategy, AudioEngine, QueuePolicy, ControlPolicy | Swap behaviour per config/guild without `if` chains | Conditionals in player code |
| **Chain of Responsibility** | ProviderRegistry URL routing | Add providers without editing routing | Central regex switch |
| **Decorator** | Caching / RateLimited / CircuitBreaker / Metrics around providers; Shuffle around QueuePolicy | Cross-cutting concerns composable | Mixing caching into providers |
| **Bridge** | Player logic ↔ AudioEngine | Vary player rules and audio transport independently | Player tied to discord.py voice |
| **Actor** | GuildPlayer per guild | Serialised commands, no locks, no races | Locks around shared player objects |
| **State** | PlayerState classes | Explicit legal transitions; readable | Boolean flags (`is_playing`, `is_paused`) |
| **Command** | PlayerCommand objects; future dashboard queue commands | Queueable, loggable, testable actions | Direct method calls from handlers |
| **Observer** | ExposureTracker on voice-state updates | Decouples tracking from playback | Polling channel members |
| **Repository + Unit of Work** | Per module infrastructure | Persistence ignorance; one transaction per use case | ORM sessions leaking into domain |
| **Domain events + Transactional Outbox** | All state changes | State and event commit atomically | Dual writes (DB then publish) |
| **Event log with consumer cursors** | activity | Replayable history, independent consumers | Fire-and-forget pub/sub (today) |
| **Idempotent Receiver (Inbox)** | Every subscription | At-least-once delivery becomes exactly-once effect | Hoping for no duplicates |
| **Saga (orchestrated)** | Forget-me across modules | Multi-module erasure with acknowledgements | Cross-schema delete script |
| **CQRS-lite (read models)** | insights/recommendations read side, dashboard | Fast reads, write model stays simple | Heavy joins on OLTP tables |
| **Anti-Corruption Layer** | Spotify, MusicBrainz, Last.fm, yt-dlp adapters | External models never leak into the domain | Passing provider JSON around |
| **Circuit Breaker, Retry with backoff, Bulkhead** | Providers, metadata clients, resolver pool | Failures stay contained | Unbounded retries |
| **Optimistic locking** | guild_settings.version | Concurrent edits detected | Last write wins |
| **Composition root / Dependency Injection** | `klara/main.py` per role | Wiring in one place; easy role splits | Service locators, globals |
| **Upcaster** | activity event reader | Old events stay readable | Rewriting the log on schema change |
| **Strangler Fig** | Migration from the current bot | Replace features incrementally | Big-bang rewrite cut-over |
