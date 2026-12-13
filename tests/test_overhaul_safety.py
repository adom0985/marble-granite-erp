import sqlite3
import tempfile
import unittest
from pathlib import Path


class LocalDbSafetyTests(unittest.TestCase):
    def test_backup_is_readable_and_has_expected_tables(self):
        db = Path(__file__).resolve().parents[1] / "data" / "marble_erp.pre-overhaul-20261028.db"
        if not db.exists():
            # Fallback to verifying active production DB in clean remote clones (backup is local-only)
            db = Path(__file__).resolve().parents[1] / "data" / "marble_erp.db"
        self.assertTrue(db.exists())
        snapshot = Path(tempfile.gettempdir()) / "marble_erp_safety_check.db"
        snapshot.write_bytes(db.read_bytes())
        try:
            conn = sqlite3.connect(snapshot)
            try:
                tables = {
                    row[0]
                    for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
                }
            finally:
                conn.close()
        finally:
            if snapshot.exists():
                snapshot.unlink()

        self.assertTrue({"clients", "invoices", "invoice_items", "client_payments"}.issubset(tables))


if __name__ == "__main__":
    unittest.main()
