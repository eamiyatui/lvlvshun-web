"""Versioned, idempotent database migrations for LvLvShun."""

from collections.abc import Callable

from app.database import get_conn


Migration = tuple[int, str, Callable]


def _columns(conn, table: str) -> set[str]:
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _add_columns(conn, table: str, additions: dict[str, str]) -> None:
    existing = _columns(conn, table)
    for name, definition in additions.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def _migration_001_users(conn) -> None:
    _add_columns(conn, "users", {
        "display_name": "TEXT DEFAULT ''",
        "role": "TEXT DEFAULT 'user'",
        "expires_at": "TEXT DEFAULT ''",
        "is_active": "INTEGER NOT NULL DEFAULT 1",
        "updated_at": "TEXT DEFAULT ''",
    })
    conn.execute("CREATE INDEX IF NOT EXISTS idx_users_role_active ON users(role, is_active)")


def _migration_002_materials_and_orders(conn) -> None:
    _add_columns(conn, "materials", {
        "material_scope": "TEXT NOT NULL DEFAULT 'yakuotao'",
        "process_price": "REAL NOT NULL DEFAULT 0",
        "color_prices_json": "TEXT NOT NULL DEFAULT '{}'",
        "color_price_mode": "TEXT NOT NULL DEFAULT 'absolute'",
    })
    _add_columns(conn, "orders", {"printed_at": "TEXT DEFAULT ''"})
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_materials_scope_enabled "
        "ON materials(material_scope, enabled)"
    )


def _migration_003_customer_drawing_prices(conn) -> None:
    _add_columns(conn, "customers", {
        "is_special_drawing_customer": "INTEGER NOT NULL DEFAULT 0",
        "drawing_board_material_price": "REAL NOT NULL DEFAULT 0",
        "drawing_grid_material_price": "REAL NOT NULL DEFAULT 0",
        "drawing_board_process_price": "REAL NOT NULL DEFAULT 0",
        "drawing_grid_process_price": "REAL NOT NULL DEFAULT 0",
        "drawing_material_prices_json": "TEXT NOT NULL DEFAULT '{}'",
    })


def _migration_004_drawing_orders(conn) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS drawing_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_no TEXT NOT NULL UNIQUE,
            customer_id INTEGER NOT NULL DEFAULT 0,
            shop_name TEXT DEFAULT '',
            material_name TEXT DEFAULT '',
            color_name TEXT DEFAULT '',
            global_remark TEXT DEFAULT '',
            red_remark TEXT DEFAULT '',
            quantity INTEGER NOT NULL DEFAULT 0,
            total_amount REAL NOT NULL DEFAULT 0,
            client_total_amount REAL NOT NULL DEFAULT 0,
            calculated_total_amount REAL NOT NULL DEFAULT 0,
            price_audit_status TEXT NOT NULL DEFAULT 'legacy',
            schema_version INTEGER NOT NULL DEFAULT 1,
            price_detail_json TEXT NOT NULL DEFAULT '[]',
            drawing_json TEXT NOT NULL DEFAULT '{}',
            image_file TEXT NOT NULL DEFAULT '',
            created_by TEXT DEFAULT '',
            printed_at TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    _add_columns(conn, "drawing_orders", {
        "customer_id": "INTEGER NOT NULL DEFAULT 0",
        "printed_at": "TEXT DEFAULT ''",
        "client_total_amount": "REAL NOT NULL DEFAULT 0",
        "calculated_total_amount": "REAL NOT NULL DEFAULT 0",
        "price_audit_status": "TEXT NOT NULL DEFAULT 'legacy'",
        "schema_version": "INTEGER NOT NULL DEFAULT 1",
    })
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_drawing_orders_created "
        "ON drawing_orders(created_at DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_drawing_orders_customer "
        "ON drawing_orders(customer_id)"
    )


def _migration_005_customer_archive(conn) -> None:
    _add_columns(conn, "customers", {
        "is_active": "INTEGER NOT NULL DEFAULT 1",
    })
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_customers_active_name "
        "ON customers(is_active, name)"
    )


