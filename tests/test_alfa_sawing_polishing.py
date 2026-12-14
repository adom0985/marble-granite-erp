import filecmp
import os
import sys
import unittest

import openpyxl
from fastapi.testclient import TestClient

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import auth
import database
import server

SUPPLIER = "شركة ألفا (علي السيوفي وأحمد رضا)"


class AlfaSawingPolishingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(server.app)
        cls.admin_hdr = {"Authorization": f"Bearer {auth.create_auth_token('admin', role='admin')}"}

    def test_01_alfa_supplier_exists_and_statement_totals(self):
        conn = database.get_connection()
        row = conn.execute("SELECT * FROM clients WHERE name = ?", (SUPPLIER,)).fetchone()
        conn.close()
        self.assertIsNotNone(row, "Alfa supplier must exist in clients table")
        self.assertEqual(row["account_type"], "supplier")
        self.assertIn("01286963000", row["phone"])
        self.assertIn("عرب أبو ساعد", row["address"])

        stmt = server.get_client_statement(SUPPLIER)
        self.assertEqual(stmt["account_type"], "supplier")
        inv_nos = [inv["invoice_no"] for inv in stmt["invoices"]]
        self.assertIn("بيان 00388 - لمعة", inv_nos)
        self.assertIn("بيان 00388 - نشر", inv_nos)
        self.assertAlmostEqual(stmt["total_active_invoices"], 48709.86, places=2)
        self.assertAlmostEqual(stmt["total_payments"], 50000.00, places=2)
        self.assertAlmostEqual(stmt["net_remaining"], -1290.14, places=2)

    def test_02_sawing_polishing_calc_meters_and_cm(self):
        payload = {
            "supplier_name": SUPPLIER,
            "length_add_cm": 5,
            "width_add_cm": 5,
            "cubic_factor": 0.033,
            "sawing_price_m3": 1350,
            "polishing_price_m2": 20,
            "tip_amount": 200,
            "items": [
                {"block_no": "D/26", "material_name": "ريشة 2 سم", "qty": 56, "length": 292, "width": 164},
                {"block_no": "AD/25", "material_name": "سيلفيا 3 سم", "qty": 58, "length": 2.95, "width": 1.60},
                {"block_no": "D/22", "material_name": "ريشة 2 سم", "qty": 38, "length": 287, "width": 170},
            ],
        }
        res = self.client.post("/api/tools/sawing-polishing-calc", json=payload, headers=self.admin_hdr)
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        totals = body["totals"]
        self.assertAlmostEqual(totals["polish_area_m2"], 727.3348, places=4)
        self.assertAlmostEqual(totals["polish_total"], 14746.70, places=2)
        self.assertAlmostEqual(totals["saw_area_m2"], 762.3608, places=4)
        self.assertAlmostEqual(totals["saw_cubic_m3"], 25.1579, places=4)
        self.assertAlmostEqual(totals["saw_total"], 33963.16, places=2)
        self.assertAlmostEqual(totals["grand_total"], 48709.86, places=2)

    def test_03_alfa_bundled_excel_and_pdfs_valid(self):
        bundled_dir = os.path.join(ROOT_DIR, "bundled_files", SUPPLIER)
        saw_xlsx = os.path.join(bundled_dir, "2026-12-06 - بيان 00388 - نشر.xlsx")
        pol_pdf = os.path.join(bundled_dir, "2026-12-06 - بيان 00388 - لمعة.pdf")
        saw_pdf = os.path.join(bundled_dir, "2026-12-06 - بيان 00388 - نشر.pdf")
        stmt_pdf = os.path.join(bundled_dir, f"كشف حساب {SUPPLIER}.pdf")

        for p in (saw_xlsx, pol_pdf, saw_pdf, stmt_pdf):
            self.assertTrue(os.path.exists(p), f"Missing exported file: {p}")
            self.assertGreater(os.path.getsize(p), 1000)

        for p in (pol_pdf, saw_pdf, stmt_pdf):
            with open(p, "rb") as f:
                self.assertTrue(f.read(5).startswith(b"%PDF-"), f"Invalid PDF header in {p}")

        wb = openpyxl.load_workbook(saw_xlsx)
        ws = wb.active
        # Row 4 col G must hold numeric cubic meters (9.2757), not =PRODUCT(D4:F4)
        self.assertIsInstance(ws.cell(row=4, column=7).value, (int, float))
        self.assertAlmostEqual(ws.cell(row=4, column=7).value, 9.2757, places=4)
        self.assertEqual(ws.cell(row=4, column=9).value, "=PRODUCT(G4:H4)")

    def test_04_static_and_public_mirror_in_sync(self):
        self.assertTrue(filecmp.cmp(
            os.path.join(ROOT_DIR, "static", "index.html"),
            os.path.join(ROOT_DIR, "public", "index.html"),
            shallow=False,
        ))
        self.assertTrue(filecmp.cmp(
            os.path.join(ROOT_DIR, "static", "app.js"),
            os.path.join(ROOT_DIR, "public", "static", "app.js"),
            shallow=False,
        ))


if __name__ == "__main__":
    unittest.main()
