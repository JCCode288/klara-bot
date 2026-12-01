# ADR 014 — No sharding now; shard id and count from configuration

Status: Accepted · Source: architecture document §12.7 (trigger T3)

## Context
Discord requires sharding at 2,500 guilds. Klara serves one, so building shard management now
would be speculative work (risk R6).

## Decision
The bot reads `SHARD_COUNT` and its slot from the environment and runs a single shard until the
guild count makes more necessary. All shared state already lives in Postgres.

## Consequences
- Enabling shards is a configuration and replica change, not a code change.
- Exactly one process may own a shard, which the stop-first update order preserves.
