# ADR 017 — Pin `davey` 0.1.x and wait for the DAVE session before streaming

Status: Accepted · Source: 09_security_ops §13, first live P1 voice test

## Context
Discord encrypts voice end to end with DAVE (an MLS group per channel), and a channel may
*require* it. discord.py advertises `max_dave_protocol_version = 1` whenever `davey` imports,
but its sender falls back silently while the session is not ready
(`discord/voice_client.py`):

```python
packet = (
    self._connection.dave_session.encrypt_opus(data)
    if self._connection.dave_session and self._connection.can_encrypt
    else data
)
```

The first live test played to nobody. Everything on our side looked healthy — voice handshake
complete, ffmpeg ran the full track and exited 0, UDP sends succeeded, the speaking indicator
lit — because the failure is invisible by design: unencrypted frames entering an E2EE channel
are dropped by every client, and nothing logs it.

Diagnosis, in order: `audio_started … e2ee=False` while the gateway answered
`secure_frames_version: 1`; then the session itself reporting `epoch=1`, `members=2`,
`status=active`, yet `ready=False` and davey's own `can_encrypt=False`.

Root cause: **`davey` 0.2.0 changed its API and discord.py 2.7.1 drives the 0.1.x one.**
`discord.py[voice]` declares no upper bound, so a fresh install resolves 0.2.0, the MLS session
never reports ready, and every frame leaves in the clear. Upstream support for 0.2.0 is an open
pull request (Rapptz/discord.py#10548); the same symptom is reported for py-cord.

## Decision
1. Pin `davey==0.1.7` in `requirements/base.txt`, with the reason recorded there.
2. After connecting to voice, wait (up to 10 s) for `can_encrypt` before any playback starts, and
   log `e2ee_session_not_ready` with the session's own state if it never arrives.
3. Log `mode` and `e2ee` on `audio_started`, so this failure can never be silent again.

## Alternatives rejected
- **Opt out of DAVE** by advertising `max_dave_protocol_version = 0`. Tried: the voice gateway
  answers close code **4017 — "E2EE/DAVE protocol required"**. The channel mandates DAVE and a
  client that does not support it cannot connect. There is no Developer Portal or application
  setting for this.
- **Call `davey.DaveSession.execute_transition(0)` ourselves** after the first commit. Tried: it
  returns False; the 0.2.0 session cannot be activated from outside.

## Consequences
- Voice depends on a pinned transitive dependency. Revisit when discord.py ships davey 0.2.x
  support; the pin and the wait can then go.
- The first `/play` after joining waits for the handshake (fractions of a second), well inside the
  `/play` p95 ≤ 8 s budget in 08_performance §12.6.
- A related upstream issue (Rapptz/discord.py#10557) reports listeners who join mid-call landing
  on an old epoch and hearing silence even on 0.1.x. If that appears, the `e2ee` field in
  `audio_started` is the first place to look.
