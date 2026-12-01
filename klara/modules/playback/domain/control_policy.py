"""Who may control playback (04_player §7.5).

P1 ships AnyoneInChannel; DjRole and VoteSkip are P2 and plug in here without touching
the player.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class ControlRequest:
    actor_id: int
    actor_in_voice_channel: bool
    actor_role_ids: frozenset[int] = frozenset()
    requester_id: int | None = None
    listener_count: int = 0


class ControlPolicy(Protocol):
    name: str

    def may_control(self, request: ControlRequest) -> bool: ...


class AnyoneInChannel:
    name = "anyone"

    def may_control(self, request: ControlRequest) -> bool:
        return request.actor_in_voice_channel
