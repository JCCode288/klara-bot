"""Diagrams-as-code for the Klara architecture document. Run: python3 gen.py (needs Graphviz)."""
import subprocess, os
NODE = 'node [fontname="DejaVu Sans", fontsize=10, shape=box, style="rounded,filled", fillcolor="#F4F6FA", color="#5B6B8C"];'
EDGE = 'edge [fontname="DejaVu Sans", fontsize=9, color="#4A5568"];'
def g(name, body, rankdir="LR", extra=""):
    src = (f'digraph G {{ graph [fontname="DejaVu Sans", fontsize=10, rankdir={rankdir}, '
           f'nodesep=0.35, ranksep=0.45, pad=0.2{extra}]; {NODE} {EDGE}\n{body}\n}}')
    open(f"{name}.dot", "w").write(src)
    r = subprocess.run(["dot", "-Tpng", "-Gdpi=170", f"{name}.dot", "-o", f"{name}.png"], capture_output=True, text=True)
    if r.returncode: print(name, r.stderr)

# D1 context
g("d01_context", r'''
users [label="Server members\n(Discord client)", fillcolor="#FFF7E6"];
admins [label="Server admins", fillcolor="#FFF7E6"];
visitors [label="Visitors /\nDiscord reviewers", fillcolor="#FFF7E6"];
subgraph cluster_k { label="Klara (one codebase, roles: bot · web · worker)"; style="rounded"; color="#2B6CB0";
  bot [label="bot role\n(Discord gateway + voice)", fillcolor="#E6F0FF"];
  web [label="web role\n(landing · dashboard · API)", fillcolor="#E6F0FF"];
  worker [label="worker role\n(events · enrichment · jobs)", fillcolor="#E6F0FF"];
  pg [label="PostgreSQL 18\n(one schema per module)", shape=cylinder, fillcolor="#EDF7ED"]; }
discord [label="Discord\nGateway · Voice · REST · OAuth2", fillcolor="#F0EAFE"];
cf [label="Cloudflare\nTunnel + CDN", fillcolor="#F0EAFE"];
yt [label="Media sources\nYouTube etc. (via yt-dlp)", fillcolor="#F0EAFE"];
sp [label="Spotify Web API\n(metadata only)", fillcolor="#F0EAFE"];
meta [label="MusicBrainz · Last.fm\nAcoustID", fillcolor="#F0EAFE"];
users -> discord; admins -> cf; visitors -> cf;
discord -> bot [dir=both, label="events, voice"];
cf -> web [label="HTTPS (tunnel)"]; web -> discord [label="OAuth2 login"];
bot -> yt [label="resolve + stream"]; bot -> sp [label="link metadata"];
worker -> meta [label="identify, genres"]; worker -> yt [label="audio clip"];
bot -> pg; web -> pg; worker -> pg;''')

# D2 O'Reilly-style logical component diagram (domain-partitioned)
g("d02_components", r'''
node [shape=box, style="filled", fillcolor="#FFFFFF", color="#1A202C", penwidth=1.2];
subgraph cluster_listen { label="Listening domain"; style="filled"; fillcolor="#EEF3FB"; color="#2B6CB0";
  pb [label="Playback\n(queue, player, sessions)"]; ct [label="Catalog\n(tracks, sources)"]; lib [label="Library\n(playlists)"]; }
subgraph cluster_insight { label="Insight domain"; style="filled"; fillcolor="#EEF7EE"; color="#2F855A";
  hi [label="History\n(plays, listeners)"]; ins [label="Insights\n(interest, stats)"]; rc [label="Recommendations"]; en [label="Enrichment\n(recordings, genres)"]; }
subgraph cluster_admin { label="Community & trust domain"; style="filled"; fillcolor="#FBF3EA"; color="#B7791F";
  gd [label="Guilds\n(settings, audit)"]; id [label="Identity\n(users, login, access)"]; pv [label="Privacy\n(opt-out, export, forget)"]; }
subgraph cluster_plat { label="Platform"; style="filled"; fillcolor="#F2F2F2"; color="#4A5568";
  act [label="Activity\n(event log, subscriptions)"]; sk [label="Shared kernel\n(config, ids, clock, errors)"]; }
pb -> ct; pb -> gd; lib -> ct; en -> ct; rc -> ins; rc -> ct;
pb -> act [style=dashed]; lib -> act [style=dashed]; gd -> act [style=dashed]; ct -> act [style=dashed]; pv -> act [style=dashed];
act -> hi [style=dashed]; act -> ins [style=dashed]; act -> en [style=dashed]; act -> pv [style=dashed];''', rankdir="LR")

