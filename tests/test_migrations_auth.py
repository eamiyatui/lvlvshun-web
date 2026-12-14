import os
import tempfile
import unittest

from app import database
from app.auth import authenticate_user, ensure_login_accounts
from app.database import get_conn, hash_password, init_db
from app.migrations import (
    MIGRATIONS,
    _migration_006_order_snapshots,
    _migration_007_material_pricing_rules,
    _migration_008_customer_payments,
    _migration_009_payment_allocation_fields,
    run_migrations,
)


class MigrationAndAuthTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.old_path = database.DB_PATH
        database.DB_PATH = os.path.join(self.temp_dir.name, "test.sqlite3")
        init_db()
        run_migrations()

    def tearDown(self):
        database.DB_PATH = self.old_path
        self.temp_dir.cleanup()

    def test_migrations_are_idempotent(self):
        self.assertEqual(run_migrations(), [])
        conn = get_conn()
        versions = conn.execute("SELECT version FROM schema_migrations").fetchall()
        conn.close()
        self.assertEqual(len(versions), len(MIGRATIONS))

    def test_account_initializer_preserves_admin_and_disables_trial(self):
        conn = get_conn()
        admin_hash = hash_password("admin-pass")
        conn.execute("""
            INSERT INTO users(username, password_hash, display_name, role, expires_at,
                              is_active, created_at, updated_at)
            VALUES ('总管理员', ?, '总管理员', 'admin', '', 1, '', '')
        """, (admin_hash,))
        conn.execute("""
            INSERT INTO users(username, password_hash, display_name, role, expires_at,
                              is_active, created_at, updated_at)
            VALUES ('测试账户', ?, '测试账户', 'trial', '', 1, '', '')
        """, (hash_password("trial-pass"),))
        conn.commit()
        conn.close()

        ensure_login_accounts()
        conn = get_conn()
        admin = conn.execute("SELECT * FROM users WHERE role='admin'").fetchone()
        trial = conn.execute("SELECT * FROM users WHERE role='trial'").fetchone()
        conn.close()
        self.assertEqual(admin["password_hash"], admin_hash)
        self.assertEqual(trial["is_active"], 0)
        self.assertIsNotNone(authenticate_user("总管理员", "admin-pass")[0])
        self.assertIsNone(authenticate_user("测试账户", "trial-pass")[0])

    def test_order_snapshots_and_material_rules_backfill(self):
        conn = get_conn()
        customer_id = conn.execute("""
            INSERT INTO customers(name, phone, address, created_at, updated_at)
            VALUES ('历史客户', '13800000000', '历史地址', '', '')
        """).lastrowid
        material_id = conn.execute("""
            INSERT INTO materials(code, name, unit, created_at, updated_at)
            VALUES ('DRAW-GRID-13', '13*13格条', '元/米', '', '')
        """).lastrowid
        order_id = conn.execute("""
            INSERT INTO orders(order_no, customer_id, material_id, created_at, updated_at)
            VALUES ('SNAPSHOT-1', ?, ?, '', '')
        """, (customer_id, material_id)).lastrowid
        _migration_006_order_snapshots(conn)
        _migration_007_material_pricing_rules(conn)
        order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        material = conn.execute("SELECT * FROM materials WHERE id = ?", (material_id,)).fetchone()
        conn.close()
        self.assertEqual(order["customer_name_snapshot"], "历史客户")
        self.assertEqual(order["material_name_snapshot"], "13*13格条")
        self.assertEqual(material["unit"], "米")
        self.assertEqual(material["horn_pair_price"], 38)

    def test_customer_payment_migration_is_repeatable(self):
        conn = get_conn()
        _migration_008_customer_payments(conn)
        _migration_008_customer_payments(conn)
        _migration_009_payment_allocation_fields(conn)
        _migration_009_payment_allocation_fields(conn)
        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(customer_payments)").fetchall()
        }
        indexes = {
            row["name"]
            for row in conn.execute("PRAGMA index_list(customer_payments)").fetchall()
        }
        conn.close()
        self.assertTrue({
            "customer_id", "amount", "received_on", "note",
            "payment_method", "target_business", "target_order_id",
        } <= columns)
        self.assertIn("idx_customer_payments_customer_date", indexes)
        self.assertIn("idx_customer_payments_target", indexes)


if __name__ == "__main__":
    unittest.main()
