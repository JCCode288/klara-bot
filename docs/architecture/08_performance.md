## 12. Performance, capacity and specification assumptions

All numbers below are **assumptions to be validated** by the load test in phase 7 (16.2), except rows marked *platform limit* (documented by the vendor). They exist so that design decisions have a quantitative basis and so the triggers in 12.7 are concrete.

### 12.1 Specification assumptions

| Area | Assumption | Basis |
|---|---|---|
| Host CPU | 4 cores / 8 threads x86-64, ~3 GHz | typical home server [VERIFY actual] |
| Host RAM | 16 GB | [VERIFY] |
| Disk | 500 GB NVMe SSD, ≥ 50k random IOPS | [VERIFY] |
| Network | 100 Mbit/s down, 30 Mbit/s up, residential IP | [VERIFY]; upload is the scarce resource |
| OS / runtime | Ubuntu 24.04, Docker 29, Swarm single node, Python 3.13, PostgreSQL 18 | deployment doc |
| Discord interaction ack | ≤ 3 s, follow-ups within 15 min | platform limit |
| Discord REST | 50 requests/s global; interaction responses excluded | platform limit |
| Discord sharding | required at 2,500 guilds; plan at ~2,000; ~1 shard / 1,000 guilds | platform limit |
| MusicBrainz | ~1 request/s per IP | platform limit |
| YouTube audio | Opus ~130–160 kbit/s for typical music | observed norm [VERIFY with probes] |
| yt-dlp resolve (search + extract) | p50 2.5 s, p95 5 s (incl. JS challenge via Deno) | estimate [VERIFY] |
| Stream URL lifetime | several hours (`expire` parameter) | observed in current bot |
| Opus pass-through cost | FFmpeg remux ≈ 1% of a core per stream; Python send loop ≈ 0.5–1% | estimate [VERIFY]; PCM path ≈ 3–5× more |
| Audio model (Essentia) | ≈ 4 s CPU per recording on one core (60 s clip); ≈ 1.5 GB RSS loaded | estimate [VERIFY] |

### 12.2 Workload model (per daily-active guild)

| Parameter | Value |
|---|---|
| Playback per day | 3 h (evening-heavy) |
| Average track length | 3.5 min → ~51 plays/day |
| Listeners per play | 4 average, 25 peak |
| Events per play | ~6 (request/queue, start, end, ~2 commands, ~0.3 reactions, ~0.7 queue changes) + ~10 per day for sessions/settings |
| Share of plays needing a fresh stream resolve | 60 % (rest hit the descriptor cache) |
| New (never seen) tracks | 25 % of plays at S1, 15 % at S2 (catalog reuse grows) |
| Peak concurrency | 40 % of daily-active guilds playing at the same time |

### 12.3 Scenarios and derived load

| Metric | **S0 today** | **S1 verification-ready** | **S2 growth (sharding-planning)** |
|---|---|---|---|
| Guilds / daily-active guilds | 1 / 1 | 100 / 60 | 2,000 / 1,000 |
| Distinct users | 15 | 2,000 | 40,000 |
| Plays per day | 51 | 3,060 | 51,000 |
| Events per day | ~320 | ~19,000 | ~316,000 |
| Peak concurrent streams | 1 | 24 | 400 |
| Peak events/s (sustained / burst) | < 0.1 / 1 | 0.7 / 5 | 11 / 60 |
| Stream resolves per day / peak per s | 31 / < 0.1 | 1,840 / 0.11 | 30,600 / 1.9 |
| Resolver concurrency needed (rate × 2.5 s) | 1 | 1 (pool 4) | 5 (pool 8–16) |
| New tracks to enrich per day | 13 | 765 | 7,650 |
| Dashboard concurrent users (peak) | 1 | 20 | 500 |
| Discord shards / bot processes | 1 / 1 | 1 / 1 | 2 / 2–3 |

### 12.4 Storage growth

| Data | Row size incl. indexes | S1 per year | S2 per year |
|---|---|---|---|
| Event log | ~1 KB | ~7 GB | ~115 GB |
| History (play + ~4 listeners + reactions) | ~1 KB per play | ~1.1 GB | ~19 GB |
| Catalog (tracks + recordings) | ~1 KB | ~0.3 GB | ~3 GB |
| Interest + genre interest | ~150 B | ~0.2 GB (bounded by users × songs) | ~3–4 GB |
| Similarity (top 20) | ~60 B | ~0.1 GB | ~2.5 GB |
| **Total (before compression)** | | **≈ 9 GB/year** | **≈ 145 GB/year** |

