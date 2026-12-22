"""Tests for demo user provisioning/seeding and workspace hide_monetary_values setting."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from backend.config import Settings
from backend.db.local_store import LocalDocumentStore
from backend.main import create_app
from scripts.seed_demo_user import DEFAULT_DEMO_EMAIL, seed_demo_workspace
from tests.test_app import _AsgiClient


class DemoAndPrivacyTestCase(unittest.TestCase):
    def test_demo_seed_adoption_isolation_and_privacy_toggle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root_store = LocalDocumentStore(Path(tmp))
            summary = seed_demo_workspace(root_store, email=DEFAULT_DEMO_EMAIL)

            self.assertEqual(summary["email"], DEFAULT_DEMO_EMAIL)
            self.assertTrue(summary["is_demo"])
            self.assertEqual(summary["accounts_total"], 10)
            self.assertEqual(summary["accounts_active"], 7)
            self.assertEqual(summary["accounts_inactive"], 3)
            self.assertEqual(summary["months_seeded"], 24)
            self.assertEqual(summary["years_seeded"], 12)
            self.assertEqual(summary["first_month"], "2025-01")
            self.assertEqual(summary["latest_month"], "2026-12")
            self.assertEqual(summary["first_year"], 2015)
            self.assertEqual(summary["latest_year"], 2026)

            cfg = Settings(
                db_backend="local",
                local_data_dir=Path(tmp),
                access_mode="open",
                dev_auth_bypass=True,
                cookie_secure=False,
                rate_limit_enabled=False,
            )
            app = create_app(cfg=cfg, store=root_store)

            # 1. Demo user logs in -> adopts pre-seeded workspace with is_demo=True
            demo_client = _AsgiClient(app)
            login_demo = demo_client.request(
                "POST",
                "/api/auth/dev-login",
                json_body={"email": DEFAULT_DEMO_EMAIL, "name": "Demo Capital"},
            )
            self.assertEqual(login_demo.status_code, 200)
            demo_ws = login_demo.json()["workspace"]
            self.assertEqual(demo_ws["id"], summary["workspace_id"])
            self.assertTrue(demo_ws["is_demo"])
            self.assertFalse(demo_ws["hide_monetary_values"])

            # Verify full seeded data & analytics bundle are accessible
            bundle_res = demo_client.request("GET", "/api/analytics/bundle")
            self.assertEqual(bundle_res.status_code, 200)
            bundle = bundle_res.json()
            self.assertEqual(bundle["monthly_series"]["count"], 24)
            real_years = [
                y for y in bundle["yearly_series"]["items"] if not y.get("is_projection")
            ]
            self.assertEqual(len(real_years), 12)
            self.assertGreater(bundle["overview"]["stats"]["negative_months"], 0)
            self.assertGreater(bundle["overview"]["stats"]["positive_months"], 0)

            accts_res = demo_client.request("GET", "/api/accounts?include_inactive=true")
            self.assertEqual(accts_res.status_code, 200)
            accts = accts_res.json()["items"]
            self.assertEqual(len(accts), 10)
            self.assertEqual(sum(1 for a in accts if a["is_active"]), 7)
            self.assertEqual(sum(1 for a in accts if not a["is_active"]), 3)

            # 2. Regular user logs in -> gets clean non-demo workspace, isolated from demo
            user_client = _AsgiClient(app)
            login_user = user_client.request(
                "POST",
                "/api/auth/dev-login",
                json_body={"email": "viniciusmayer@gmail.com", "name": "Vinicius"},
            )
            self.assertEqual(login_user.status_code, 200)
            user_ws = login_user.json()["workspace"]
            self.assertFalse(user_ws["is_demo"])
            self.assertFalse(user_ws["hide_monetary_values"])
            self.assertNotEqual(user_ws["id"], demo_ws["id"])

            # 3. Toggle hide_monetary_values on regular user's portfolio
            patch_on = user_client.request(
                "PATCH",
                "/api/workspace",
                json_body={"hide_monetary_values": True},
            )
            self.assertEqual(patch_on.status_code, 200)
            patch_on_data = patch_on.json()
            self.assertTrue(patch_on_data["workspace"]["hide_monetary_values"])
            self.assertFalse(patch_on_data["workspace"]["is_demo"])
            # Toggling presentation privacy should not trigger heavy analytics recomputation
            self.assertIsNone(patch_on_data["analytics_run"])

            # Persisted across GET /api/workspace and /api/auth/config
            ws_get = user_client.request("GET", "/api/workspace").json()["workspace"]
            self.assertTrue(ws_get["hide_monetary_values"])
            auth_cfg = user_client.request("GET", "/api/auth/config").json()
            self.assertTrue(auth_cfg["workspace"]["hide_monetary_values"])
            self.assertFalse(auth_cfg["workspace"]["is_demo"])

            # Updating name preserves hide_monetary_values=True
            patch_name = user_client.request(
                "PATCH",
                "/api/workspace",
                json_body={"name": "Meu Portfólio Real"},
            )
            self.assertEqual(patch_name.status_code, 200)
            self.assertTrue(patch_name.json()["workspace"]["hide_monetary_values"])

            # Toggle back off
            patch_off = user_client.request(
                "PATCH",
                "/api/workspace",
                json_body={"hide_monetary_values": False},
            )
            self.assertEqual(patch_off.status_code, 200)
            self.assertFalse(patch_off.json()["workspace"]["hide_monetary_values"])


if __name__ == "__main__":
    unittest.main()
