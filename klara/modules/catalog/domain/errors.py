from __future__ import annotations

from klara.platform.errors import Conflict, DomainError, NotFound


class TrackNotFound(NotFound):
    code = "track_not_found"


class RecordingNotFound(NotFound):
    code = "recording_not_found"


class TrackNotPlayable(DomainError):
    code = "track_not_playable"

    def __init__(self, title: str) -> None:
        super().__init__(f"{title} is not available from this source")


class RecordingAlreadyMerged(Conflict):
    code = "recording_already_merged"
