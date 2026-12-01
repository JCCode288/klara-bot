# ADR 001 — Modular monolith with ten bounded contexts

Status: Proposed · Source: architecture document §5

## Context
Klara serves one guild on one on-prem machine today, but must grow to the Discord verification
threshold (~100 guilds) and eventually to sharding at 2,500. The current code is layered, so
every feature cuts across every layer.

## Decision
One codebase and one image, organised into ten business modules plus a platform layer. Each
module owns a PostgreSQL schema, exposes a facade (`api.py`) and integration events
(`events.py`), and never touches another module's tables.

## Consequences
- Operations stay simple: three roles, one deployment unit.
- Boundaries have to be enforced mechanically (fitness functions F1–F3), or they erode (risk R7).
- A module can be extracted later by replacing an in-process gateway with a network client
  (§6.7); nothing else changes.
