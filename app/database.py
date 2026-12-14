import os
import sqlite3
import hashlib
import secrets

from app.paths import DATA_DIR, DB_PATH


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def hash_password(password: str, salt: str | None = None) -> str:
    if salt is None:
        salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        120000,
    ).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, digest = stored.split("$", 1)
    except ValueError:
        return False
    return hash_password(password, salt) == stored


def column_exists(conn, table_name: str, column_name: str) -> bool:
    cur = conn.execute(f"PRAGMA table_info({table_name})")
    cols = cur.fetchall()
    return any(c["name"] == column_name for c in cols)


def add_column_if_missing(conn, table_name: str, column_name: str, column_def: str):
    if not column_exists(conn, table_name, column_name):
        conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_def}")


def init_db():
    os.makedirs(DATA_DIR, exist_ok=True)

    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS customers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        phone TEXT DEFAULT '',
        address TEXT DEFAULT '',
        note TEXT DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS materials (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        category TEXT DEFAULT '',
        color TEXT DEFAULT '',
        unit_price REAL NOT NULL DEFAULT 0,
        unit TEXT NOT NULL DEFAULT '米',
        enabled INTEGER NOT NULL DEFAULT 1,
        note TEXT DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_no TEXT NOT NULL UNIQUE,
        customer_id INTEGER,
        status TEXT NOT NULL DEFAULT '待生产',
        product_type TEXT NOT NULL DEFAULT '三边垭口套',
        material_id INTEGER,
        width_mm INTEGER NOT NULL DEFAULT 0,
        height_mm INTEGER NOT NULL DEFAULT 0,
        wall_thickness_mm INTEGER NOT NULL DEFAULT 0,
        quantity INTEGER NOT NULL DEFAULT 1,
        unit_length_m REAL NOT NULL DEFAULT 0,
        total_length_m REAL NOT NULL DEFAULT 0,
        material_amount REAL NOT NULL DEFAULT 0,
        processing_fee REAL NOT NULL DEFAULT 0,
        installation_fee REAL NOT NULL DEFAULT 0,
        delivery_fee REAL NOT NULL DEFAULT 0,
        other_fee REAL NOT NULL DEFAULT 0,
        discount_amount REAL NOT NULL DEFAULT 0,
        total_amount REAL NOT NULL DEFAULT 0,
        customer_note TEXT DEFAULT '',
        production_note TEXT DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """)

    # 型材规格字段
    add_column_if_missing(conn, "materials", "code", "TEXT DEFAULT ''")
    add_column_if_missing(conn, "materials", "face_view_mm", "INTEGER NOT NULL DEFAULT 26")
    add_column_if_missing(conn, "materials", "package_type", "TEXT NOT NULL DEFAULT '双包'")
    add_column_if_missing(conn, "materials", "main_width_mm", "INTEGER NOT NULL DEFAULT 220")
    add_column_if_missing(conn, "materials", "fit_wall_min_mm", "INTEGER NOT NULL DEFAULT 180")
    add_column_if_missing(conn, "materials", "fit_wall_max_mm", "INTEGER NOT NULL DEFAULT 200")
    add_column_if_missing(conn, "materials", "default_cover_mm", "INTEGER NOT NULL DEFAULT 20")
    add_column_if_missing(conn, "materials", "max_trim_mm", "INTEGER NOT NULL DEFAULT 10")

    # 订单业务字段
    add_column_if_missing(conn, "orders", "face_view_mm", "INTEGER NOT NULL DEFAULT 26")
    add_column_if_missing(conn, "orders", "package_type", "TEXT NOT NULL DEFAULT '双包'")
    add_column_if_missing(conn, "orders", "matched_main_width_mm", "INTEGER NOT NULL DEFAULT 0")
    add_column_if_missing(conn, "orders", "dimension_type", "TEXT NOT NULL DEFAULT '内口含筋'")
    add_column_if_missing(conn, "orders", "issue_state", "TEXT NOT NULL DEFAULT '已出单'")
    add_column_if_missing(conn, "orders", "delivery_date", "TEXT DEFAULT ''")
    add_column_if_missing(conn, "orders", "unit_price_snapshot", "REAL NOT NULL DEFAULT 0")

    conn.commit()
    conn.close()