# D3 module dependency graph incl. adapters
g("d03_modules", r'''
node [width=1.2];
subgraph cluster_l3 { label="downstream (sync deps)"; style="rounded,dashed"; color="#718096";
  playback [fillcolor="#E6F0FF"]; library [fillcolor="#E6F0FF"]; recommendations [fillcolor="#E6F0FF"]; enrichment [fillcolor="#E6F0FF"]; }
subgraph cluster_l2 { label="upstream (no sync deps)"; style="rounded,dashed"; color="#718096";
  catalog [fillcolor="#E6F0FF"]; guilds [fillcolor="#E6F0FF"]; insights [fillcolor="#E6F0FF"]; identity [fillcolor="#E6F0FF"]; }
subgraph cluster_l1 { label="event-driven only"; style="rounded,dashed"; color="#718096";
  history [fillcolor="#E6F0FF"]; privacy [fillcolor="#E6F0FF"]; }
activity [label="activity\n(event log)", fillcolor="#EDF7ED"];
platform [label="platform (shared kernel)\nconfig · ids · clock · errors · ports", fillcolor="#EDF7ED"];
playback -> catalog [label="resolve"]; playback -> guilds [label="settings"]; library -> catalog [label="validate"];
enrichment -> catalog [label="link recording"]; recommendations -> insights [label="interest"]; recommendations -> catalog [label="titles"];
catalog -> activity [style=invis]; guilds -> activity [style=invis]; insights -> activity [style=invis]; identity -> activity [style=invis];
history -> activity [style=invis]; privacy -> activity [style=invis];
activity -> platform [style=invis];
''', rankdir="TB")

g("d03b_event_flows", r'''
node [width=1.4];
pub [label="publishers", shape=plaintext, style=""]; act [label="activity\n(event log)", fillcolor="#EDF7ED", shape=cylinder];
playback [fillcolor="#E6F0FF"]; library [fillcolor="#E6F0FF"]; guilds [fillcolor="#E6F0FF"]; identity [fillcolor="#E6F0FF"];
catalog [fillcolor="#E6F0FF"]; enrichment_p [label="enrichment", fillcolor="#E6F0FF"]; privacy_p [label="privacy", fillcolor="#E6F0FF"];
history [fillcolor="#FFF7E6"]; insights [fillcolor="#FFF7E6"]; enrichment_c [label="enrichment", fillcolor="#FFF7E6"];
privacy_c [label="privacy (saga)", fillcolor="#FFF7E6"]; playback_c [label="playback\n(settings cache)", fillcolor="#FFF7E6"]; allmods [label="every module\nholding personal data", fillcolor="#FFF7E6"];
playback -> act [label="session.*, play.*, queue.*, reaction.*, command.used"];
library -> act [label="playlist.*"]; guilds -> act [label="guild.*, settings.changed"]; identity -> act [label="user.seen, user.opted_out"];
catalog -> act [label="track.discovered, track.availability_changed"]; enrichment_p -> act [label="recording.genres_updated"];
privacy_p -> act [label="privacy.forget_requested"];
act -> history [label="session.*, play.*, reaction.*"]; act -> insights [label="play.*, reaction.*, playlist.*, genres_updated"];
act -> enrichment_c [label="track.discovered"]; act -> playback_c [label="settings.changed"];
act -> allmods [label="forget_requested"]; act -> privacy_c [label="privacy.erased (acks)"];
''', rankdir="LR")

