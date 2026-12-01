## 6. Module design

### 6.1 Module catalogue

Each module is a Python package under `klara/modules/<name>/`, owns one PostgreSQL schema of the same name, and talks to the rest of the system only through its **facade** (`api.py`) and its **integration events** (`events.py`).

| Module | Responsibility | Owns (schema) | Sync dependencies | Publishes | Consumes |
|---|---|---|---|---|---|
| **identity** | Users as Klara knows them; dashboard login (Discord OAuth2); web sessions; "may this user see/edit this guild" | users, web_sessions | — | `user.seen`, `user.tracking_changed`, `session.revoked` | `privacy.forget_requested` |
| **guilds** | Guild registry, settings (repeat, control policy, DJ role, idle timeout, stats visibility, search provider), audit log | guilds, guild_settings, audit_entries | — | `guild.joined`, `guild.left`, `settings.changed` | `privacy.forget_requested` |
| **catalog** | Tracks from every provider, canonical recordings, provider routing, search, stream resolution, cross-provider matching, availability | tracks, recordings, track_matches | — | `track.discovered`, `track.availability_changed`, `recording.merged` | — |
| **playback** | Guild players (actors), live queue, voice sessions, now-playing, exposure tracking, control policies | queue_items, now_playing, voice_sessions | catalog (resolve, stream), guilds (settings) | `session.started/ended`, `song.requested`, `play.started/ended`, `queue.changed`, `reaction.changed`, `command.used` | `settings.changed` (cache invalidation) |
| **library** | Personal playlists and items; limits; snapshot to queue | playlists, playlist_items | catalog (validate/resolve) | `playlist.song_added/removed`, `playlist.queued`, `playlist.deleted` | `privacy.forget_requested`, `track.availability_changed` |
| **history** | Immutable projections of what was played and heard: plays, listeners, reactions, sessions | plays, play_listeners, reactions, sessions_h | — | — | `session.*`, `play.*`, `reaction.changed`, `recording.merged`, `privacy.forget_requested` |
| **insights** | Interest scores (guild + personal), genre interest, recording stats, read API for `/top`, `/stats`, dashboard | interest, personal_interest, genre_interest, recording_stats | — | `interest.rebuilt` | `play.*`, `reaction.changed`, `playlist.*`, `song.requested`, `recording.genres_updated`, `recording.merged`, `privacy.forget_requested` |
| **recommendations** | Similarity computation, recommendation queries, cold-start rules | similarity | insights (interest export, top lists), catalog (recording info) | `similarity.computed` | — |
| **enrichment** | Identify recordings (metadata, fingerprint), genres (MusicBrainz, Last.fm, audio model), taxonomy mapping | genres, recording_genres, enrichment_jobs, raw_tags | catalog (link/merge recording) | `recording.identified`, `recording.genres_updated` | `track.discovered` |
| **privacy** | Opt-out, export, forget-me orchestration (saga), request tracking | privacy_requests, privacy_acks, exports | — | `privacy.forget_requested`, `privacy.export_requested` | `privacy.erased` (acks from every module) |
| **activity** (platform) | Event log, subscriptions/cursors, inbox, dead letters, file-outbox replay | events, subscriptions, inbox, dead_letters | — | — | — (delivers to others) |
| **shared kernel** (platform) | Config, secrets, ids (uuid7, snowflakes), clock, errors, event envelope, ports (EventBus, UnitOfWork), observability helpers | — | — | — | — |

### 6.2 Dependency graph and rules

![Figure 4 — Synchronous module dependencies (acyclic)](d03_modules.png)

![Figure 5 — Asynchronous event flows between modules](d03b_event_flows.png)

**Dependency rules** — enforced automatically (16.5):

1. **Acyclic.** Synchronous dependencies form a DAG: `playback → {catalog, guilds}`, `library → catalog`, `enrichment → catalog`, `recommendations → {insights, catalog}`. Everything else has no synchronous dependency.
2. **Facade only.** A module may import another module's `api` and `events` packages, nothing else (no `domain`, `application`, `infrastructure`).
3. **No shared tables.** A module reads and writes only its own schema. No cross-schema foreign keys; references are by ID and validated through the owning facade at write time.
4. **Upstream modules never call downstream ones.** Information flows back only through events (e.g. catalog never calls playback; it publishes `track.availability_changed`).
5. **Adapters hold no business rules.** `discord_adapter`, `web_adapter`, `worker_runtime` translate inputs to facade calls and render results.
6. **Shared kernel is small and stable.** Only types every module needs (IDs, clock, errors, event envelope, ports). No business concepts.
7. **One writer per table.** Each table has exactly one owning module; other modules get copies through events or data through queries.

**Adapters → modules** (which delivery adapter calls which facade):

| Adapter | identity | guilds | catalog | playback | library | history | insights | recommendations | enrichment | privacy |
|---|---|---|---|---|---|---|---|---|---|---|
| discord_adapter | ✔ upsert user | ✔ settings | — (via playback/library) | ✔ | ✔ | — | ✔ read | ✔ read | — | ✔ |
| web_adapter | ✔ login/access | ✔ | ✔ read (titles) | ✔ read | ✔ | — | ✔ read | ✔ read | — | ✔ |
| worker_runtime | — | — | — | — | — | ✔ subs | ✔ subs/jobs | ✔ jobs | ✔ subs/jobs | ✔ saga |

