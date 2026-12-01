# ADR 007 — AudioEngine strategy; local FFmpeg with Opus pass-through

Status: Proposed · Source: architecture document §7.5, §12.5

## Context
Most YouTube audio is already Opus, and re-encoding it costs roughly five times the CPU. The GIL
also caps how many streams one process can send.

## Decision
Player logic talks to an `AudioEngine` port (Bridge). `LocalFfmpegEngine` uses
`FFmpegOpusAudio.from_probe`, so Opus sources pass through unencoded; the PCM path is used only
when volume control or a non-Opus source forces it. A remote audio node can implement the same
port later.

## Consequences
- discord.py voice calls exist in exactly one file.
- Moving audio to another host (trigger T2) changes the engine implementation only.