# D4 architecture quanta (now vs target)
g("d04_quanta", r'''
subgraph cluster_now { label="Today: ONE architecture quantum (shared database couples all roles)"; style=rounded; color="#C53030";
  n1 [label="bot", fillcolor="#E6F0FF"]; n2 [label="web", fillcolor="#E6F0FF"]; n3 [label="worker", fillcolor="#E6F0FF"];
  ndb [label="PostgreSQL\n(11 schemas)", shape=cylinder, fillcolor="#EDF7ED"]; n1 -> ndb; n2 -> ndb; n3 -> ndb; }
subgraph cluster_t { label="Target when needed: independent quanta (own data + async events)"; style=rounded; color="#2F855A";
  q1 [label="Listening quantum\nplayback · catalog · library · guilds · identity", fillcolor="#E6F0FF"];
  q2 [label="Insight quantum\nhistory · insights · recommendations", fillcolor="#E6F0FF"];
  q3 [label="Enrichment quantum", fillcolor="#E6F0FF"];
  q4 [label="Audio-node quantum\n(AudioEngine)", fillcolor="#E6F0FF"];
  br [label="event broker\n(replaces activity log)", fillcolor="#F0EAFE"];
  q1 -> br [label="events"]; br -> q2; br -> q3; q3 -> br; q1 -> q4 [label="voice control (WS)"]; }''', rankdir="TB")

# D5 module internals
g("d05_module_internal", r'''
subgraph cluster_m { label="One module (e.g. library) — ports & adapters"; style="rounded"; color="#2B6CB0";
  api [label="api.py — Facade\ncommands + queries (DTOs only)", fillcolor="#FFF7E6"];
  ev [label="events.py — published\nintegration events (versioned)", fillcolor="#FFF7E6"];
  subs [label="subscriptions.py\nhandlers for consumed events", fillcolor="#FFF7E6"];
  app [label="application/\nuse cases (one class each)", fillcolor="#E6F0FF"];
  dom [label="domain/\nentities · value objects · rules", fillcolor="#E6F0FF"];
  ports [label="application/ports.py\nRepository · UoW · gateways", fillcolor="#E6F0FF"];
  infra [label="infrastructure/\nPostgres repos (own schema) · clients", fillcolor="#EDF7ED"]; }
other [label="Other modules /\nadapters", fillcolor="#F0EAFE"]; bus [label="EventBus\n(platform port)", fillcolor="#F0EAFE"];
other -> api [label="sync calls"]; bus -> subs [label="deliver"];
api -> app; subs -> app; app -> dom; app -> ports; infra -> ports [style=dashed, label="implements"];
app -> ev [label="emits"]; ev -> bus [label="publish (same tx)"];''', rankdir="TB")

# D6 deployment mapping
g("d06_deployment", r'''
subgraph cluster_bot { label="container: bot  (host network)"; style=rounded; color="#2B6CB0";
  b1 [label="discord_adapter · playback (+ AudioEngine)\ncatalog (resolver pool) · library · guilds\nidentity · insights(read) · recommendations(read) · privacy(api)", fillcolor="#E6F0FF"]; }
subgraph cluster_web { label="container: web  (overlay)"; style=rounded; color="#2B6CB0";
  w1 [label="web_adapter · identity · guilds · library\ninsights(read) · recommendations(read) · privacy · playback(read)", fillcolor="#E6F0FF"]; }
subgraph cluster_wrk { label="container: worker  (overlay)"; style=rounded; color="#2B6CB0";
  k1 [label="worker_runtime · history · insights\nrecommendations(jobs) · enrichment · privacy(saga)", fillcolor="#E6F0FF"]; }
pg [label="postgres (one schema per module)", shape=cylinder, fillcolor="#EDF7ED"]; cf [label="cloudflared", fillcolor="#F0EAFE"];
b1 -> pg [label="unix socket"]; w1 -> pg; k1 -> pg; cf -> w1 [label="http :8080"];''', rankdir="LR")

# D7 providers (strategy)
g("d07_providers", r'''
node [shape=record, style="filled", fillcolor="#F4F6FA"];
res [label="PlayableResolver «Facade»|resolve(query or url) → [TrackRef]\lmetadata-only items → MatchingStrategy\l", fillcolor="#FFF7E6"];
reg [label="ProviderRegistry|route(url) — Chain of Responsibility\ldefault_search(guild) — guild setting\l"];
iface [label="«Protocol» SourceProvider|id · capabilities\l|can_handle(url)\lsearch(q, limit)\lresolve(url)\lstream(ref)   [STREAM only]\l", fillcolor="#E6F0FF"];
yt [label="YtDlpProvider|YouTube, YT Music, SoundCloud, Bandcamp…\lcaps: SEARCH URL COLLECTION STREAM\l"];
sp [label="SpotifyProvider|track / album / playlist links\lcaps: URL COLLECTION METADATA_ONLY\l"];
http [label="DirectHttpProvider|audio files, internet radio\lcaps: URL STREAM\l"];
fut [label="Future|LocalLibrary · Deezer(meta) · AudioNode sources\l"];
match [label="«Strategy» MatchingStrategy|IsrcMatch → MetadataScoreMatch\l", fillcolor="#E6F0FF"];
deco [label="Decorators|Caching · RateLimited · CircuitBreaker · Metrics\l", fillcolor="#EDF7ED"];
res -> reg; res -> match; reg -> iface [label="1..*"]; match -> iface [label="search on a\nSTREAM provider"];
iface -> {yt sp http fut deco} [dir=back, arrowtail=empty, style=dashed];''', rankdir="LR")

