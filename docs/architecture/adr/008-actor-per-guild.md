# ADR 008 — Actor per guild with the State pattern for playback

Status: Proposed · Source: architecture document §7.5, §9.1

## Context
The legacy player derived its state from `VoiceClient` booleans and mutated a shared object from
several coroutines, which is what produced the race bugs P-05, P-07 and P-12.

## Decision
One `GuildPlayer` actor per guild, with a single `asyncio.Queue` of commands and an explicit
state machine (Idle … Disconnecting). A command a state does not accept gets a friendly refusal;
an impossible *transition* raises, because that is a bug, not user input.

## Consequences
- No locks and no shared mutable player: ordering is the only concurrency control.
- Reads go through the mailbox too, so a view cannot tear mid-change.
- A future dashboard queue edit must be a command consumed by the owning actor, never a row
  update (§10.12).
