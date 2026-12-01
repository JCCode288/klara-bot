# ADR 018 — Duplicate songs are detected on enqueue and offered as a promotion

Status: Accepted · Source: product request, 03_modules §6.6, 04_player §7.3

## Context
A second `/play` of a song already in the queue used to add another copy, so the same track
played twice and the queue filled with noise. The two cases people actually hit are the same link
shared twice and the same words searched twice.

## Decision
When a single resolved track is about to be queued, playback compares it against the song on air
and then the queue, in tier order, and the first hit wins:

| Tier | Key | What it catches |
|---|---|---|
| 1 | `track_id` | the same provider item — both common cases, because `_clean_query` strips `?si=` and `ResolveQuery` reuses the existing row via `by_external` |
| 2 | `recording_id` | the same canonical song across providers and uploads (§7.3); improves on its own as enrichment merges recordings (P5) and Spotify links arrive (P6) |
| 3 | title fingerprint | the same song from two different uploads: sha256 of casefolded `artist \| title` with decoration removed |

Tiers are evaluated across the whole queue in order, not item by item: an exact track match near
the tail beats a title match at the head.

Nothing is queued on a hit. The reply says where the song already is and, when there is something
to reorder, offers **Move to next** and **Play now**; a duplicate of the song currently playing
just says so. Promotion reuses `Queue.move` and, for "play now", the existing skip path, so
`play.ended` keeps its end reason and no new event type appears.

## Why the fingerprint keeps meaning
`normalise_title` removes decoration only — `(Official Video)`, `[MV]`, `lyrics`, `HD`, `feat. …`,
punctuation, repeated whitespace. Words that identify a *different* recording (live, remix, cover,
acoustic, instrumental, remaster, sped up, nightcore, …) survive even inside brackets, so
"Tabun" and "Tabun (Live at Budokan)" keep separate fingerprints. That case is a test.

## Alternatives rejected
- **Fuzzy title similarity.** Its only gain over tier 3 is differently worded uploads, and its
  failure mode is exactly what people queue on purpose: live versions, remixes, covers, sped-up
  edits. The spec already places token-set scoring in catalog's `MatchingStrategy` for P6 with a
  tuned threshold and a user-picks-from-three fallback; a second copy in playback would violate
  CLAUDE.md §5.
- **Auto-moving the duplicate.** Reorders someone else's queue without asking.
- **Queueing it anyway with a warning.** That is the behaviour being replaced.

## Consequences
- Detection lives in `playback`, which owns the live queue; catalog keeps identity (§7.3) and
  future matching. No cross-module reach.
- `QueueItem.fingerprint` is derived, not stored: no column, no migration, nothing to re-sync on
  `RestoreQueue`.
- A resolved collection is exempt — a 30-track playlist must not argue about every track.
- Promotion is open to anyone the control policy allows (P1: anyone in the channel), the same
  rule as `/remove` and `/move`.
