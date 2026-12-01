## 8. Data architecture

### 8.1 Conventions

- One PostgreSQL database `klara`, **one schema per module**, one database role per module with `USAGE` on its own schema only (plus `INSERT` on `activity.events`). Roles map to modules, not to containers — the bot process connects with the playback role for playback code paths, etc. (practical simplification at S0–S1: one connection role per *container* with grants to the schemas of the modules it hosts; per-module roles are introduced at extraction time) [PROPOSED].
- Discord IDs `bigint`; Klara IDs `uuid` v7 (time-ordered, index-friendly); timestamps `timestamptz` UTC.
- **No cross-schema foreign keys.** Within a schema, normal FKs and constraints.
- Every guild-scoped table has `guild_id` as the first column of its primary key or an index (sharding-ready).
- Soft state (`status`, `availability`) uses PostgreSQL enums owned by the module; transitions are enforced in the domain layer (section 9), and critical ones also by `CHECK` constraints.
- Migrations: Alembic, one branch per schema; **expand → migrate → contract** for every breaking change so old and new code can run side by side during a rolling deploy.

### 8.2 Entity-relationship diagrams

![Figure 9 — ERD, listening domain (catalog, playback, library)](d09a_erd_listening.png)

![Figure 10 — ERD, insight domain (history, insights, recommendations, enrichment)](d09b_erd_insight.png)

![Figure 11 — ERD, trust and platform (identity, guilds, privacy, activity)](d09c_erd_trust.png)

Dashed grey lines are **references by ID across schemas** (no FK); solid lines are FKs inside a schema.

### 8.3 Entity specifications

#### identity

**users** — a Discord user Klara has seen (activity or login). Never a full member list.
| Column | Type | Constraints / notes |
|---|---|---|
| user_id | bigint | PK (Discord snowflake) |
| username, global_name | text | refreshed on activity/login |
| avatar_hash | text null | |
| tracking | enum(on, opted_out) | default on |
| first_seen_at, last_seen_at | timestamptz | |
| deleted_at | timestamptz null | tombstone after forget; personal fields nulled |

**web_sessions** — dashboard sessions; the cookie holds a random 256-bit token, the table holds its SHA-256.
| Column | Type | Notes |
|---|---|---|
| session_hash | bytea | PK |
| user_id | bigint | FK users |
| guild_access | jsonb | `[{guild_id, permissions}]` from Discord at login |
| created_at, last_seen_at, expires_at | timestamptz | 7-day sliding expiry; index on expires_at |
| ip_hash, user_agent | bytea, text | audit/security; IP hashed with a rotating salt |

#### guilds

**guilds**: `guild_id bigint PK`, `name`, `icon_hash`, `status enum(active, left, purged)`, `joined_at`, `left_at`.

**guild_settings** (1:1): `guild_id PK/FK`, `repeat_mode enum(off, one, queue)`, `control_policy enum(anyone, dj_role, vote_skip)`, `dj_role_id bigint null`, `vote_skip_pct smallint default 50 CHECK 1..100`, `idle_timeout_s int default 300 CHECK 30..3600`, `stats_visibility enum(members, admins, off)`, `search_provider text default 'ytdlp'`, `version int` (optimistic locking), `updated_by`, `updated_at`.

**audit_entries**: `audit_id uuid PK`, `guild_id` (index with `at desc`), `actor_id`, `action text`, `before jsonb`, `after jsonb`, `at`.

#### catalog

**recordings** — the canonical song.
| Column | Type | Notes |
|---|---|---|
| recording_id | uuid | PK |
| status | enum(provisional, identified, merged) | merged rows point to `merged_into` |
| merged_into | uuid null | FK recordings |
| mb_recording_id | uuid null | unique when not null |
| isrc | text null | index |
| artist, title | text | best known values |
| duration_ms | int null | |

**tracks** — one item on one provider.
| Column | Type | Notes |
|---|---|---|
| track_id | uuid | PK |
| provider | text | `ytdlp:youtube`, `ytdlp:soundcloud`, `spotify`, `http` |
| external_id | text | provider's ID or canonical URL; unique (provider, external_id) |
| recording_id | uuid | FK recordings (provisional at first) |
| title, artist_text | text | as provided |
| duration_ms | int null | null for live streams |
| isrc | text null | |
| playable | bool | false for metadata-only providers |
| availability | enum(available, degraded, unavailable) | 9.4 |
| failure_count, last_checked_at | int, timestamptz | |
| created_at | timestamptz | |

**track_matches** — metadata-only track → playable track: `source_track_id PK`, `playable_track_id`, `method enum(isrc, score, user_pick)`, `score real`, `matched_at`.

#### playback

