# ADR 009 — Canonical recordings keyed for interest and stats

Status: Proposed · Source: architecture document §7.3

## Context
The same song played from a Spotify link one day and a YouTube search the next must count as one
song.

## Decision
`catalog.tracks` holds one row per provider item (unique on provider and external ID);
`catalog.recordings` holds the canonical song. A new track first gets a provisional recording;
enrichment identifies the real one and catalog merges the provisional recordings into it,
publishing `recording.merged`.

## Consequences
- History, insights and recommendations are keyed by recording and must apply merges by re-keying
  their rows.
- Merged recordings are never deleted, because old events still refer to them.