def _migration_006_order_snapshots(conn) -> None:
    _add_columns(conn, "orders", {
        "customer_name_snapshot": "TEXT NOT NULL DEFAULT ''",
        "customer_phone_snapshot": "TEXT NOT NULL DEFAULT ''",
        "customer_address_snapshot": "TEXT NOT NULL DEFAULT ''",
        "material_code_snapshot": "TEXT NOT NULL DEFAULT ''",
        "material_name_snapshot": "TEXT NOT NULL DEFAULT ''",
        "material_color_snapshot": "TEXT NOT NULL DEFAULT ''",
        "material_unit_snapshot": "TEXT NOT NULL DEFAULT ''",
    })
    conn.execute("""
        UPDATE orders
        SET customer_name_snapshot = COALESCE(
                NULLIF(customer_name_snapshot, ''),
                (SELECT name FROM customers WHERE customers.id = orders.customer_id),
                ''
            ),
            customer_phone_snapshot = COALESCE(
                NULLIF(customer_phone_snapshot, ''),
                (SELECT phone FROM customers WHERE customers.id = orders.customer_id),
                ''
            ),
            customer_address_snapshot = COALESCE(
                NULLIF(customer_address_snapshot, ''),
                (SELECT address FROM customers WHERE customers.id = orders.customer_id),
                ''
            ),
            material_code_snapshot = COALESCE(
                NULLIF(material_code_snapshot, ''),
                (SELECT code FROM materials WHERE materials.id = orders.material_id),
                ''
            ),
            material_name_snapshot = COALESCE(
                NULLIF(material_name_snapshot, ''),
                (SELECT name FROM materials WHERE materials.id = orders.material_id),
                ''
            ),
            material_color_snapshot = COALESCE(
                NULLIF(material_color_snapshot, ''),
                (SELECT color FROM materials WHERE materials.id = orders.material_id),
                ''
            ),
            material_unit_snapshot = COALESCE(
                NULLIF(material_unit_snapshot, ''),
                (SELECT unit FROM materials WHERE materials.id = orders.material_id),
                ''
            )
    """)


def _migration_007_material_pricing_rules(conn) -> None:
    _add_columns(conn, "materials", {
        "size_limit_mm": "REAL NOT NULL DEFAULT 0",
        "size_extra_price": "REAL NOT NULL DEFAULT 0",
        "horn_pair_price": "REAL NOT NULL DEFAULT 0",
        "assembly_price": "REAL NOT NULL DEFAULT 0",
    })
    conn.execute("""
        UPDATE materials
        SET unit = CASE unit
            WHEN '元/张' THEN '张'
            WHEN '元/米' THEN '米'
            WHEN '元/支' THEN '支'
            WHEN '元/对' THEN '对'
            ELSE unit
        END
    """)
    conn.execute("""
        UPDATE materials
        SET size_limit_mm = 570, size_extra_price = 22
        WHERE code = 'DRAW-BOARD-8MM-SMALL' OR name = '8MM铝塑小板'
    """)
    conn.execute("""
        UPDATE materials
        SET horn_pair_price = 38
        WHERE code = 'DRAW-GRID-13' OR name = '13*13格条'
    """)
    conn.execute("""
        UPDATE materials
        SET assembly_price = 60
        WHERE code = 'DRAW-4016-GQ' OR name = '4016光启'
    """)


def _migration_008_customer_payments(conn) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS customer_payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL,
            amount REAL NOT NULL CHECK(amount > 0),
            received_on TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            created_by TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY(customer_id) REFERENCES customers(id)
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_customer_payments_customer_date "
        "ON customer_payments(customer_id, received_on DESC)"
    )


def _migration_009_payment_allocation_fields(conn) -> None:
    _add_columns(conn, "customer_payments", {
        "payment_method": "TEXT NOT NULL DEFAULT ''",
        "target_business": "TEXT NOT NULL DEFAULT ''",
        "target_order_id": "INTEGER NOT NULL DEFAULT 0",
    })
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_customer_payments_target "
        "ON customer_payments(target_business, target_order_id)"
    )


MIGRATIONS: tuple[Migration, ...] = (
    (1, "users_auth_columns", _migration_001_users),
    (2, "materials_and_orders_columns", _migration_002_materials_and_orders),
    (3, "customer_drawing_prices", _migration_003_customer_drawing_prices),
    (4, "drawing_order_contract", _migration_004_drawing_orders),
    (5, "customer_archive", _migration_005_customer_archive),
    (6, "order_snapshots", _migration_006_order_snapshots),
    (7, "material_pricing_rules", _migration_007_material_pricing_rules),
    (8, "customer_payments", _migration_008_customer_payments),
    (9, "payment_allocation_fields", _migration_009_payment_allocation_fields),
)


def run_migrations() -> list[int]:
    """Apply pending migrations and return the applied version numbers."""
    conn = get_conn()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()

    applied = {
        row["version"]
        for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
    }
    completed: list[int] = []
    try:
        for version, name, migration in MIGRATIONS:
            if version in applied:
                continue
            conn.execute("BEGIN IMMEDIATE")
            migration(conn)
            conn.execute(
                "INSERT INTO schema_migrations(version, name) VALUES (?, ?)",
                (version, name),
            )
            conn.commit()
            completed.append(version)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return completed
