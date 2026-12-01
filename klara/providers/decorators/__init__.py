"""Cross-cutting provider behaviour, stacked at the composition root:

    Metrics(CircuitBreaker(RateLimited(Caching(provider))))

Never pasted into a provider (CLAUDE.md §5).
"""

from klara.providers.decorators.caching import Caching
from klara.providers.decorators.circuit_breaker import CircuitBreaker
from klara.providers.decorators.metrics import MeteredProvider
from klara.providers.decorators.rate_limited import RateLimited

__all__ = ["Caching", "CircuitBreaker", "MeteredProvider", "RateLimited"]
