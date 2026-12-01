"""activity — the event log, subscriptions, inbox, dead letters and file-outbox replay.

Ordering, idempotency and retry live here exactly once; no module may reimplement them
(CLAUDE.md §4).
"""