# D8 playback internals
g("d08_playback", r'''
node [shape=record, style="filled", fillcolor="#F4F6FA"];
mgr [label="PlayerManager|one actor per guild on this shard\l"];
actor [label="GuildPlayer «Actor»|inbox: asyncio.Queue[PlayerCommand]\lstate: PlayerState «State»\l", fillcolor="#FFF7E6"];
cmd [label="«Command» PlayerCommand|Play Skip Pause Resume Stop Remove Move\lSetRepeat Leave · TrackEnded VoiceDropped\l"];
qp [label="«Strategy» QueuePolicy|RepeatOff · RepeatOne · RepeatQueue (+Shuffle)\l", fillcolor="#E6F0FF"];
sk [label="«Strategy» ControlPolicy|AnyoneInChannel · DjRole · VoteSkip\l", fillcolor="#E6F0FF"];
eng [label="«Strategy / Bridge» AudioEngine|connect play pause resume stop position disconnect\l", fillcolor="#E6F0FF"];
loc [label="LocalFfmpegEngine|discord.py voice · FFmpegOpusAudio.from_probe\l(opus copy; PCM fallback)\l"];
rem [label="RemoteAudioNodeEngine (future)|Lavalink-compatible node over WebSocket\l"];
exp [label="ExposureTracker «Observer»|voice-state updates → listener intervals\l"];
pub [label="PlaybackEventPublisher|EventBus (DB) or file outbox\l", fillcolor="#EDF7ED"];
mgr -> actor [label="1..*"]; cmd -> actor; actor -> {qp sk eng exp pub};
eng -> {loc rem} [dir=back, arrowtail=empty, style=dashed];''', rankdir="LR")