### 6.3 Inside a module (ports and adapters)

![Figure 6 — Internal structure of one module](d05_module_internal.png)

```
klara/modules/library/
  __init__.py
  api.py              # LibraryFacade: commands + queries; DTOs only (frozen dataclasses)
  events.py           # PlaylistSongAdded v1, PlaylistQueued v1, ... (published contract)
  subscriptions.py    # on_forget_requested, on_track_availability_changed
  domain/
    playlist.py       # Playlist aggregate: add/remove/move rules, invariants
    errors.py         # PlaylistLimitReached, DuplicateTrack, NotOwner
  application/
    ports.py          # PlaylistRepository, CatalogGateway (wraps catalog facade), UnitOfWork
    add_track.py      # one use case per file: AddTrackToPlaylist
    queue_playlist.py
    ...
  infrastructure/
    pg_repository.py  # SQL against schema "library" only
    migrations/       # alembic branch for this schema
  tests/
```

Conventions:

- **Use case = one class with `execute()`**; it opens a Unit of Work, loads aggregates through repositories, applies domain rules, records events, commits. Events and state commit **in the same transaction** (transactional outbox, 8.4).
- **Other modules are reached through gateway ports** defined by the caller (e.g. `CatalogGateway` in library). The composition root wires them to the other module's facade. When catalog becomes a service, only the gateway implementation changes (in-process → HTTP).
- **DTOs cross boundaries, entities never do.** Facades return frozen dataclasses with primitive fields; callers cannot mutate another module's state.

### 6.4 Module contracts (facades)

Signatures are indicative (async Python). `Ctx` carries actor ID, guild ID, correlation ID and locale.

**identity**
```
upsert_user(user_id, username, global_name, avatar_hash) -> UserDTO
begin_login(redirect_to) -> LoginStart(authorize_url, signed_state_cookie)
complete_login(code, state, cookie) -> SessionDTO           # OAuth2 code + PKCE
get_session(session_token) -> SessionDTO | None
revoke_session(session_token) -> None
access(session, guild_id) -> AccessDTO(can_view, can_manage)
set_tracking(user_id, enabled: bool) -> None
```

**guilds**
```
register(guild_id, name, icon) / mark_left(guild_id)
get_settings(guild_id) -> GuildSettingsDTO                    # cached in-process, versioned
update_settings(ctx, guild_id, patch, expected_version) -> GuildSettingsDTO   # optimistic lock + audit
list_audit(guild_id, page) -> Page[AuditEntryDTO]
```

**catalog**
```
resolve(ctx, query_or_url, provider_hint=None) -> ResolveResult[TrackDTO]   # single, collection or candidates
get_tracks(track_ids) -> list[TrackDTO]
get_recordings(recording_ids) -> list[RecordingDTO]
stream_for(track_id) -> StreamDescriptor                      # lazily resolved, cached until expiry
report_playback_failure(track_id, reason) -> None             # feeds availability state
link_recording(track_id, recording) / merge_recordings(from_id, into_id)   # used by enrichment
```

**playback** (commands are executed by the guild actor; the facade enqueues and awaits)
```
play(ctx, query_or_url, position="end") -> PlayResult
enqueue_tracks(ctx, track_refs, source, playlist_id=None, mode="append|next|replace") -> QueueDTO
skip(ctx) / pause(ctx) / resume(ctx) / stop(ctx) / leave(ctx)
remove(ctx, item_id) / move(ctx, item_id, new_position)
set_repeat(ctx, mode) / react(ctx, play_id, value)
get_queue(guild_id, page) -> QueuePageDTO                     # also used read-only by web
now_playing(guild_id) -> NowPlayingDTO | None
```

**library**
```
add_track(ctx, owner_id, track_ref, playlist_name=None) -> PlaylistDTO
remove_item(ctx, owner_id, track_id | position, playlist_name=None)
move_item / rename / clear / create / delete
get_playlist(viewer_id, owner_id, name=None) -> PlaylistDTO   # applies visibility rules
snapshot_for_queue(viewer_id, owner_id, name=None, shuffle=False) -> list[TrackRef]
```

**insights** (read side)
```
top_recordings(guild_id, period, by="breadth|depth", limit) -> list[RecordingStatDTO]
user_stats(guild_id, user_id, period) -> UserStatsDTO
top_genres(guild_id, user_id=None, period) -> list[GenreStatDTO]
export_interest(guild_id, min_score) -> AsyncIterator[InterestRow]   # for recommendations job
```

**recommendations**
```
recommend(guild_id, user_id, limit, exclude_recent_days) -> list[RecommendationDTO]
compute_similarity(guild_id) -> JobResult                     # worker job
```

**enrichment**: no public commands besides `reprocess(recording_id)` and `status(recording_id)`; driven by events.

