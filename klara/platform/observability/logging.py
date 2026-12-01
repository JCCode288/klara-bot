"""structlog JSON to stdout: ts, level, role, module, event, guild_id, correlation_id.

No message content, no personal data beyond IDs, no secrets (09_security_ops §14).
"""

from __future__ import annotations

import logging

import structlog


def configure_logging(*, role: str, level: str = "INFO", fmt: str = "json") -> None:
    renderer: structlog.typing.Processor = (
        structlog.processors.JSONRenderer()
        if fmt == "json"
        else structlog.dev.ConsoleRenderer(colors=False)
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(key="ts", fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.getLevelNamesMapping().get(level.upper(), logging.INFO)
        ),
        cache_logger_on_first_use=True,
    )
    structlog.contextvars.bind_contextvars(role=role)
    numeric_level = logging.getLevelNamesMapping().get(level.upper(), logging.INFO)
    logging.basicConfig(level=numeric_level, format="%(message)s")
    # The pool narrates every checkout at INFO, which drowns everything else; the library
    # loggers follow LOG_LEVEL so LOG_LEVEL=debug can show the voice handshake.
    logging.getLogger("psycopg.pool").setLevel(max(logging.WARNING, numeric_level))
    for library in ("discord", "yt_dlp"):
        logging.getLogger(library).setLevel(numeric_level)