# D9 ERD split by domain (TB, cards)
ERD_NODE = 'node [shape=record, style="filled", fillcolor="#FFFFFF", fontsize=9];'
def cl(name, body): return 'subgraph cluster_%s { label="schema: %s"; color="#2B6CB0"; style=rounded; %s }' % (name, name, body)
g("d09a_erd_listening", ERD_NODE + cl("catalog", '''
 recordings [label="{recordings|PK recording_id\lstatus · merged_into\lmb_recording_id · isrc\lartist · title · duration_ms\l}"];
 tracks [label="{tracks|PK track_id\lUQ (provider, external_id)\ltitle · artist_text · duration_ms\lisrc · recording_id · playable\lavailability · failure_count\l}"];
 matches [label="{track_matches|PK source_track_id\lplayable_track_id · method · score\l}"];''') + cl("playback", '''
 queue [label="{queue_items|PK item_id\lguild_id · position (UQ per guild)\ltrack_id · origin_track_id\ladded_by · source · playlist_id\l}"];
 np [label="{now_playing|PK guild_id\lplay_id · track_id · state\lstarted_at · owner_instance\l}"];
 vs [label="{voice_sessions|PK session_id\lguild_id · channel_id\lstarted · ended · end_reason\l}"];''') + cl("library", '''
 pl [label="{playlists|PK playlist_id\lowner_id · name (UQ per owner)\lvisibility · created · updated\l}"];
 pli [label="{playlist_items|PK (playlist_id, track_id)\lposition (UQ per playlist)\ladded_at\l}"];''') + '''
recordings -> tracks [label="1:N"]; tracks -> matches [label="1:0..1"]; pl -> pli [label="1:N"];
queue -> tracks [style=dashed, color="#A0AEC0", label="by id"]; pli -> tracks [style=dashed, color="#A0AEC0", label="by id"];
np -> tracks [style=dashed, color="#A0AEC0"];''', rankdir="TB")
g("d09b_erd_insight", ERD_NODE + cl("history", '''
 plays [label="{plays|PK play_id\lsession_id · guild_id\ltrack_id · recording_id · source\lrequested_by · started · ended\lplayed_ms · end_reason\lskipped_by · loop_index\l}"];
 pls [label="{play_listeners|PK (play_id, user_id)\lexposure_ms · completion\l}"];
 rx [label="{reactions|PK (play_id, user_id)\lvalue · at\l}"];''') + cl("insights", '''
 interest [label="{interest|PK (guild_id, user_id, recording_id)\lscore · as_of\l}"];
 gi [label="{genre_interest|PK (guild_id, user_id, genre_id)\lscore · as_of\l}"];
 rs [label="{recording_stats|PK (guild_id, recording_id)\lbreadth · avg_completion\lsessions · plays · likes · dislikes\l}"];
 pi [label="{personal_interest|PK (user_id, recording_id)\lscore · as_of\l}"];
 rgc [label="{recording_genres_copy|PK (recording_id, genre_id)\lweight\l}"];''') + cl("recommendations", '''
 sim [label="{similarity|PK (guild_id, rec_a, rec_b)\lscore · computed_at\l}"];''') + cl("enrichment", '''
 genres [label="{genres|PK genre_id\lname · parent_id\l}"];
 rg [label="{recording_genres|PK (recording_id, genre_id, source)\lweight · confidence\l}"];
 jobs [label="{enrichment_jobs|PK recording_id\lstatus · attempts\lnext_attempt_at\l}"];''') + '''
plays -> pls [label="1:N"]; plays -> rx [label="1:N"]; genres -> rg [label="1:N"]; genres -> genres [label="parent"];
gi -> genres [style=dashed, color="#A0AEC0", label="by id"]; rg -> rgc [style=dashed, color="#2F855A", label="replicated via events"];''', rankdir="TB")
g("d09c_erd_trust", ERD_NODE + cl("identity", '''
 users [label="{users|PK user_id\lusername · global_name\lavatar_hash · tracking\lfirst_seen · last_seen · deleted_at\l}"];
 ws [label="{web_sessions|PK session_hash\luser_id · guild_access jsonb\lcreated · expires · last_seen\l}"];''') + cl("guilds", '''
 guilds [label="{guilds|PK guild_id\lname · icon · status\ljoined_at · left_at\l}"];
 settings [label="{guild_settings|PK guild_id\lrepeat_mode · control_policy\ldj_role_id · idle_timeout_s\lstats_visibility · search_provider\lversion\l}"];
 audit [label="{audit_entries|PK audit_id\lguild_id · actor_id · action\lbefore · after · at\l}"];''') + cl("privacy", '''
 preq [label="{privacy_requests|PK request_id\luser_id · type · status\lrequested_at · completed_at\l}"];
 packs [label="{privacy_acks|PK (request_id, module)\lstatus · at\l}"];''') + cl("activity", '''
 events [label="{events (monthly partitions)|PK (recorded_at, position)\ltx_id xid8 · event_id\ltype · version\lguild_id · user_id\loccurred_at · payload jsonb\l}"];
 subs [label="{subscriptions|PK (name, partition)\lcursor_tx · cursor_pos\llease_owner · lease_until\l}"];
 inbox [label="{inbox|PK (subscription, event_id)\lapplied_at\l}"];
 dlq [label="{dead_letters|PK (subscription, event_id)\lerror · attempts · at\l}"];''') + '''
users -> ws [label="1:N"]; guilds -> settings [label="1:1"]; guilds -> audit [label="1:N"]; preq -> packs [label="1:N"];
subs -> inbox [label="1:N"]; subs -> dlq [label="1:N"];''', rankdir="TB")

