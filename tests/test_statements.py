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

        self.assertEqual(inv['cnt'], 13)
        self.assertEqual(inv['tot'], 1839375.26)

        self.assertEqual(pay['cnt'], 5)
        self.assertEqual(pay['tot'], 783700.00)

        remaining = round(inv['tot'] - pay['tot'], 2)
        self.assertEqual(remaining, 1055675.26)

        # Check outside-account invoice 96 exists under Haj Salah but excluded from balance
        inv_outside = c.execute("SELECT invoice_no, net_amount, status FROM invoices WHERE id = 96").fetchone()
        self.assertEqual(inv_outside['invoice_no'], 'فاتورة 24 / 11')
        self.assertEqual(inv_outside['status'], 'خارج الحساب')
        self.assertEqual(inv_outside['net_amount'], 368020.50)

        # Check new invoice 98 (فاتورة 22 / 11)
        inv_new = c.execute("SELECT invoice_no, net_amount, status FROM invoices WHERE id = 98").fetchone()
        self.assertEqual(inv_new['invoice_no'], 'فاتورة 22 / 11')
        self.assertEqual(inv_new['net_amount'], 110223.40)

        # Check the 4 payments in chronological order
        rows = c.execute("SELECT payment_date, amount_egp FROM client_payments WHERE client_name = 'الحاج صلاح' AND COALESCE(is_outside, 0) = 0 ORDER BY payment_date ASC, id ASC").fetchall()
        self.assertEqual(rows[0]['payment_date'], '2026-10-15')
        self.assertEqual(rows[0]['amount_egp'], 156000.0)

        self.assertEqual(rows[1]['payment_date'], '2026-10-17')
        self.assertEqual(rows[1]['amount_egp'], 5200.0)

        self.assertEqual(rows[2]['payment_date'], '2026-10-20')
        self.assertEqual(rows[2]['amount_egp'], 132500.0)

        self.assertEqual(rows[3]['payment_date'], '2026-11-09')
        self.assertEqual(rows[3]['amount_egp'], 260000.0)

        self.assertEqual(rows[4]['payment_date'], '2026-12-10')
        self.assertEqual(rows[4]['amount_egp'], 230000.0)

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
        self.assertIn("1,839,375.26", text)
        self.assertIn("783,700.00", text)
        self.assertIn("1,055,675.26", text)
        self.assertIn("1,004,242.16", text)
        self.assertIn("956,000.00", text)
        self.assertIn("48,242.16", text)
        self.assertIn("2,843,617.42", text)
        self.assertIn("1,739,700.00", text)
        self.assertIn("1,103,917.42", text)
        self.assertIn("230,000.00", text)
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
        import pymupdf
        import server
        from statement_pdf_generator import generate_outside_account_statement_pdf

        stmt = server.get_client_statement("الحاج صلاح")
        # Main account must remain completely untouched by Volakas outside invoices & payments
        self.assertEqual(stmt["total_active_invoices"], 1839375.26)
        self.assertEqual(stmt["total_payments"], 783700.00)
        self.assertEqual(stmt["net_remaining"], 1055675.26)

        # Separate Volakas outside account
        self.assertEqual(len(stmt["outside_account_invoices"]), 2)
        self.assertEqual(stmt["outside_total_invoices"], 1004242.16)
        self.assertEqual(len(stmt["outside_account_payments"]), 3)
        self.assertEqual(stmt["outside_total_payments"], 956000.00)
        self.assertEqual(stmt["outside_net_remaining"], 48242.16)

        pdf_bytes = generate_outside_account_statement_pdf("الحاج صلاح", conn=self.conn)
        self.assertGreater(len(pdf_bytes), 5000)
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        self.assertEqual(len(doc), 1)
        txt = doc[0].get_text()
        self.assertIn("1,004,242.16", txt)
        self.assertIn("956,000.00", txt)
        self.assertIn("48,242.16", txt)
        doc.close()

if __name__ == "__main__":
    unittest.main()
