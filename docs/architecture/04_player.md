## 7. Media sources and the player

### 7.1 What is logically and legally possible per source

| Source | Search | Links | Audio stream | How | Feasibility / risk |
|---|---|---|---|---|---|
| YouTube / YouTube Music | ✔ | videos, playlists | ✔ | yt-dlp library; needs a JavaScript runtime (Deno) for YouTube since yt-dlp 2025.11.12 | Works today; breaks when YouTube changes — mitigated by frequent yt-dlp updates (17) |
| SoundCloud, Bandcamp, many others | partly | ✔ | ✔ | same yt-dlp provider (its extractors) | Works; per-site fragility |
| **Spotify** | ✔ (metadata) | tracks, albums, playlists | **✗** | Spotify Web API gives metadata (title, artists, duration, ISRC); audio is never available to third-party bots | **Metadata only**: each Spotify track is matched to a playable source (7.4). Development Mode now needs a Premium owner and is limited to five users, and several endpoints were removed in February 2026 — whether track/playlist lookups needed here still work must be confirmed [VERIFY] |
| Direct audio URLs / internet radio | — | ✔ | ✔ | FFmpeg probes the URL | Simple; must block private IP ranges (SSRF) |
| Apple Music, Deezer, Tidal | metadata via their APIs (varies) | ✔ | ✗ | same pattern as Spotify (metadata → match) | Possible later as metadata providers |
| Local files | — | — | ✔ | provider reading a mounted library | Possible; not needed now |
| Own YouTube extractor ("in-house yt-dlp") | — | — | — | re-implementing what yt-dlp does | **Not recommended**: continuous cat-and-mouse with YouTube; yt-dlp ships fixes within days and is maintained by many contributors |

**Recommendation.** "In-house" should mean an **in-house abstraction**, not an in-house extractor: yt-dlp is wrapped as one interchangeable provider, Spotify and others plug in as metadata providers, and the audio engine itself is swappable. If yt-dlp ever becomes unusable, a replacement provider is a new class, not a rewrite.

### 7.2 Provider strategy

![Figure 7 — Source providers (Strategy, Chain of Responsibility, Decorator, Facade)](d07_providers.png)

```python
class Capability(Flag):
    SEARCH = auto(); URL = auto(); COLLECTION = auto(); STREAM = auto(); METADATA_ONLY = auto()

class SourceProvider(Protocol):
    id: str                                   # "ytdlp", "spotify", "http"
    capabilities: Capability
    def can_handle(self, url: str) -> bool: ...
    async def search(self, query: str, limit: int) -> list[TrackCandidate]: ...
    async def resolve(self, url: str) -> ResolvedItem: ...        # a track or a collection
    async def stream(self, ref: ProviderRef) -> StreamDescriptor: ...   # only if STREAM

@dataclass(frozen=True)
class TrackCandidate:
    provider: str; external_id: str; title: str; artists: tuple[str, ...]
    duration_ms: int | None; isrc: str | None; url: str; thumbnail: str | None

@dataclass(frozen=True)
class StreamDescriptor:
    url: str; headers: Mapping[str, str]; codec: str | None   # "opus" allows pass-through
    expires_at: datetime | None; is_live: bool
```

- **ProviderRegistry** routes a URL to the first provider whose `can_handle` returns true (Chain of Responsibility; order: Spotify → yt-dlp → direct HTTP). Plain text queries go to the guild's configured search provider (`guild_settings.search_provider`, default `ytdlp`).
- **PlayableResolver** (Facade) is the only thing playback and library call. It returns playable `TrackRef`s: provider tracks with STREAM capability pass straight through; METADATA_ONLY tracks go through the MatchingStrategy.
- **Decorators** are stacked at the composition root without changing providers: `Metrics(CircuitBreaker(RateLimited(Caching(YtDlpProvider))))`.
  - Caching: search results 24 h, resolved metadata 30 days, stream descriptors until `expires_at − 5 min`, negative results 10 min.
  - RateLimited: token bucket per provider (yt-dlp resolves ≤ 2/s per host by default; Spotify per its limits).
  - CircuitBreaker: opens after 5 consecutive failures in 60 s; half-open probe after 30 s; while open, `/play` answers "source temporarily unavailable".