# D10 event backbone
g("d10_events", r'''
p1 [label="module use case\n(state change)", fillcolor="#E6F0FF"];
tx [label="one DB transaction:\nmodule tables + activity.events", fillcolor="#EDF7ED"];
fo [label="local file outbox\n(bot, DB unreachable)", fillcolor="#FFF7E6"];
ev [label="activity.events\n(tx_id xid8, position)", shape=cylinder, fillcolor="#EDF7ED"];
n [label="NOTIFY events_new", fillcolor="#F0EAFE"];
rd [label="subscription reader\ntx_id < pg_snapshot_xmin(current)\n(tx_id, position) > cursor", fillcolor="#E6F0FF"];
h [label="handler + inbox dedupe\n(same tx as its writes)", fillcolor="#E6F0FF"];
c [label="advance cursor\n(same tx)", fillcolor="#EDF7ED"]; d [label="dead_letters", fillcolor="#FDE8E8"];
p1 -> tx -> ev; p1 -> fo [style=dashed, label="DB down"]; fo -> ev [style=dashed, label="ordered replay"];
ev -> n -> rd [label="wake; 1 s poll fallback"]; rd -> h -> c; h -> d [style=dashed, label="N failures"];''', rankdir="TB")

def sm(name, body, rankdir="LR"):
    g(name, 'node [shape=box, style="rounded,filled", fillcolor="#F4F6FA"];\nstart [shape=circle, label="", width=0.18, fillcolor="#2D3748"];\n' + body, rankdir=rankdir)

sm("s01_player", r'''start -> Idle; Idle -> Connecting [label="Play (caller in voice)"];
Connecting -> Ready [label="connected / session.started"]; Connecting -> Idle [label="failed"];
Ready -> Buffering [label="queue not empty"]; Buffering -> Playing [label="stream ready / play.started"];
Buffering -> Buffering [label="unavailable → next item"]; Playing -> Paused [label="Pause"]; Paused -> Playing [label="Resume"];
Playing -> Buffering [label="TrackEnded / Skip / play.ended"]; Paused -> Buffering [label="Skip"];
Playing -> Ready [label="queue empty"]; Ready -> Disconnecting [label="idle timeout / empty channel / Leave"];
Playing -> Disconnecting [label="Stop + Leave"]; Playing -> Reconnecting [label="VoiceDropped"];
Reconnecting -> Playing [label="resumed"]; Reconnecting -> Disconnecting [label="gave up"];
Disconnecting -> Idle [label="session.ended"];''', rankdir="TB")
sm("s02_play_exposure", r'''start -> Running [label="play.started"]; Running -> PausedP [label="pause"]; PausedP -> Running [label="resume"];
Running -> Ended [label="finished | skipped(by) | stopped | error"]; PausedP -> Ended [label="skip / stop"];
Ended -> Projected [label="worker applies play.ended"];
subgraph cluster_x { label="per listener (ExposureTracker)"; style=rounded; color="#718096";
 start2 [shape=circle, label="", width=0.18, fillcolor="#2D3748"]; start2 -> Absent;
 Absent -> Listening [label="joins / undeafens"]; Listening -> Deafened [label="deafens"];
 Deafened -> Listening [label="undeafens"]; Listening -> Absent [label="leaves"]; Deafened -> Absent [label="leaves"]; }''', rankdir="TB")
sm("s03_queue_item", r'''start -> Queued [label="enqueue"]; Queued -> Queued [label="move"];
Queued -> Removed [label="remove (policy)"]; Queued -> Cleared [label="stop / clear"];
Queued -> Prefetched [label="next in line: stream resolved"]; Prefetched -> Queued [label="stream expired"];
Prefetched -> Playing [label="becomes current (Play)"]; Queued -> SkippedUnavailable [label="resolve failed"];
Playing -> Done [label="play ended"]; Done -> Requeued [label="RepeatQueue"]; Done -> Playing [label="RepeatOne"];''', rankdir="TB")
sm("s04_track", r'''start -> Discovered [label="first resolve / track.discovered"];
Discovered -> Available [label="stream ok"]; Available -> Degraded [label="transient errors"];
Degraded -> Available [label="ok again"]; Degraded -> Unavailable [label="N failures / removed / blocked"];
Unavailable -> Available [label="weekly recheck ok"];
subgraph cluster_e { label="enrichment (per recording)"; style=rounded; color="#718096";
 s2 [shape=circle, label="", width=0.18, fillcolor="#2D3748"]; s2 -> Pending;
 Pending -> Identifying; Identifying -> Identified [label="metadata / fingerprint"]; Identifying -> Unidentified [label="no match"];
 Identified -> Tagging; Unidentified -> AudioModel; Tagging -> Tagged [label="MB / Last.fm"]; Tagging -> AudioModel [label="no tags"];
 AudioModel -> AudioOnly [label="ok"]; AudioModel -> Failed [label="error"]; Failed -> Pending [label="backoff"];
 Tagged -> Stale [label="mapping changed"]; AudioOnly -> Stale; Stale -> Pending; }''', rankdir="TB")