**queue_items**: `item_id uuid PK`, `guild_id bigint`, `position int` (unique per guild, deferrable), `track_id uuid` (playable), `origin_track_id uuid null` (e.g. the Spotify track), `added_by bigint`, `source enum(request, playlist, recommendation)`, `playlist_id uuid null`, `added_at`. Index `(guild_id, position)`.

**now_playing**: `guild_id PK`, `play_id uuid`, `track_id uuid`, `state enum(playing, paused)`, `started_at`, `paused_ms int`, `owner_instance text`, `updated_at`.

**voice_sessions**: `session_id uuid PK`, `guild_id`, `channel_id`, `started_at`, `ended_at null`, `end_reason enum(left, idle, empty_channel, disconnected, crash)`.

#### library

**playlists**: `playlist_id uuid PK`, `owner_id bigint`, `name text` (unique per owner, case-insensitive via `lower(name)` index), `visibility enum(private, servers, public)` default private, `created_at`, `updated_at`.

**playlist_items**: PK `(playlist_id, track_id)` (no duplicates), `position int` unique per playlist, `recording_id uuid`, `flagged_unavailable bool`, `added_at`.

Limits (`MAX_PLAYLISTS_PER_USER=1`, `MAX_PLAYLIST_SONGS=200`) are configuration enforced in the domain; raising them needs no migration.

#### history (append-mostly projections)

**plays**: `play_id uuid PK`, `session_id`, `guild_id`, `track_id`, `origin_track_id null`, `recording_id`, `source`, `playlist_id null`, `requested_by null`, `started_at`, `ended_at`, `played_ms`, `end_reason enum(finished, skipped, stopped, error)`, `skipped_by null`, `loop_index smallint`. Indexes `(guild_id, started_at desc)`, `(recording_id)`.

**play_listeners**: PK `(play_id, user_id)`, `exposure_ms int`, `completion real CHECK 0..1`.

**reactions**: PK `(play_id, user_id)`, `value smallint CHECK in (-1, 1)`, `reacted_at`.

**sessions_h**: copy of voice sessions for analytics (session_id PK, guild_id, started_at, ended_at, end_reason).

#### insights (derived, rebuildable from the event log)

**interest**: PK `(guild_id, user_id, recording_id)`, `score double precision`, `as_of timestamptz`. Index `(guild_id, recording_id) WHERE score > 0` for breadth.

**personal_interest**: PK `(user_id, recording_id)`, `score`, `as_of` — guild-independent signals (playlist saves/removes). Recommendations combine `interest + 0.5 × personal_interest` [PROPOSED weight].

**genre_interest**: PK `(guild_id, user_id, genre_id)`, `score`, `as_of`.

**recording_stats**: PK `(guild_id, recording_id)`, `breadth int`, `avg_completion real`, `sessions int`, `plays int`, `likes int`, `dislikes int`, `last_played_at`, `refreshed_at`.

**recording_genres_copy**: replicated read model from enrichment events: PK `(recording_id, genre_id)`, `weight`.

#### recommendations

**similarity**: PK `(guild_id, rec_a, rec_b)` with `rec_a < rec_b`, `score real`, `computed_at`. Only the top 20 neighbours per recording are kept.

#### enrichment

**genres**: `genre_id int PK`, `name text unique`, `parent_id int null FK` (Discogs genre → style).
**recording_genres**: PK `(recording_id, genre_id, source)`, `weight real`, `confidence real`, `source enum(musicbrainz, lastfm, audio_model)`.
**raw_tags**: `recording_id`, `source`, `tag`, `count` — unmapped tags kept for taxonomy review.
**enrichment_jobs**: `recording_id PK`, `status` (9.4), `attempts`, `next_attempt_at`, `last_error`.

#### privacy

**privacy_requests**: `request_id uuid PK`, `user_id`, `type enum(export, forget)`, `status enum(requested, in_progress, completed, escalated)`, `requested_at`, `completed_at`, `export_ref text null`.
**privacy_acks**: PK `(request_id, module)`, `status enum(pending, done, failed)`, `at`.

#### activity

See 8.4.

### 8.4 Event log design

```sql
CREATE TABLE activity.events (
  position     bigint GENERATED ALWAYS AS IDENTITY,
  tx_id        xid8        NOT NULL DEFAULT pg_current_xact_id(),
  recorded_at  timestamptz NOT NULL DEFAULT now(),
  event_id     uuid        NOT NULL,
  type         text        NOT NULL,
  version      smallint    NOT NULL,
  producer     text        NOT NULL,
  guild_id     bigint,
  user_id      bigint,
  occurred_at  timestamptz NOT NULL,
  correlation_id uuid,
  payload      jsonb       NOT NULL,
  PRIMARY KEY (recorded_at, position)
) PARTITION BY RANGE (recorded_at);          -- one partition per month, created ahead by a job
CREATE INDEX ON activity.events (tx_id, position);
CREATE INDEX ON activity.events (guild_id, occurred_at);

CREATE TABLE activity.subscriptions (
  name text, partition smallint, cursor_tx xid8 NOT NULL DEFAULT '0', cursor_pos bigint NOT NULL DEFAULT 0,
  lease_owner text, lease_until timestamptz, PRIMARY KEY (name, partition));
CREATE TABLE activity.inbox (subscription text, event_id uuid, applied_at timestamptz DEFAULT now(),
  PRIMARY KEY (subscription, event_id));
CREATE TABLE activity.dead_letters (subscription text, event_id uuid, error text, attempts int, at timestamptz,
  PRIMARY KEY (subscription, event_id));
```

