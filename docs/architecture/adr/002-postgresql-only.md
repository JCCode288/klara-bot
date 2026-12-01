# ADR 002 — PostgreSQL as the only database

Status: Accepted · Source: architecture document §1, §8

## Context
The system needs queues, playlists, an append-only event log and analytics. A broker or a second
engine would double the operational surface on a single host.

## Decision
PostgreSQL 18 holds everything: the module schemas, the event log (partitioned by month) and the
derived read models.

## Consequences
- One backup, one restore drill, one set of credentials.
- Ordering and idempotency are solved with transaction-ID cursors and an inbox instead of a
  broker (ADR 003).
- A broker or a second database needs a trigger from chapter 12.7 to fire first.
