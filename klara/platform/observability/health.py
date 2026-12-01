"""Health as three states (09_security_ops §14).

`degraded` must answer HTTP 200: Swarm restarts only on `failed`, and a bot whose database
is down is still playing music (07_runtime_patterns §10.8).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum


class HealthState(StrEnum):
    OK = "ok"
    DEGRADED = "degraded"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class HealthReport:
    state: HealthState
    checks: Mapping[str, str]

    @property
    def http_status(self) -> int:
        return 503 if self.state is HealthState.FAILED else 200


Check = Callable[[], Awaitable[tuple[HealthState, str]]]


class Health:
    def __init__(self) -> None:
        self._checks: dict[str, Check] = {}

    def register(self, name: str, check: Check) -> None:
        self._checks[name] = check

    async def report(self) -> HealthReport:
        results: dict[str, str] = {}
        worst = HealthState.OK
        for name, check in self._checks.items():
            try:
                state, detail = await check()
            except Exception as exc:  # noqa: BLE001 - a check that explodes is a failure
                state, detail = HealthState.FAILED, type(exc).__name__
            results[name] = f"{state}: {detail}" if detail else str(state)
            worst = _worse(worst, state)
        return HealthReport(state=worst, checks=results)


_SEVERITY = {HealthState.OK: 0, HealthState.DEGRADED: 1, HealthState.FAILED: 2}


def _worse(left: HealthState, right: HealthState) -> HealthState:
    return left if _SEVERITY[left] >= _SEVERITY[right] else right
