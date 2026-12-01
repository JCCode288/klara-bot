# ADR 006 — SourceProvider strategy; yt-dlp wrapped, Spotify metadata-only

Status: Proposed · Source: architecture document §7.1–§7.4

## Context
YouTube extraction breaks regularly, and Spotify never gives third-party bots audio. Writing an
in-house extractor means a permanent cat-and-mouse game with YouTube.

## Decision
"In-house" means an in-house *abstraction*: `SourceProvider` implementations behind a registry
(chain of responsibility), with caching, rate limiting, circuit breaker and metrics as
decorators. yt-dlp is wrapped as one provider; Spotify becomes a metadata provider whose tracks
are matched to a playable source.

## Consequences
- Replacing a broken source is a new class, not a rewrite.
- yt-dlp dictionaries never leave the anti-corruption layer, so nothing else depends on its shape.
- yt-dlp needs a JavaScript runtime (Deno) in the image.