**privacy**
```
request_export(user_id) -> RequestDTO     # produces a JSON bundle downloadable from the dashboard
request_forget(user_id) -> RequestDTO     # starts the saga
status(request_id) -> RequestDTO
```

### 6.5 Event contracts

Every event uses one envelope (shared kernel) and a versioned, typed payload.

```
EventEnvelope:
  event_id      uuid (v7)          unique, used for idempotency
  type          str                e.g. "play.ended"
  version       int                payload schema version
  occurred_at   timestamptz        when it happened (producer clock)
  producer      str                module name
  guild_id      int | None         partition key for ordering
  user_id       int | None         null when the user opted out
  correlation_id uuid              ties events of one interaction together
  payload       JSON               type-specific, see catalogue
```

| Event | Producer | Key payload fields | Consumers |
|---|---|---|---|
| `guild.joined` / `guild.left` | guilds | name | privacy (retention timer) |
| `settings.changed` v1 | guilds | changed keys, version, actor | playback (cache) |
| `user.seen` / `user.tracking_changed` | identity | username, tracking | insights (anonymise when opted out) |
| `track.discovered` v1 | catalog | track_id, provider, external_id, recording_id, title, artist, duration_ms, isrc | enrichment |
| `track.availability_changed` | catalog | track_id, availability | library (flag items) |
| `recording.merged` v1 | catalog | from_recording_id, into_recording_id | history, insights, recommendations |
| `session.started` / `session.ended` | playback | session_id, channel_id, end_reason | history |
| `song.requested` v1 | playback | track_id, origin_track_id, source, playlist_id | insights |
| `play.started` v1 | playback | play_id, session_id, track_id, recording_id, source, requested_by | history |
| `play.ended` v1 | playback | play_id, played_ms, end_reason, skipped_by, loop_index, listeners[{user_id, exposure_ms}] | history, insights |
| `reaction.changed` v1 | playback | play_id, recording_id, value | history, insights |
| `queue.changed` | playback | op, item_ids | (dashboard live view, later) |
| `command.used` | playback / adapters | command, options (sanitised), latency_ms | analytics only |
| `playlist.song_added/removed` v1 | library | playlist_id, track_id, recording_id | insights (personal interest) |
| `playlist.queued` v1 | library | playlist_id, count, shuffled | insights |
| `recording.identified` / `recording.genres_updated` v1 | enrichment | recording_id, genres[{genre_id, weight, source, confidence}] | insights |
| `privacy.forget_requested` | privacy | request_id, user_id | identity, guilds, library, history, insights, recommendations, activity |
| `privacy.erased` | each module | request_id, module | privacy |

**Evolution rules.** Additive changes only within a version (new optional fields). Breaking changes create `vN+1`; producers emit the new version, and an **upcaster** in the activity module converts old stored events to the latest version on read, so 2026 events stay replayable in 2030. Consumers must ignore unknown fields.

### 6.6 Cross-module queries

The dashboard often needs data from several modules (e.g. "top songs" = insights metrics + catalog titles + enrichment genres). Two sanctioned strategies:

| Strategy | Used when | Example |
|---|---|---|
| **API composition** in the adapter | Small result sets (≤ 100 IDs), freshness matters | web: `insights.top_recordings()` → IDs → `catalog.get_recordings(ids)` (one batched call) |
| **Replicated read model** via events | Large joins, hot paths, or a module that must work while the source is down | insights keeps `recording_genres` copies from `recording.genres_updated` to compute genre interest |

Forbidden: SQL joins across schemas, shared views, "just this once" reads of another module's table.

### 6.7 Extraction playbook

Steps to turn module *X* into its own service:

1. Confirm the trigger (table below) with metrics.
2. Freeze X's facade as an API spec (OpenAPI/JSON Schema) generated from its DTOs; add contract tests.
3. Implement an HTTP (or gRPC) server exposing the facade; implement a client that satisfies the callers' gateway ports.
4. Switch X's event publishing from "same-transaction insert into `activity.events`" to "insert into X's own outbox table + relay" (relay publishes to the shared log or a broker).
5. Move X's schema to its own database (dump/restore; schema is already isolated), give it its own DB role.
6. Deploy X as a new stack service; flip the composition root to the remote client; keep the in-process path behind a flag for one release.
7. Remove the in-process wiring.

| Candidate | Trigger | Expected order |
|---|---|---|
| **enrichment** | ML dependencies bloat the worker image; enrichment CPU > 1 core sustained; or MusicBrainz mirror needed | 1st |
| **audio node** (AudioEngine) | > ~150 concurrent streams per process, or upload bandwidth of the home line > 70% at peak | 2nd |
| **catalog resolver** | yt-dlp resolves > 2/s sustained, or IP-level blocking requires a dedicated egress host | 3rd |
| **insights + recommendations** (analytics) | Dashboard/stat queries visibly affect the OLTP database (p95 > 300 ms) | 4th |
| **web** | Already a separate role; becomes a separate quantum only with its own read replica | 5th |
| playback, library, guilds, identity | Stay together (the listening quantum) — tightly interactive | — |
