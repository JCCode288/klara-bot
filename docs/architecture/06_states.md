## 9. State flows per data

Every stateful entity has an explicit state machine. Transitions are implemented in the domain layer (illegal transitions raise a domain error and are covered by tests); where a transition produces an event, the event name is shown after "/".

### 9.1 Guild player and voice session (playback)

![Figure 13 — Guild player state machine](s01_player.png)

| State | Meaning | Allowed commands | Exits |
|---|---|---|---|
| Idle | Not in voice | Play, Join | Connecting |
| Connecting | Joining the caller's channel | (queued) | Ready / Idle on failure (reply with reason) |
| Ready | Connected, nothing playing | Play, Leave, queue edits | Buffering, Disconnecting (idle timeout, empty channel) |
| Buffering | Resolving/opening the stream of the head item | Skip, Stop, queue edits | Playing; next item if unavailable |
| Playing | Audio flowing | all | Paused, Buffering, Ready, Reconnecting, Disconnecting |
| Paused | Audio held | Resume, Skip, Stop, Leave | Playing, Buffering, Disconnecting |
| Reconnecting | Voice connection dropped | (queued) | Playing (resume position best-effort) / Disconnecting |
| Disconnecting | Leaving, closing session | — | Idle `/ session.ended` |

Invariants: at most one voice session per guild; a session is open exactly between Ready and Idle; `now_playing` row exists only in Playing/Paused.

### 9.2 Play and listener exposure (playback → history)

![Figure 14 — Play lifecycle and per-listener exposure](s02_play_exposure.png)

- `played_ms` counts only Running time. `end_reason` is set exactly once.
- Exposure intervals open on join/undeafen and close on leave/deafen/play end; a listener present for < 1 s is ignored.
- RepeatOne/RepeatQueue increments `loop_index`; insights credit only `loop_index = 0` within a session.

### 9.3 Queue item (playback)

![Figure 15 — Queue item state machine](s03_queue_item.png)

| State | Notes |
|---|---|
| Queued | Has a stable `item_id`; positions are contiguous per guild |
| Prefetched | Only the next item; holds a stream descriptor reference |
| Playing | Exactly one per guild; linked to a `play_id` |
| Done / Removed / Cleared / SkippedUnavailable | Row deleted from `queue_items`; the event log keeps the history |
| Requeued (RepeatQueue) | A **new** item at the tail (new `item_id`) |

### 9.4 Track availability and recording enrichment (catalog, enrichment)

![Figure 16 — Track availability and enrichment state machines](s04_track.png)

| Machine | Key rules |
|---|---|
| Track availability | Degraded after 2 failures within 24 h; Unavailable after 5 or on a definitive error (removed, private, region-blocked); weekly recheck of Unavailable tracks that are in a playlist; changes publish `track.availability_changed` |
| Enrichment job | Retries with exponential backoff (1 h, 6 h, 24 h, 7 d); Stale when the genre mapping table version changes; Identified → catalog `link_recording` / `merge_recordings` |
| Recording | provisional → identified → (possibly) merged into another; merged recordings are never deleted (old events still refer to them) |

### 9.5 Stream descriptor cache (catalog)

![Figure 17 — Stream descriptor cache](s05_stream_cache.png)

Descriptors are refreshed 5 minutes before `expires_at`; a 403 when opening the stream evicts and re-resolves once before reporting a playback failure.

### 9.6 Event (activity)

![Figure 18 — Event delivery state machine](s06_event.png)

| State | Where | Guarantee |
|---|---|---|
| Created | producer memory | — |
| Persisted | `activity.events` | committed with the state change |
| Buffered | bot file outbox (`/var/lib/klara/outbox`, fsync per write) | survives process restart; replayed in order |
| Visible | readable once `tx_id < snapshot xmin` | no gaps |
| Applied | per subscription (inbox row + cursor) | exactly-once effect |
| Retrying / DeadLettered | per subscription | backoff, then parked for manual replay |
| Archived | detached partition / Parquet | still replayable for rebuilds |

### 9.7 User tracking and the forget-me saga (identity, privacy)

![Figure 19 — User privacy state and forget-me saga](s07_user_privacy.png)

Saga steps: privacy writes `privacy_requests(status=in_progress)` + one `privacy_acks` row per module with personal data, publishes `privacy.forget_requested`; each module erases its data in one transaction and publishes `privacy.erased`; privacy marks the request completed when all acks are `done`; after 24 h without completion it escalates (operator alert) and re-publishes. Opted-out users keep using the bot; their events are recorded with `user_id = NULL`.

### 9.8 Dashboard login and session (identity)

![Figure 20 — Login and web session](s08_web_session.png)

The OAuth `state` and PKCE verifier live in a signed, 10-minute, HttpOnly cookie, so no server state is needed before the callback. Sessions slide on each request and expire after 7 idle days; forget-me revokes all sessions.

### 9.9 Guild lifecycle (guilds)

![Figure 21 — Guild lifecycle](s09_guild.png)

Settings changes increment `version` (optimistic locking: a stale dashboard form gets "settings changed meanwhile, reload"). After the bot is removed, personal data tied to the guild is purged after the retention period; anonymous aggregates may be kept.

### 9.10 Playlist and playlist item (library)

![Figure 22 — Playlist and item lifecycle](s10_playlist.png)

`/playlist play` **copies** the items into the queue (snapshot): later edits never alter what is already queued. Items whose track becomes unavailable are flagged, not deleted, so the owner decides.

### 9.11 Derived data (insights, recommendations)

![Figure 23 — Interest scores and derived tables](s11_derived.png)

Interest decays lazily: the stored score is decayed to "now" whenever it is read or updated (`score·0.5^(Δt/30 days)`). Rebuilds replay the event log into a shadow table and swap atomically. Stats/similarity tables are recomputed into a new table and swapped; on failure the previous version stays.

### 9.12 Job lease (worker runtime)

![Figure 24 — Job and subscription lease](s12_lease.png)

Leases (60 s, renewed every 20 s) make scheduled jobs and subscription partitions single-owner across worker replicas; an expired lease is taken over by another worker.