**Why `tx_id` and not just the sequence.** Sequence values are assigned before commit, so a slower transaction can commit an earlier `position` after a faster one has committed a later one; a reader that only remembers "last position" would skip it forever. Readers therefore only see events from transactions older than the oldest still-running transaction, and order by `(tx_id, position)`:

```sql
SELECT * FROM activity.events
WHERE (tx_id, position) > ($cursor_tx, $cursor_pos)
  AND tx_id < pg_snapshot_xmin(pg_current_snapshot())
  AND ($partitions = 1 OR abs(hashint8(coalesce(guild_id, 0))) % $partitions = $partition)
ORDER BY tx_id, position
LIMIT 500;
```

![Figure 12 — Event backbone: publish, read, apply](d10_events.png)

**Delivery guarantees.**

- *Publishing:* events are inserted in the **same transaction** as the state change (transactional outbox) — no event without state, no state without event. When the database is unreachable, the bot appends to a local file outbox and replays in order (8.4 / 9.6).
- *Consumption:* at-least-once. Each handler runs in one transaction with its writes, an `inbox` insert (`ON CONFLICT DO NOTHING` → skip duplicate) and the cursor advance. Effectively exactly-once per subscription.
- *Ordering:* total order per subscription partition; partitioning by `guild_id` keeps each guild's events in order while letting several workers share a subscription.
- *Latency:* producers `NOTIFY events_new`; readers wake immediately, with a 1 s polling fallback.
- *Failures:* a handler that fails 8 times (exponential backoff, max 10 min) moves the event to `dead_letters` and continues; replay is a manual command.
- *Long transactions* hold back every reader (they pin the snapshot minimum), so the database sets `idle_in_transaction_session_timeout = 30s` and use cases keep transactions short (no network calls inside a transaction).
- *Retention:* events are kept (requirement "keep all logs"). Partitions older than 12 months are compressed and, when disk use passes 60%, exported to Parquet in object storage and detached [PROPOSED].

### 8.5 Consistency model

| Data | Consistency | Why acceptable |
|---|---|---|
| Live queue, now-playing (inside the actor) | Strong, single writer | One actor per guild |
| Queue / now-playing as seen by the dashboard | Eventual (≤ 1 s) | Read-only view |
| Playlists, settings | Strong (synchronous write, read-your-writes from primary) | User expects immediate confirmation |
| History, interest, stats | Eventual (p95 ≤ 30 s at S1) | Analytics |
| Similarity, recommendations | Eventual (nightly) | Changes slowly |
| Genres | Eventual (minutes–hours) | Enrichment is batch work |

### 8.6 Data lifecycle matrix

| Data | Created by | Changed by | Read by | Retention | Personal data | On forget-me |
|---|---|---|---|---|---|---|
| users | identity (activity, login) | identity | all (by ID) | while active | yes | tombstone, fields nulled |
| web_sessions | identity (login) | identity | web | 7 days idle | yes | deleted |
| guilds, settings | guilds | guilds | playback, web | until purge after leave + 90 days [DECIDE] | no | — |
| audit_entries | guilds | — | web | 1 year | actor ID | actor ID nulled |
| tracks, recordings, matches | catalog | catalog, enrichment (via API) | all | indefinite | no | — |
| queue_items | playback | playback | bot, web | until played/removed | added_by | rows removed |
| now_playing | playback | playback | web | while playing | no | — |
| playlists, items | library | library | bot, web | until deleted | yes | deleted |
| events | every producer | privacy scrub only | worker, rebuilds | indefinite (archived after 12 months) | user_id, names in payloads | user_id nulled, names scrubbed |
| plays, listeners, reactions | history | history (merge, scrub) | insights, web | indefinite | user IDs | user rows deleted, IDs nulled |
| interest, personal_interest, genre_interest | insights | insights | bot, web, reco | rebuildable | yes | deleted |
| recording_stats, similarity | insights, reco | jobs | bot, web | rebuildable | no (aggregates) | recomputed |
| genres, recording_genres, jobs | enrichment | enrichment | insights | indefinite | no | — |
| privacy_requests, acks | privacy | privacy | web | 2 years (proof of compliance) | user ID | kept as legal record |