- **yt-dlp runs off the event loop** in a bounded process/thread pool (size from config: 4 at S1, 8–16 at S2), never blocking the Discord gateway.

### 7.3 Track identity across providers

- `catalog.tracks` holds one row per provider item, unique on `(provider, external_id)` — a YouTube video, a Spotify track, a direct URL.
- `catalog.recordings` holds the **canonical song**. Every track points to a recording. A new track first gets a provisional recording of its own; enrichment later identifies the real recording (MusicBrainz ID / ISRC) and catalog **merges** provisional recordings into it (`recording.merged`), which history, insights and recommendations apply by re-keying their rows.
- Interest, stats and similarity are keyed by **recording**, so "the same song" played from a Spotify link one day and a YouTube search the next counts as one song.

### 7.4 Matching metadata-only tracks to a playable source

1. **Cache:** `track_matches` already has a match for this Spotify track → use it.
2. **ISRC match:** search the default stream provider for the ISRC; accept if the top hit's duration is within ±3 s.
3. **Metadata score:** search `"{artist} - {title}"`, score each candidate:
   `score = 0.45·title_similarity + 0.30·artist_similarity + 0.20·duration_closeness + 0.05·official_channel_bonus`
   (similarities are normalised token-set ratios after removing tags like "official video", "lyrics"; duration_closeness = max(0, 1 − |Δs|/15)).
   Accept the best if `score ≥ 0.75`; otherwise reply with the top three as buttons for the user to pick.
4. Store the match with method and score; users can report a bad match (`/report-match`), which deletes it.

### 7.5 Playback engine

![Figure 8 — Playback internals (Actor, State, Command, Strategy, Observer)](d08_playback.png)

- **One actor per guild.** `GuildPlayer` owns an `asyncio.Queue` of `PlayerCommand`s and processes them one at a time. No locks, no races: `/play` while playing, skip while paused, button presses during a track change are all just ordered commands. (This is the structural fix for today's bugs P-05, P-07, P-12.)
- **State pattern.** Each `PlayerState` (Idle, Connecting, Ready, Buffering, Playing, Paused, Reconnecting, Disconnecting) implements `handle(command)`; illegal commands get a friendly answer instead of an exception. State diagram in 9.1.
- **QueuePolicy strategy:** RepeatOff, RepeatOne, RepeatQueue, plus a Shuffle decorator. **ControlPolicy strategy:** AnyoneInChannel (default), DjRole (DJ role or the requester may skip/remove others' songs), VoteSkip (configurable %, default 50% of listeners).
- **AudioEngine strategy (Bridge between player logic and audio transport):**
  - `LocalFfmpegEngine` (now): discord.py voice client; `FFmpegOpusAudio.from_probe` so Opus sources (most YouTube audio) are **passed through without re-encoding**; PCM path only when volume control or a non-Opus source requires it.
  - `RemoteAudioNodeEngine` (later): the bot keeps the gateway and sends voice-server updates and play commands to a separate audio node over WebSocket (Lavalink-compatible protocol or an own node). This is the seam for moving heavy audio work to another host without touching player logic.
- **Prefetch:** when a track starts, the next queue item's stream descriptor is resolved in the background, so skips start in well under 2 s.
- **ExposureTracker (Observer)** subscribes to voice-state updates for the bot's channel and keeps per-listener intervals (deafened time excluded); totals go into `play.ended`.
- **Degraded mode (database unreachable):** the actor keeps the in-memory queue and continues the current session; events go to the local file outbox; commands that need persistence (new `/play`, playlist edits) answer "temporarily unavailable, current music continues". On recovery the outbox replays and the queue is re-persisted.
- **Settings freshness:** `guilds.get_settings()` caches per guild with a version; the bot also `LISTEN`s on a `settings_changed` notification channel, so dashboard changes apply within a second.
