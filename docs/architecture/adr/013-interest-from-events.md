# ADR 013 — Interest derived from events; weights in configuration

Status: Accepted · Source: architecture document §9.11

## Context
Taste changes over time, and the first weighting will be wrong.

## Decision
Interest is computed from the event log with lazy decay (`score · 0.5^(Δt/30 days)`) and weights
that live in configuration. A rebuild job replays the log into a shadow table and swaps it
atomically.

## Consequences
- Tuning the model needs no migration.
- Interest tables are derived data: they may be rebuilt, or dropped and rebuilt, at any time.
- Phase 3 implements this; phase 1 only records the events it will consume.
