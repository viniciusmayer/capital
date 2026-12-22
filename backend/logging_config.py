"""Structured logging configuration compatible with Google Cloud Logging.

In Cloud Run (or when ``LOG_FORMAT=json``), every log record is emitted as a
single-line JSON object to ``stdout`` using Cloud Logging's reserved fields
(``severity``, ``message``, ``logging.googleapis.com/trace`` and
``logging.googleapis.com/spanId``). Local development defaults to a concise
human-readable format.

Operational logs intentionally avoid financial figures, credentials, session
tokens, and raw e-mail addresses.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from contextvars import ContextVar, Token
from datetime import datetime, timezone
from typing import Any


_TRACE_ID_CTX: ContextVar[str | None] = ContextVar("gcp_trace_id", default=None)
_SPAN_ID_CTX: ContextVar[str | None] = ContextVar("gcp_span_id", default=None)

_SEVERITY_MAP: dict[int, str] = {
    logging.DEBUG: "DEBUG",
    logging.INFO: "INFO",
    logging.WARNING: "WARNING",
    logging.ERROR: "ERROR",
    logging.CRITICAL: "CRITICAL",
}


def parse_cloud_trace_context(header_value: str | None) -> tuple[str | None, str | None]:
    """Parse ``X-Cloud-Trace-Context`` (``TRACE_ID/SPAN_ID;o=TRACE_TRUE``)."""
    raw = (header_value or "").strip()
    if not raw:
        return (None, None)
    main = raw.split(";", 1)[0].strip()
    if not main:
        return (None, None)
    if "/" in main:
        trace_id, span_id = main.split("/", 1)
        return (trace_id.strip() or None, span_id.strip() or None)
    return (main, None)


def bind_trace_context(
    trace_id: str | None,
    span_id: str | None = None,
) -> tuple[Token[str | None], Token[str | None]]:
    """Bind trace/span IDs for the current request context."""
    return (_TRACE_ID_CTX.set(trace_id), _SPAN_ID_CTX.set(span_id))


def reset_trace_context(tokens: tuple[Token[str | None], Token[str | None]]) -> None:
    """Restore previous trace/span context values."""
    trace_token, span_token = tokens
    _TRACE_ID_CTX.reset(trace_token)
    _SPAN_ID_CTX.reset(span_token)


class CloudLoggingJsonFormatter(logging.Formatter):
    """Emit one-line JSON records structured for Google Cloud Logging."""

    def __init__(self, gcp_project: str = "") -> None:
        super().__init__()
        self.gcp_project = gcp_project.strip()

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(
                timespec="milliseconds"
            ),
            "severity": _SEVERITY_MAP.get(record.levelno, "DEFAULT"),
            "logger": record.name,
            "message": record.getMessage(),
        }

        event = getattr(record, "event", None)
        if event:
            payload["event"] = str(event)

        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            for key, value in fields.items():
                if key not in payload and value is not None:
                    payload[key] = value

        trace_id = _TRACE_ID_CTX.get()
        if trace_id:
            if self.gcp_project:
                payload["logging.googleapis.com/trace"] = (
                    f"projects/{self.gcp_project}/traces/{trace_id}"
                )
            else:
                payload["logging.googleapis.com/trace"] = trace_id

        span_id = _SPAN_ID_CTX.get()
        if span_id:
            payload["logging.googleapis.com/spanId"] = span_id

        if record.exc_info:
            payload["stack_trace"] = self.formatException(record.exc_info)

        return json.dumps(payload, ensure_ascii=False, default=str)


def log_event(
    logger: logging.Logger,
    level: int,
    event: str,
    message: str,
    *,
    exc_info: Any = None,
    **fields: Any,
) -> None:
    """Emit a structured log record with an event name and typed metadata."""
    logger.log(
        level,
        message,
        exc_info=exc_info,
        extra={"event": event, "fields": fields},
    )


def configure_logging(
    *,
    is_cloud_run: bool,
    gcp_project: str = "",
    log_level: str | None = None,
    log_format: str | None = None,
) -> None:
    """Configure application logging once for Cloud Run JSON or local readable output."""
    resolved_level_name = (log_level or os.getenv("LOG_LEVEL", "INFO")).strip().upper()
    resolved_level = getattr(logging, resolved_level_name, logging.INFO)

    resolved_format = (
        log_format or os.getenv("LOG_FORMAT", "json" if is_cloud_run else "text")
    ).strip().lower()

    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(resolved_level)
    if resolved_format == "json":
        handler.setFormatter(CloudLoggingJsonFormatter(gcp_project=gcp_project))
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
        )

    app_logger = logging.getLogger("backend")
    app_logger.setLevel(resolved_level)
    app_logger.handlers.clear()
    app_logger.addHandler(handler)
    app_logger.propagate = False