sm("s05_stream_cache", r'''start -> Absent; Absent -> Resolving [label="play / prefetch"];
Resolving -> Cached [label="ok (expires_at)"]; Resolving -> NegativeCached [label="error (short TTL)"];
Cached -> Expired [label="now ≥ expires_at − margin"]; Expired -> Resolving [label="needed"];
NegativeCached -> Absent [label="TTL elapsed"]; Cached -> Absent [label="403 on play → evict"];''', rankdir="TB")
sm("s06_event", r'''start -> Created [label="use case emits"]; Created -> Persisted [label="committed with state change"];
Created -> Buffered [label="DB unreachable (file outbox)"]; Buffered -> Persisted [label="ordered replay"];
Persisted -> Visible [label="tx_id < snapshot xmin"]; Visible -> Applied [label="handler ok + inbox + cursor"];
Visible -> Retrying [label="error"]; Retrying -> Applied [label="ok"]; Retrying -> DeadLettered [label="N attempts"];
DeadLettered -> Visible [label="manual replay"]; Applied -> Archived [label="partition archived"];''', rankdir="TB")
sm("s07_user_privacy", r'''start -> Seen [label="first activity / login"]; Seen -> OptedOut [label="opt-out"]; OptedOut -> Seen [label="opt in"];
Seen -> ForgetRequested [label="forget me"]; OptedOut -> ForgetRequested;
ForgetRequested -> Erasing [label="saga fans out"]; Erasing -> Erasing [label="module ack"];
Erasing -> Erased [label="all acked (tombstone)"]; Erasing -> Escalated [label="timeout"]; Escalated -> Erasing [label="retry"];''', rankdir="TB")
sm("s08_web_session", r'''start -> LoginStarted [label="/auth/login: state + PKCE cookie"];
LoginStarted -> Rejected [label="state mismatch / denied"]; LoginStarted -> Active [label="/auth/callback ok"];
Active -> Active [label="request (sliding expiry)"]; Active -> Refreshing [label="refresh servers"]; Refreshing -> Active;
Active -> LoggedOut [label="logout"]; Active -> Expired [label="7 days idle"]; Active -> Revoked [label="forget / admin"];''')
sm("s09_guild", r'''start -> Active [label="guild.joined"]; Active -> Active [label="settings.changed (version+1, audit)"];
Active -> Left [label="guild.left"]; Left -> Active [label="re-invited"];
Left -> Purged [label="retention elapsed: personal data removed"];''')
sm("s10_playlist", r'''start -> Active [label="first save / create"];
Active -> Active [label="add · remove · move · rename"]; Active -> Snapshotted [label="/playlist play (copied to queue)"];
Snapshotted -> Active; Active -> Deleted [label="delete / forget"];
subgraph cluster_i { label="playlist item"; style=rounded; color="#718096";
 s3 [shape=circle, label="", width=0.18, fillcolor="#2D3748"]; s3 -> Added;
 Added -> Added [label="move"]; Added -> Flagged [label="track unavailable"]; Flagged -> Added [label="available"];
 Added -> RemovedI [label="remove"]; Flagged -> RemovedI; }''')
sm("s11_derived", r'''start -> Absent; Absent -> Scored [label="first signal"]; Scored -> Scored [label="signal: decay then add"];
Scored -> Recomputed [label="rebuild (weights changed)"]; Recomputed -> Scored; Scored -> Erased [label="forget"];
subgraph cluster_s { label="stats / similarity tables"; style=rounded; color="#718096";
 s4 [shape=circle, label="", width=0.18, fillcolor="#2D3748"]; s4 -> Stale;
 Stale -> Computing [label="schedule"]; Computing -> Fresh [label="swap in"]; Computing -> Stale [label="failed: keep old"];
 Fresh -> Stale [label="age / new data"]; }''')
sm("s12_lease", r'''start -> Free; Free -> Leased [label="acquire (lease expired or free)"];
Leased -> Leased [label="heartbeat"]; Leased -> Free [label="release"]; Leased -> Expired [label="worker died"]; Expired -> Free;''', rankdir="TB")
print(sorted(f for f in os.listdir('.') if f.endswith('.png')))