S1 fits the 500 GB disk for decades; S2 needs partition archival (8.4) after ~2–3 years or a larger disk.

### 12.5 Resource budget per role

| Role | CPU (S1 peak) | Memory (S1) | S2 notes |
|---|---|---|---|
| bot | ~0.5 core (24 streams, pass-through) | ~0.7 GB (250 MB base + ~15 MB per FFmpeg) | ~6–8 cores for 400 streams → 2–3 processes (one per shard); ~3.5 GB each |
| web | < 0.2 core | 150–250 MB per replica | 2–4 replicas |
| worker | ~0.5 core avg; up to 2 cores during enrichment bursts (limited) | ~2 GB (audio model loaded) | enrichment ≈ 8.5 CPU-h/day → separate enrichment service (6.7) |
| postgres | < 0.5 core | shared_buffers 2 GB, total ~3 GB | 4–8 cores, 16 GB, read replica for dashboard |
| cloudflared | negligible | ~50 MB | — |
| **Host total (S1)** | **≈ 2 cores peak** | **≈ 6–7 GB** | exceeds one 4-core/16 GB host → split audio and enrichment |

Python note: discord.py runs one audio sender thread per voice connection; with the GIL, practical per-process capacity is estimated at **150–250 concurrent pass-through streams** (lower with PCM). That is why shards map to processes at S2 and why AudioEngine is a strategy (an external audio node removes the limit).

### 12.6 Service level objectives

| SLI | SLO (S1) | Measured by |
|---|---|---|
| Interaction acknowledged | 100 % < 3 s; p99 < 1 s | adapter histogram |
| `/play` → first audio (search) | p50 ≤ 4 s, p95 ≤ 8 s | actor timing (defer → `play.started`) |
| `/play` → first audio (cached / link) | p95 ≤ 3 s | same |
| Skip → next audio | p95 ≤ 2 s (prefetch) | actor timing |
| Audio continuity | < 1 gap > 200 ms per stream-hour | frame-send delay metric |
| Event lag (recorded → applied) | p95 ≤ 30 s; max ≤ 5 min | subscription lag gauge |
| Dashboard server time | p95 ≤ 300 ms | web histogram |
| Landing page | served from Cloudflare cache | CF analytics |
| Availability (monthly) | 99.5 % (≈ 3.6 h downtime) | external uptime probe through the tunnel |
| Backup RPO / RTO | 24 h / 2 h now → 5 min / 1 h with WAL archiving | restore drill |

### 12.7 Bottlenecks and scaling triggers

| # | Bottleneck | Early signal | Trigger | Action |
|---|---|---|---|---|
| T1 | Home upload bandwidth (~0.15 Mbit/s per stream out) | peak upload > 50 % | > 70 % at peak (≈ 140 streams on 30 Mbit/s) | move bot/audio node to a VPS; keep DB/web at home or move all |
| T2 | Bot process audio capacity | frame-delay p99 rising | > 150 streams/process | add shard processes; or RemoteAudioNodeEngine |
| T3 | Discord shard limit | guild count | 2,000 guilds | enable 2 shards (config + replicas) |
| T4 | YouTube throttling/blocking of one IP | 429/403 rate > 1 % | > 5 % or captcha challenges | dedicated egress host/IP for the resolver; cut resolves via caching |
| T5 | Resolver pool saturation | queue wait p95 > 1 s | pool busy > 80 % | grow pool; extract catalog resolver |
| T6 | MusicBrainz rate limit | enrichment backlog age | backlog > 24 h | prioritise played-often recordings; local MusicBrainz mirror |
| T7 | Enrichment CPU | worker CPU at limit | > 1 core sustained 1 h | extract enrichment service |
| T8 | Analytics queries on OLTP | dashboard p95 | > 300 ms for a week | read replica; materialised stats |
| T9 | Event log size | disk use | > 60 % | archive old partitions to Parquet |
| T10 | Single host failure | — | downtime unacceptable | second node, streaming replica, failover |

### 12.8 Performance tactics built into the design

Opus pass-through; next-track prefetch; stream descriptor cache with early refresh; search and metadata caches; yt-dlp in a bounded pool off the event loop; parallel voice connect + resolve; short transactions; connection pools sized per role (bot 5, web 10/replica, worker 5/replica, total < 60 of `max_connections = 100`); batched event application (500 per batch); monthly partitions; partial indexes for hot reads (`score > 0`); dirty-row stats refresh instead of full recompute; Cloudflare caching for public pages; no polling of Discord (gateway events only); now-playing message edited only on state changes (never a ticking progress bar), staying far below per-channel limits.
