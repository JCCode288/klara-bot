# ADR 003 — Event log in PostgreSQL with xid8 cursors, inbox and dead letters

Status: Proposed · Source: architecture document §8.4

## Context
Identity values are assigned before commit, so a slow transaction can commit an earlier
`position` after a faster one has committed a later one. A reader that remembered only the last
position would skip that event forever.

## Decision
`activity.events` carries `tx_id xid8 DEFAULT pg_current_xact_id()`. Readers order by
`(tx_id, position)` and see only transactions older than
`pg_snapshot_xmin(pg_current_snapshot())`. Each subscription keeps a cursor, one inbox row per
applied event, and dead-letters an event after eight failed attempts with exponential backoff.

## Consequences
- Delivery is at-least-once with an exactly-once effect per subscription.
- Long transactions hold every reader back, so `idle_in_transaction_session_timeout` is set and
  no use case performs I/O inside a transaction.
- Events are retained; partitions older than twelve months are archived.
