from __future__ import annotations

from klara.platform.errors import Conflict, DomainError, NotFound, PermissionDenied


class QueueEmpty(DomainError):
    code = "queue_empty"

    def __init__(self) -> None:
        super().__init__("there is nothing in the queue")


class QueueFull(Conflict):
    code = "queue_full"


class ItemNotInQueue(NotFound):
    code = "item_not_in_queue"


class NotInVoiceChannel(DomainError):
    code = "not_in_voice_channel"

    def __init__(self) -> None:
        super().__init__("join a voice channel first")


class NotAllowedToControl(PermissionDenied):
    code = "not_allowed_to_control"

    def __init__(self) -> None:
        super().__init__("you need to be in the voice channel to control playback")


class NothingPlaying(DomainError):
    code = "nothing_playing"

    def __init__(self) -> None:
        super().__init__("nothing is playing")
