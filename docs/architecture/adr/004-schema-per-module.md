# ADR 004 — Schema per module; no cross-module foreign keys or joins

Status: Proposed · Source: architecture document §8.1

## Context
Shared tables are the usual reason a modular monolith cannot be split up later.

## Decision
One schema per module and one writer per table. References across modules are by ID and are
validated through the owning facade at write time. Cross-schema foreign keys, joins and views are
forbidden; the check lives in `tests/architecture/test_schema_isolation.py` (F3).

## Consequences
- Some reads need API composition (a restored queue fetches its titles from catalog) or a
  replicated read model fed by events.
- Moving a schema into its own database is a dump and a restore, not a redesign.
- `activity.events` is the one shared table, and only for inserts from the Unit of Work.
