# ADR 011 — Docker Swarm + Cloudflare Tunnel + self-hosted runner

Status: Accepted · Source: deployment document, architecture document §15

## Context
One on-prem machine on a residential line, no inbound ports, and a single maintainer who wants
boring deploys.

## Decision
A Swarm stack with `bot` (host network, because Discord voice needs it), `web`, `worker`,
`postgres` (no published port), `backup` and `cloudflared`. GitHub Actions builds the images; a
self-hosted runner on the server applies migrations and deploys. Bot updates are stop-first; web
and worker start-first with automatic rollback.

## Consequences
- Bot and Postgres share a node, because the bot reaches Postgres over a socket volume.
- Swarm cannot bind a published port to loopback, which is why Postgres publishes none.
- A bot update causes a short voice gap; that is unavoidable while one process owns the shard.
