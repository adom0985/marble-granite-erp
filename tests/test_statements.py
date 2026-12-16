# -*- coding: utf-8 -*-
import unittest
import sqlite3
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "data", "marble_erp.db")

class StatementVerificationTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(DB_PATH)
        self.conn.row_factory = sqlite3.Row

    def tearDown(self):
        self.conn.close()

    def test_haj_salah_statement(self):
        c = self.conn.cursor()
        inv = c.execute("SELECT COUNT(*) cnt, ROUND(SUM(net_amount), 2) tot FROM invoices WHERE client_name = 'الحاج صلاح' AND status NOT IN ('متقفلة (أرشيف قديم)', 'خارج الحساب')").fetchone()
        pay = c.execute("SELECT COUNT(*) cnt, ROUND(SUM(amount_egp), 2) tot FROM client_payments WHERE client_name = 'الحاج صلاح' AND COALESCE(is_outside, 0) = 0").fetchone()

        self.assertEqual(inv['cnt'], 15)
        self.assertEqual(inv['tot'], 2843617.42)

        self.assertEqual(pay['cnt'], 9)
        self.assertEqual(pay['tot'], 1969700.00)

        remaining = round(inv['tot'] - pay['tot'], 2)
        self.assertEqual(remaining, 873917.42)

        # Check Volakas invoices 96 and 105 are unified into main account
        inv_v1 = c.execute("SELECT invoice_no, net_amount, status FROM invoices WHERE id = 96").fetchone()
        self.assertEqual(inv_v1['invoice_no'], 'فاتورة 24 / 11')
        self.assertEqual(inv_v1['status'], 'معتمدة')
        self.assertEqual(inv_v1['net_amount'], 368020.50)

        # Check all 9 payments match exact ledger dates & amounts
        rows = c.execute("SELECT payment_date, amount_egp FROM client_payments WHERE client_name = 'الحاج صلاح' AND COALESCE(is_outside, 0) = 0 ORDER BY payment_date ASC, id ASC").fetchall()
        expected_pays = [
            ('2026-10-12', 156000.0),
            ('2026-10-17', 5200.0),
            ('2026-10-22', 132500.0),
            ('2026-11-08', 260000.0),
            ('2026-12-05', 508000.0),
            ('2026-12-05', 453000.0),
            ('2026-12-09', 23000.0),
            ('2026-12-09', 207000.0),
            ('2026-12-15', 225000.0),
        ]
        self.assertEqual([(r['payment_date'], r['amount_egp']) for r in rows], expected_pays)

    def test_sadeeq_gaafar_statement(self):
        c = self.conn.cursor()
        inv = c.execute("SELECT COUNT(*) cnt, ROUND(SUM(net_amount), 2) tot FROM invoices WHERE client_name = 'صديق جعفر'").fetchone()
        pay = c.execute("SELECT COUNT(*) cnt, ROUND(SUM(amount_egp), 2) tot FROM client_payments WHERE client_name = 'صديق جعفر'").fetchone()

        self.assertEqual(inv['cnt'], 6)
        self.assertEqual(inv['tot'], 640781.00)

        self.assertEqual(pay['cnt'], 7)
        self.assertEqual(pay['tot'], 590000.00)

        remaining = round(inv['tot'] - pay['tot'], 2)
        self.assertEqual(remaining, 50781.00)

        # Check last payment is 100,000
        last_pay = c.execute("SELECT payment_date, amount_egp FROM client_payments WHERE client_name = 'صديق جعفر' ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(last_pay['amount_egp'], 100000.0)

    def test_eissa_statement(self):
        c = self.conn.cursor()
        inv = c.execute("SELECT COUNT(*) cnt, ROUND(SUM(net_amount), 2) tot FROM invoices WHERE client_name = 'عيسى'").fetchone()
        pay = c.execute("SELECT COUNT(*) cnt, ROUND(SUM(amount_egp), 2) tot FROM client_payments WHERE client_name = 'عيسى'").fetchone()

        self.assertEqual(inv['cnt'], 4)
        self.assertEqual(inv['tot'], 306173.50)

        self.assertEqual(pay['cnt'], 2)
        self.assertEqual(pay['tot'], 124000.00)

        remaining = round(inv['tot'] - pay['tot'], 2)
        self.assertEqual(remaining, 182173.50)

    def test_haj_salah_pdf_statement_generation(self):
        import fitz
        from statement_pdf_generator import generate_client_statement_pdf

        pdf_bytes = generate_client_statement_pdf("الحاج صلاح", conn=self.conn)
        self.assertGreater(len(pdf_bytes), 5000)

        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        self.assertEqual(len(doc), 2)
        text = "\n".join(page.get_text() for page in doc)
        self.assertIn("2,843,617.42", text)
        self.assertIn("1,969,700.00", text)
        self.assertIn("873,917.42", text)
        self.assertIn("508,000.00", text)
        self.assertIn("453,000.00", text)
        doc.close()

    def test_eissa_pdf_statement_generation(self):
        import fitz
        from statement_pdf_generator import generate_client_statement_pdf

        pdf_bytes = generate_client_statement_pdf("عيسى", conn=self.conn)
        self.assertGreater(len(pdf_bytes), 5000)

        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        self.assertEqual(len(doc), 1)
        text = doc[0].get_text()
        self.assertIn("306,173.50", text)
        self.assertIn("124,000.00", text)
        self.assertIn("182,173.50", text)
        doc.close()

    def test_mostafa_sheikhon_statement(self):
        c = self.conn.cursor()
        inv = c.execute("SELECT COUNT(*) cnt, ROUND(SUM(net_amount), 2) tot FROM invoices WHERE client_name = 'مصطفى شيخون' AND status NOT IN ('متقفلة (أرشيف قديم)', 'خارج الحساب')").fetchone()
        pay = c.execute("SELECT COUNT(*) cnt, ROUND(COALESCE(SUM(amount_egp), 0), 2) tot FROM client_payments WHERE client_name = 'مصطفى شيخون'").fetchone()

        self.assertEqual(inv['cnt'], 3)
        self.assertEqual(inv['tot'], 255228.79)
        self.assertEqual(pay['cnt'], 1)
        self.assertEqual(pay['tot'], 50000.0)

        import pymupdf
        from statement_pdf_generator import generate_client_statement_pdf
        pdf_bytes = generate_client_statement_pdf("مصطفى شيخون", conn=self.conn)
        self.assertGreater(len(pdf_bytes), 5000)
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        self.assertEqual(len(doc), 1)
        pdf_text = doc[0].get_text()
        self.assertIn("27,216.00", pdf_text)
        self.assertIn("99,360.40", pdf_text)
        self.assertIn("128,652.39", pdf_text)
        self.assertIn("255,228.79", pdf_text)
        self.assertIn("50,000.00", pdf_text)
        self.assertIn("205,228.79", pdf_text)
        doc.close()

    def test_archived_clients_hidden_from_website(self):
        import server
        visible_clients = {cl["name"] for cl in server.get_clients()}
        self.assertNotIn("أحمد رضا", visible_clients)
        self.assertNotIn("أدهم", visible_clients)
        self.assertIn("مصطفى شيخون", visible_clients)

        visible_invs = {inv["client_name"] for inv in server.get_invoices()}
        self.assertNotIn("أحمد رضا", visible_invs)
        self.assertNotIn("أدهم", visible_invs)

        stats = server.get_dashboard_stats()
        recent_names = {inv["client_name"] for inv in stats["recent_invoices"]}
        self.assertNotIn("أحمد رضا", recent_names)
        self.assertNotIn("أدهم", recent_names)

        # Ensure records are safely preserved in DB as archived
        rows = self.conn.execute("SELECT name, account_type FROM clients WHERE name IN ('أحمد رضا', 'أدهم')").fetchall()
        self.assertEqual({r["name"]: r["account_type"] for r in rows}, {"أحمد رضا": "archived", "أدهم": "archived"})


    def test_haj_salah_volakas_outside_account(self):
        import server

        stmt = server.get_client_statement("الحاج صلاح")
        # All Haj Salah invoices (including Volakas) and 9 payments are unified into main account
        self.assertEqual(stmt["total_active_invoices"], 2843617.42)
        self.assertEqual(stmt["total_payments"], 1969700.00)
        self.assertEqual(stmt["net_remaining"], 873917.42)
        self.assertEqual(len(stmt["outside_account_invoices"]), 0)
        self.assertEqual(len(stmt["outside_account_payments"]), 0)
        self.assertEqual(stmt["outside_total_invoices"], 0)
        self.assertEqual(stmt["outside_total_payments"], 0)
        self.assertEqual(stmt["outside_net_remaining"], 0)

if __name__ == "__main__":
    unittest.main()
