"""HTTP surfaces.

P1 serves only `/health` and `/metrics` per role; the landing site and dashboard are P4.
`degraded` answers 200 so Swarm restarts only on `failed` (09_security_ops §14).
"""

from __future__ import annotations

from aiohttp import web

from klara.platform.observability.health import Health
from klara.platform.observability.metrics import Metrics


def build_ops_app(*, health: Health, metrics: Metrics) -> web.Application:
    app = web.Application()

    async def handle_health(_: web.Request) -> web.Response:
        report = await health.report()
        return web.json_response(
            {"status": str(report.state), "checks": dict(report.checks)},
            status=report.http_status,
        )

    async def handle_metrics(_: web.Request) -> web.Response:
        return web.Response(text=metrics.render(), content_type="text/plain")

    app.router.add_get("/health", handle_health)
    app.router.add_get("/metrics", handle_metrics)
    return app


def build_public_app() -> web.Application:
    """Placeholder for the dashboard (P4): the landing and legal pages live there."""
    app = web.Application()

    async def handle_root(_: web.Request) -> web.Response:
        return web.Response(text="Klara is running. The dashboard arrives in phase 4.")

    app.router.add_get("/", handle_root)
    return app


async def serve(app: web.Application, addr: str) -> web.AppRunner:
    host, port = addr.rsplit(":", 1)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, host, int(port)).start()
    return runner
