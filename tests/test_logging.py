"""Tests for Cloud Logging structured JSON formatting and telemetry hooks."""

from __future__ import annotations

import json
import logging
import tempfile
import unittest
from pathlib import Path

from backend.config import Settings
from backend.db.local_store import LocalDocumentStore
from backend.logging_config import (
    CloudLoggingJsonFormatter,
    bind_trace_context,
    log_event,
    parse_cloud_trace_context,
    reset_trace_context,
)
from backend.main import create_app
from tests.test_app import _AsgiClient


class _MemoryLogHandler(logging.Handler):
    def __init__(self, formatter: logging.Formatter) -> None:
        super().__init__(level=logging.DEBUG)
        self.setFormatter(formatter)
        self.lines: list[str] = []
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)
        self.lines.append(self.format(record))


class StructuredLoggingTestCase(unittest.TestCase):
    def test_parse_cloud_trace_context(self) -> None:
        self.assertEqual(
            parse_cloud_trace_context("105445aa7843bc8bf206b12000100000/12345;o=1"),
            ("105445aa7843bc8bf206b12000100000", "12345"),
        )
        self.assertEqual(
            parse_cloud_trace_context("abcdef123456"),
            ("abcdef123456", None),
        )
        self.assertEqual(parse_cloud_trace_context(""), (None, None))
        self.assertEqual(parse_cloud_trace_context(None), (None, None))

    def test_json_formatter_includes_cloud_logging_fields_and_stack_trace(self) -> None:
        formatter = CloudLoggingJsonFormatter(gcp_project="annular-haven-371112")
        logger = logging.getLogger("backend.test.formatter")
        logger.setLevel(logging.DEBUG)
        handler = _MemoryLogHandler(formatter)
        logger.addHandler(handler)
        logger.propagate = False

        tokens = bind_trace_context("trace123", "span456")
        try:
            try:
                raise RuntimeError("boom")
            except RuntimeError:
                log_event(
                    logger,
                    logging.ERROR,
                    "app.test_error",
                    "Failure happened",
                    exc_info=True,
                    duration_ms=42.5,
                )
        finally:
            reset_trace_context(tokens)
            logger.removeHandler(handler)

        self.assertEqual(len(handler.lines), 1)
        payload = json.loads(handler.lines[0])
        self.assertEqual(payload["severity"], "ERROR")
        self.assertEqual(payload["event"], "app.test_error")
        self.assertEqual(payload["message"], "Failure happened")
        self.assertEqual(payload["duration_ms"], 42.5)
        self.assertEqual(
            payload["logging.googleapis.com/trace"],
            "projects/annular-haven-371112/traces/trace123",
        )
        self.assertEqual(payload["logging.googleapis.com/spanId"], "span456")
        self.assertIn("RuntimeError: boom", payload["stack_trace"])

    def test_http_trace_correlation_health_quiet_and_no_pii_in_auth_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Settings(
                gcp_project="annular-haven-371112",
                db_backend="local",
                local_data_dir=Path(tmp),
                dev_auth_bypass=True,
                cookie_secure=False,
                rate_limit_enabled=False,
            )
            app = create_app(cfg=cfg, store=LocalDocumentStore(Path(tmp)))
            backend_logger = logging.getLogger("backend")
            handler = _MemoryLogHandler(
                CloudLoggingJsonFormatter(gcp_project="annular-haven-371112")
            )
            backend_logger.addHandler(handler)
            backend_logger.setLevel(logging.DEBUG)

            try:
                client = _AsgiClient(app)

                # 1. /api/health logs at DEBUG only (keeps INFO clean for uptime checks)
                res_health = client.request("GET", "/api/health")
                self.assertEqual(res_health.status_code, 200)
                health_records = [
                    json.loads(line)
                    for line in handler.lines
                    if json.loads(line).get("path") == "/api/health"
                ]
                self.assertEqual(len(health_records), 1)
                self.assertEqual(health_records[0]["severity"], "DEBUG")

                # 2. /api/auth/config correlates X-Cloud-Trace-Context and measures latency
                handler.lines.clear()
                res_cfg = client.request(
                    "GET",
                    "/api/auth/config",
                    extra_headers={"X-Cloud-Trace-Context": "abcd1234/99;o=1"},
                )
                self.assertEqual(res_cfg.status_code, 200)
                req_logs = [
                    json.loads(line)
                    for line in handler.lines
                    if json.loads(line).get("event") == "http.request"
                ]
                self.assertEqual(len(req_logs), 1)
                self.assertEqual(req_logs[0]["severity"], "INFO")
                self.assertEqual(req_logs[0]["status_code"], 200)
                self.assertGreaterEqual(req_logs[0]["duration_ms"], 0.0)
                self.assertEqual(
                    req_logs[0]["logging.googleapis.com/trace"],
                    "projects/annular-haven-371112/traces/abcd1234",
                )
                self.assertEqual(req_logs[0]["logging.googleapis.com/spanId"], "99")

                # 3. Login event omits raw email and session token
                handler.lines.clear()
                secret_email = "private.person@example.com"
                res_login = client.request(
                    "POST",
                    "/api/auth/dev-login",
                    json_body={"email": secret_email, "name": "Private Person"},
                )
                self.assertEqual(res_login.status_code, 200)
                login_logs = [
                    json.loads(line)
                    for line in handler.lines
                    if json.loads(line).get("event") == "auth.login_success"
                ]
                self.assertEqual(len(login_logs), 1)
                self.assertEqual(login_logs[0]["provider"], "dev")
                self.assertTrue(login_logs[0]["user_id"])
                self.assertTrue(login_logs[0]["workspace_id"])
                for raw_line in handler.lines:
                    self.assertNotIn(secret_email, raw_line)
            finally:
                backend_logger.removeHandler(handler)


if __name__ == "__main__":
    unittest.main()
