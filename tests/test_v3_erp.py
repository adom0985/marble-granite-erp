# -*- coding: utf-8 -*-
import os
import sys
import unittest
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR))

from fastapi.testclient import TestClient

import auth
import database
import erp_v3_router as v3
import server


class ErpV3EnterpriseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        database.init_db()
        cls.client = TestClient(server.app)
        cls.admin_token = auth.create_auth_token("admin", role="admin")
        cls.viewer_token = auth.create_auth_token("viewer_test", role="viewer")
        cls.admin_hdr = {"Authorization": f"Bearer {cls.admin_token}"}
        cls.viewer_hdr = {"Authorization": f"Bearer {cls.viewer_token}"}

    def test_01_rbac_enforcement_and_auth_me(self):
        r_me = self.client.get("/api/auth/me", headers=self.admin_hdr)
        self.assertEqual(r_me.status_code, 200)
        self.assertEqual(r_me.json()["role"], "admin")

        # Viewer must be rejected from admin-only endpoints (403)
        r_forbid = self.client.post(
            "/api/accounting/periods/toggle",
            json={"period_ym": "2026-09", "lock": True},
            headers=self.viewer_hdr,
        )
        self.assertEqual(r_forbid.status_code, 403)

    def test_02_blocks_inventory_seeded_and_wastage_lifecycle(self):
        r = self.client.get("/api/inventory/blocks", headers=self.admin_hdr)
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertGreater(body["totals"]["blocks_count"], 10)
        self.assertGreater(len(body["materials_summary"]), 3)

        # Add & delete wastage entry (no leftover test data)
        rw = self.client.post(
            "/api/inventory/wastage",
            json={"block_code": "1.8/4/700", "material_name": "رويال 1.8سم", "qty": 1, "length": 2.08, "width": 0.80, "reason": "شريحة مستبعدة اختبار"},
            headers=self.admin_hdr,
        )
        self.assertEqual(rw.status_code, 200)
        wid = rw.json()["id"]
        self.assertAlmostEqual(rw.json()["area"], 1.664, places=3)

        rd = self.client.delete(f"/api/inventory/wastage/{wid}", headers=self.admin_hdr)
        self.assertEqual(rd.status_code, 200)

    def test_03_client_price_lists_crud(self):
        r = self.client.post(
            "/api/price-lists",
            json={"client_name": "جعفر علي", "material_name": "لافندر 1.8سم", "custom_price": 130.0, "currency": "دينار"},
            headers=self.admin_hdr,
        )
        self.assertEqual(r.status_code, 200)
        rl = self.client.get("/api/price-lists?client_name=جعفر علي", headers=self.admin_hdr)
        self.assertEqual(rl.status_code, 200)
        items = rl.json()
        self.assertTrue(any(x["custom_price"] == 130.0 and x["currency"] == "دينار" for x in items))

    def test_04_accounting_overview_trial_balance_and_aging(self):
        ov = self.client.get("/api/accounting/overview", headers=self.admin_hdr)
        self.assertEqual(ov.status_code, 200)
        data = ov.json()
        self.assertTrue(data["trial_balance"]["balanced"])
        self.assertGreater(data["pnl"]["total_revenue"], 1_000_000)

        ag = self.client.get("/api/accounting/aging", headers=self.admin_hdr)
        self.assertEqual(ag.status_code, 200)
        self.assertTrue(any(c["client_name"] == "الحاج صلاح" for c in ag.json()["clients"]))

        dig = self.client.get("/api/accounting/owner-digest", headers=self.admin_hdr)
        self.assertEqual(dig.status_code, 200)
        self.assertIn("ملخص المالك اليومي", dig.json()["message"])

    def test_05_period_lock_blocks_writes_and_unlocks_cleanly(self):
        # Lock an old test month 2025-01, verify payment blocked (423), then unlock
        r1 = self.client.post(
            "/api/accounting/periods/toggle",
            json={"period_ym": "2025-01", "lock": True, "notes": "test lock"},
            headers=self.admin_hdr,
        )
        self.assertEqual(r1.status_code, 200)
        r_blocked = self.client.post(
            "/api/payments",
            json={"client_name": "الحاج صلاح", "payment_date": "2025-01-10", "amount": 100.0},
            headers=self.admin_hdr,
        )
        self.assertEqual(r_blocked.status_code, 423)

        r2 = self.client.post(
            "/api/accounting/periods/toggle",
            json={"period_ym": "2025-01", "lock": False, "notes": "test unlock"},
            headers=self.admin_hdr,
        )
        self.assertEqual(r2.status_code, 200)

    def test_06_arabic_ai_assistant_anomalies_and_comparator(self):
        # Volakas query
        r_vol = self.client.post(
            "/api/ai/assistant",
            json={"question": "كام باقي على الحاج صلاح في الفولاكوس؟"},
            headers=self.admin_hdr,
        )
        self.assertEqual(r_vol.status_code, 200)
        self.assertIn("273,242.16", r_vol.json()["answer"])
        self.assertIn("outside-statement/pdf", r_vol.json()["action_url"])

        # Anomalies scan
        r_an = self.client.get("/api/ai/anomalies", headers=self.admin_hdr)
        self.assertEqual(r_an.status_code, 200)
        self.assertIn("alerts", r_an.json())

        # Measurement comparator
        r_cmp = self.client.post(
            "/api/tools/compare-measurements",
            json={
                "material_name": "رويال 1.8سم",
                "width_m": 0.80,
                "price_per_m2": 360,
                "computer_text": "10*2.75\n10*2.70",
                "handwritten_text": "300\n302\n298\n198+100",
            },
            headers=self.admin_hdr,
        )
        self.assertEqual(r_cmp.status_code, 200)
        self.assertEqual(r_cmp.json()["suggested_natural_increase_cm"], 25.0)

    def test_07_backup_json_export_and_audit_logs_and_pdf_verification_stamp(self):
        rb = self.client.get("/api/backup/export-json", headers=self.admin_hdr)
        self.assertEqual(rb.status_code, 200)
        snap = rb.json()
        self.assertIn("invoices", snap["tables"])
        self.assertGreater(len(snap["tables"]["invoices"]), 10)

        ra = self.client.get("/api/audit-logs?limit=10", headers=self.admin_hdr)
        self.assertEqual(ra.status_code, 200)
        self.assertGreater(len(ra.json()), 0)

        # Verify PDF includes ALQ- verification stamp
        import pymupdf
        rpdf = self.client.get("/api/invoices/105/export-pdf", headers=self.admin_hdr)
        self.assertEqual(rpdf.status_code, 200)
        doc = pymupdf.open(stream=rpdf.content, filetype="pdf")
        txt = doc[-1].get_text()
        self.assertIn("ALQ-", txt)
        doc.close()


if __name__ == "__main__":
    unittest.main()
