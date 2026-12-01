"""Error taxonomy. Domain errors are raised by domain code and mapped to user-facing
messages in adapters (CLAUDE.md §3); driver and provider failures are wrapped before
they ever reach an adapter.
"""

from __future__ import annotations


class KlaraError(Exception):
    """Base for everything Klara raises deliberately."""

    code = "klara_error"


class DomainError(KlaraError):
    """A business rule said no. Carries a message an end user may read."""

    code = "domain_error"


class NotFound(DomainError):
    code = "not_found"


class Conflict(DomainError):
    """Optimistic locking / duplicate / illegal-state-for-this-command."""

    code = "conflict"


class IllegalTransition(Conflict):
    code = "illegal_transition"

    def __init__(self, state: str, command: str) -> None:
        super().__init__(f"{command} is not possible while {state}")
        self.state = state
        self.command = command


class PermissionDenied(DomainError):
    code = "permission_denied"


class InfrastructureError(KlaraError):
    """Something outside the domain failed: database, provider, Discord."""

    code = "infrastructure_error"


class PersistenceUnavailable(InfrastructureError):
    """Postgres is unreachable; callers degrade instead of failing hard (10.8)."""

    code = "persistence_unavailable"


class ProviderError(InfrastructureError):
    code = "provider_error"

    def __init__(self, provider: str, message: str, *, permanent: bool = False) -> None:
        super().__init__(f"{provider}: {message}")
        self.provider = provider
        self.permanent = permanent


class ProviderUnavailable(ProviderError):
    """Circuit open, rate limited beyond patience, or the site is down."""

    code = "provider_unavailable"


class NothingResolved(DomainError):
    code = "nothing_resolved"
