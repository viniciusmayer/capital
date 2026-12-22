"""Tests for mandatory security fixes (M1 rate-limit/XFF, M2 validation/caps, M3 session revocation)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.config import Settings
from backend.db.local_store import LocalDocumentStore
from backend.main import create_app
from tests.test_app import _AsgiClient


class MandatorySecurityFixesTestCase(unittest.TestCase):
    def _make_app_and_client(self, tmp: str, *, rate_limit: bool = True):
        cfg = Settings(
            db_backend="local",
            local_data_dir=Path(tmp),
            access_mode="open",
            dev_auth_bypass=True,
            cookie_secure=False,
            rate_limit_enabled=rate_limit,
        )
        app = create_app(cfg=cfg, store=LocalDocumentStore(Path(tmp)))
        client = _AsgiClient(app)
        login = client.request(
            "POST",
            "/api/auth/dev-login",
            json_body={"email": "sec.tester@example.com", "name": "Sec Tester"},
        )
        self.assertEqual(login.status_code, 200)
        return app, client

    def test_m1_xff_spoofing_cannot_bypass_rate_limit_and_exports_are_limited(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, client = self._make_app_and_client(tmp, rate_limit=True)

            # Attacker varies the leading X-Forwarded-For IP, while Google Frontend appends the real IP last.
            for idx in range(10):
                res = client.request(
                    "POST",
                    "/api/analytics/recompute",
                    extra_headers={"X-Forwarded-For": f"10.0.0.{idx + 1}, 203.0.113.55"},
                )
                self.assertEqual(res.status_code, 200)

            blocked = client.request(
                "POST",
                "/api/analytics/recompute",
                extra_headers={"X-Forwarded-For": "10.0.0.99, 203.0.113.55"},
            )
            self.assertEqual(blocked.status_code, 429)

            # Export endpoints are also rate-limited (15/60s)
            for idx in range(15):
                exp = client.request(
                    "GET",
                    "/api/data/export/json",
                    extra_headers={"X-Forwarded-For": f"198.51.100.{idx + 1}, 203.0.113.77"},
                )
                self.assertEqual(exp.status_code, 200)
            exp_blocked = client.request(
                "GET",
                "/api/data/export/json",
                extra_headers={"X-Forwarded-For": "198.51.100.99, 203.0.113.77"},
            )
            self.assertEqual(exp_blocked.status_code, 429)

    def test_m2_path_param_validation_and_workspace_document_caps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, client = self._make_app_and_client(tmp, rate_limit=False)

            # Out-of-range years rejected at path validation even with valid payload year
            for bad_url in ("/api/yearly/1800", "/api/yearly/2500", "/api/snapshots/yearly/9999"):
                res = client.request(
                    "PUT",
                    bad_url,
                    json_body={"year": 2025, "capital": 10000.0},
                )
                self.assertEqual(res.status_code, 422, f"Expected 422 for {bad_url}")

            # Invalid account_id format in path and in snapshot entries rejected
            bad_acct = client.request(
                "PATCH",
                "/api/accounts/bad$acct",
                json_body={"notes": "x"},
            )
            self.assertEqual(bad_acct.status_code, 422)

            bad_entry = client.request(
                "PUT",
                "/api/snapshots/2026-01",
                json_body={"month": "2026-01", "entries": {"bad/key": 100.0}},
            )
            self.assertEqual(bad_entry.status_code, 422)

            # Workspace snapshot & yearly caps enforced on creation (updates still allowed)
            with patch("backend.services.portfolio_service.MAX_SNAPSHOTS_PER_WORKSPACE", 2):
                r1 = client.request("PUT", "/api/snapshots/2026-01", json_body={"month": "2026-01", "entries": {}})
                r2 = client.request("PUT", "/api/snapshots/2026-02", json_body={"month": "2026-02", "entries": {}})
                r_upd = client.request("PUT", "/api/snapshots/2026-02", json_body={"month": "2026-02", "entries": {}, "notes": "upd"})
                r3 = client.request("PUT", "/api/snapshots/2026-03", json_body={"month": "2026-03", "entries": {}})
                self.assertEqual(r1.status_code, 200)
                self.assertEqual(r2.status_code, 200)
                self.assertEqual(r_upd.status_code, 200)
                self.assertEqual(r3.status_code, 400)

            with patch("backend.services.portfolio_service.MAX_YEARLY_RECORDS_PER_WORKSPACE", 2):
                y1 = client.request("PUT", "/api/yearly/2024", json_body={"year": 2024, "capital": 100.0})
                y2 = client.request("PUT", "/api/yearly/2025", json_body={"year": 2025, "capital": 200.0})
                y_upd = client.request("PUT", "/api/yearly/2025", json_body={"year": 2025, "capital": 250.0})
                y3 = client.request("PUT", "/api/yearly/2026", json_body={"year": 2026, "capital": 300.0})
                self.assertEqual(y1.status_code, 200)
                self.assertEqual(y2.status_code, 200)
                self.assertEqual(y_upd.status_code, 200)
                self.assertEqual(y3.status_code, 400)

    def test_m3_logout_revokes_session_token_server_side(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app, client = self._make_app_and_client(tmp, rate_limit=False)
            stolen_cookie = dict(client.cookies)
            self.assertIn("__session", stolen_cookie)

            # Pre-logout token works
            self.assertEqual(client.request("GET", "/api/auth/me").status_code, 200)

            # User clicks logout
            logout_res = client.request("POST", "/api/auth/logout")
            self.assertEqual(logout_res.status_code, 200)

            # Replaying the captured pre-logout cookie on a fresh client MUST fail
            attacker = _AsgiClient(app)
            attacker.cookies = stolen_cookie
            self.assertEqual(attacker.request("GET", "/api/auth/me").status_code, 401)
            self.assertEqual(attacker.request("GET", "/api/accounts").status_code, 401)
            cfg_res = attacker.request("GET", "/api/auth/config")
            self.assertEqual(cfg_res.status_code, 200)
            self.assertFalse(cfg_res.json()["authenticated"])

            # Fresh login issues session_version=2 and works again
            relogin = client.request(
                "POST",
                "/api/auth/dev-login",
                json_body={"email": "sec.tester@example.com", "name": "Sec Tester"},
            )
            self.assertEqual(relogin.status_code, 200)
            self.assertEqual(relogin.json()["user"]["session_version"], 2)
            self.assertEqual(client.request("GET", "/api/auth/me").status_code, 200)


if __name__ == "__main__":
    unittest.main()
