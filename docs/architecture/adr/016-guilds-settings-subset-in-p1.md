# ADR 016 — A guilds subset ships in P1 for repeat-mode parity

Status: Accepted · Source: architecture document §16.2, CLAUDE.md §10

## Context
The build order puts `guilds` in phase 2, but phase 1 must reach parity with the legacy bot,
whose `!repeat` persisted the repeat mode per guild. Playback also needs the idle timeout and the
control policy, and both are guild settings.

## Decision
Phase 1 ships `guilds` with the guild registry, `get_settings` (cached and versioned),
`update_settings` with optimistic locking, and `settings.changed` plus its NOTIFY. The
`audit_entries` table is created with its final shape, but nothing writes to it yet: the audit
log, the dashboard editing path and the DJ-role and vote-skip control policies stay in phase 2.
Playback reaches these settings through its own `GuildSettingsGateway` port.

## Consequences
- One module arrives earlier than its phase; the YAGNI rule otherwise holds, because only the
  parts phase 1 uses are implemented.
- Phase 2 adds behaviour without a migration.
- The alternative — a temporary settings stub in playback plus a throwaway persistence path for
  repeat mode — would have been thrown away two weeks later.
