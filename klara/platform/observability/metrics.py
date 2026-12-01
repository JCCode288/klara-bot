"""Minimal Prometheus-text metrics (no extra dependency).

RED per facade method (`timed`), plus the gauges the SLOs in 08_performance §12.6 need.
"""

from __future__ import annotations

import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field

_BUCKETS: tuple[float, ...] = (0.05, 0.1, 0.3, 0.5, 1.0, 2.0, 3.0, 5.0, 8.0, 15.0, 30.0)

Labels = tuple[tuple[str, str], ...]


@dataclass
class _Histogram:
    buckets: dict[float, int] = field(default_factory=lambda: dict.fromkeys(_BUCKETS, 0))
    count: int = 0
    total: float = 0.0

    def observe(self, seconds: float) -> None:
        self.count += 1
        self.total += seconds
        for bound in _BUCKETS:
            if seconds <= bound:
                self.buckets[bound] += 1


class Metrics:
    def __init__(self) -> None:
        self._counters: dict[tuple[str, Labels], float] = {}
        self._gauges: dict[tuple[str, Labels], float] = {}
        self._histograms: dict[tuple[str, Labels], _Histogram] = {}

    def increment(
        self, name: str, labels: Mapping[str, str] | None = None, value: float = 1.0
    ) -> None:
        self._counters[(name, _labels(labels))] = (
            self._counters.get((name, _labels(labels)), 0.0) + value
        )

    def set_gauge(self, name: str, value: float, labels: Mapping[str, str] | None = None) -> None:
        self._gauges[(name, _labels(labels))] = value

    def observe(self, name: str, seconds: float, labels: Mapping[str, str] | None = None) -> None:
        key = (name, _labels(labels))
        self._histograms.setdefault(key, _Histogram()).observe(seconds)

    @contextmanager
    def latency(self, name: str, labels: Mapping[str, str] | None = None) -> Iterator[None]:
        started = time.perf_counter()
        try:
            yield
        finally:
            self.observe(name, time.perf_counter() - started, labels)

    def render(self) -> str:
        lines: list[str] = []
        for (name, labels), value in sorted(self._counters.items()):
            lines.append(f"{name}_total{_render_labels(labels)} {value}")
        for (name, labels), value in sorted(self._gauges.items()):
            lines.append(f"{name}{_render_labels(labels)} {value}")
        for (name, labels), histogram in sorted(self._histograms.items()):
            cumulative = 0
            for bound in _BUCKETS:
                cumulative += histogram.buckets[bound]
                lines.append(f"{name}_bucket{_render_labels(labels, le=str(bound))} {cumulative}")
            lines.append(f"{name}_bucket{_render_labels(labels, le='+Inf')} {histogram.count}")
            lines.append(f"{name}_sum{_render_labels(labels)} {histogram.total}")
            lines.append(f"{name}_count{_render_labels(labels)} {histogram.count}")
        return "\n".join(lines) + "\n"


def _labels(labels: Mapping[str, str] | None) -> Labels:
    return tuple(sorted((labels or {}).items()))


def _render_labels(labels: Labels, **extra: str) -> str:
    pairs: Sequence[tuple[str, str]] = (*labels, *sorted(extra.items()))
    if not pairs:
        return ""
    body = ",".join(f'{key}="{value}"' for key, value in pairs)
    return "{" + body + "}"


@contextmanager
def timed(metrics: Metrics, module: str, method: str) -> Iterator[None]:
    """RED for one facade method: request count, error count, duration."""
    metrics.increment("klara_facade_requests", {"module": module, "method": method})
    started = time.perf_counter()
    try:
        yield
    except Exception as exc:  # noqa: BLE001 - metric then re-raise
        metrics.increment(
            "klara_facade_errors",
            {"module": module, "method": method, "error": type(exc).__name__},
        )
        raise
    finally:
        metrics.observe(
            "klara_facade_duration_seconds",
            time.perf_counter() - started,
            {"module": module, "method": method},
        )
