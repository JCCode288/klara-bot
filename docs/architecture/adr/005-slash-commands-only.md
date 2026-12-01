# ADR 005 — Slash commands only; intents `guilds` + `voice_states`

Status: Accepted · Source: architecture document §13

## Context
Message content is a privileged intent and would make Klara read every message. Discord
verification also prefers interactions over prefix commands.

## Decision
Slash commands and message components only. Gateway intents are `guilds` and `voice_states`;
invite permissions are `3165184`.

## Consequences
- The legacy `!` prefix commands are gone.
- Listener identity comes from voice-state updates, with a single REST member fetch as fallback.
- Every interaction must be acknowledged within three seconds, so every command defers first and
  edits its reply afterwards.
