# ADR 012 — Discord OAuth tokens are not stored

Status: Proposed · Source: architecture document §13, §9.8

## Context
Storing access or refresh tokens would turn the dashboard database into a credential store.

## Decision
Login uses the authorization-code flow with PKCE and `state`. The tokens are used once, to fetch
the user and their guild list, and then discarded. The session cookie holds a random 256-bit
token and only its SHA-256 is persisted.

## Consequences
- Guild access is refreshed at login, not continuously.
- A stolen database yields no Discord credentials.
- Phase 4 implements this; phase 1 stores no user data beyond IDs in events.
