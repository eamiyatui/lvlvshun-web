from datetime import date, datetime, timedelta
import base64
import io
import json
import os
import re
import secrets
from urllib.parse import quote, quote_plus

from fastapi import FastAPI, Request, Form, Query
from fastapi.responses import HTMLResponse, RedirectResponse, PlainTextResponse, JSONResponse, FileResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from app.auth import (
    authenticate_user,
    ensure_login_accounts,
    get_login_user,
    get_session_secret,
    redirect_login,
    require_login,
    start_user_session,
)
from app.database import get_conn, init_db
from app.drawing_domain import (
    DRAWING_SCHEMA_VERSION,
    DrawingValidationError,
    build_glass_items_from_drawing,
    normalize_drawing_payload,
)
from app.drawing_pricing import calculate_drawing_price
from app.finance_ledger import build_finance_ledger, summarize_finance
from app.migrations import run_migrations
from app.order_archive import (
    group_customer_orders,
    group_orders_by_calendar,
    summarize_today,
)
from app.paths import DATA_DIR, DRAWING_IMAGE_DIR, STATIC_DIR, TEMPLATE_DIR


app = FastAPI(title="铝铝顺")
app.add_middleware(SessionMiddleware, secret_key=get_session_secret())

templates = Jinja2Templates(directory=TEMPLATE_DIR)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

PRODUCT_TYPES = ["三边垭口套", "单边垭口套", "双边垭口套", "四边垭口套"]
DRAWING_DEFAULT_PRICES = {
    "board_material_price": 215.0,
    "grid_material_price": 6.0,
    "board_process_price": 50.0,
    "grid_process_price": 25.0,
}
SMALL_BOARD_COLOR_EXTRA_PRICE = 5.0
GLASS_INSET_MM = 1.5
DRAWING_COLOR_NAMES = [
    "矿瓷黑",
    "法兰白",
    "中古风",
    "烟熏胡桃木",
    "日式原木",
    "柯布耶西黄",
    "柯布耶西红",
    "柯布耶西蓝",
]
DRAWING_MATERIAL_SEEDS = [
    {
        "code": "DRAW-BOARD-8MM-LARGE",
        "legacy_codes": ["DRAW-BOARD-8MM"],
        "name": "8MM铝塑大版",
        "dw_kind": "board",
        "unit": "张",
        "unit_price": 215.0,
        "process_price": 50.0,
    },
    {
        "code": "DRAW-BOARD-8MM-SMALL",
        "legacy_codes": [],
        "name": "8MM铝塑小板",
        "dw_kind": "board",
        "unit": "张",
        "unit_price": 8.0,
        "process_price": 30.0,
        "small_board": True,
        "size_limit_mm": 570.0,
        "size_extra_price": 22.0,
    },
    {
        "code": "DRAW-GRID-13",
        "legacy_codes": [],
        "name": "13*13格条",
        "dw_kind": "grid",
        "unit": "米",
        "unit_price": 6.0,
        "process_price": 25.0,
        "horn_pair_price": 38.0,
    },
    {
        "code": "DRAW-GRID-TRI",
        "legacy_codes": [],
        "name": "三角菱形格条",
        "dw_kind": "grid",
        "unit": "米",
        "unit_price": 6.0,
        "process_price": 25.0,
    },
    {
        "code": "DRAW-GRID-EURO",
        "legacy_codes": [],
        "name": "欧式格条",
        "dw_kind": "grid",
        "unit": "米",
        "unit_price": 6.0,
        "process_price": 25.0,
    },
    {
        "code": "DRAW-EDGE-25",
        "legacy_codes": [],
        "name": "25内带边",
        "dw_kind": "frame",
        "unit": "支",
        "unit_price": 0.0,
        "process_price": 0.0,
    },
    {
        "code": "DRAW-4016-GQ",
        "legacy_codes": [],
        "name": "4016光启",
        "dw_kind": "fixed",
        "unit": "支",
        "unit_price": 80.0,
        "process_price": 120.0,
        "assembly_price": 60.0,
    },
]
@app.on_event("startup")
def startup():
    init_db()
    run_migrations()
    ensure_material_catalog()
    ensure_login_accounts()


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_plus_10() -> str:
    return (datetime.now() + timedelta(days=10)).strftime("%Y-%m-%d")


def to_int(value, default=0):
    try:
        return int(value)
    except Exception:
        return default


def to_float(value, default=0.0):
    try:
        if value is None or value == "":
            return default
        return float(value)
    except Exception:
        return default


def make_order_no():
    return "LLS" + datetime.now().strftime("%Y%m%d%H%M%S") + str(secrets.randbelow(900) + 100)


def calc_length_m(product_type: str, width_mm: int, height_mm: int) -> float:
    width_mm = max(to_int(width_mm), 0)
    height_mm = max(to_int(height_mm), 0)

    if product_type == "单边垭口套":
        length_mm = height_mm
    elif product_type == "双边垭口套":
        length_mm = height_mm * 2
    elif product_type == "四边垭口套":
        length_mm = height_mm * 2 + width_mm * 2
    else:
        length_mm = height_mm * 2 + width_mm

    return round(length_mm / 1000, 3)


def calc_order(product_type, width_mm, height_mm, quantity, unit_price):
    quantity = max(to_int(quantity, 1), 1)
    unit_price = max(to_float(unit_price), 0)

    unit_length_m = calc_length_m(product_type, width_mm, height_mm)
    total_length_m = round(unit_length_m * quantity, 3)
    material_amount = round(total_length_m * unit_price, 2)
    total_amount = material_amount

    return {
        "unit_length_m": unit_length_m,
        "total_length_m": total_length_m,
        "material_amount": material_amount,
        "total_amount": total_amount,
    }


def make_drawing_order_no():
    return "DT" + datetime.now().strftime("%Y%m%d%H%M%S") + str(secrets.randbelow(900) + 100)


def ensure_drawing_order_tables():
    os.makedirs(DRAWING_IMAGE_DIR, exist_ok=True)




def drawing_category_label(kind: str) -> str:
    mapping = {
        "board": "DW板材",
        "grid": "DW格条",
        "frame": "DW外框",
        "fixed": "DW固定",
    }
    return mapping.get((kind or "").strip(), "DW板材")


def infer_drawing_material_kind_from_values(name="", code="", category="") -> str:
    text = f"{name or ''} {code or ''} {category or ''}".lower()
    raw = f"{name or ''} {code or ''} {category or ''}"
    if "固定" in raw or "4016" in raw or "光启" in raw or "dw固定" in text:
        return "fixed"
    if "外框" in raw or "25内带边" in raw or "dw外框" in text:
        return "frame"
    if "格条" in raw or "grid" in text or "dw格条" in text:
        return "grid"
    return "board"


def infer_drawing_material_kind(row) -> str:
    return infer_drawing_material_kind_from_values(row["name"], row["code"], row["category"])


def is_small_board_name(name: str) -> bool:
    return "小板" in (name or "")


def drawing_color_price_map_for_kind(color_prices_text, fallback_price=0, kind="board", name=""):
    raw_map = color_price_map_from_text(color_prices_text, 0)
    colors = list(DRAWING_COLOR_NAMES)
    for color in raw_map.keys():
        if color and color not in colors:
            colors.append(color)

    if kind == "board" and is_small_board_name(name) and not (color_prices_text or "").strip():
        prices = {}
        for color in colors:
            if color in {"矿瓷黑", "法兰白"}:
                prices[color] = 0
            else:
                prices[color] = normalize_price(SMALL_BOARD_COLOR_EXTRA_PRICE)
        return prices

    return {color: normalize_price(raw_map.get(color, 0)) for color in colors}


def normalize_drawing_color_prices(row):
    kind = infer_drawing_material_kind(row)
    name = row["name"] or ""
    unit_price = normalize_price(row["unit_price"])
    mode = row["color_price_mode"] if "color_price_mode" in row.keys() else "absolute"
    try:
        old = json.loads(row["color_prices_json"] or "{}")
    except Exception:
        old = {}

    colors = list(DRAWING_COLOR_NAMES)
    for color in old.keys():
        if color and color not in colors:
            colors.append(color)

    if not old:
        if kind == "board" and is_small_board_name(name):
            return {
                color: (0 if color in {"矿瓷黑", "法兰白"} else normalize_price(SMALL_BOARD_COLOR_EXTRA_PRICE))
                for color in colors
            }
        return {color: 0 for color in colors}

    legacy_absolute = mode != "extra" and bool(unit_price) and any(to_float(old.get(color), -1) >= to_float(unit_price) for color in colors)

    prices = {}
    for color in colors:
        value = to_float(old.get(color), 0)
        prices[color] = normalize_price(max(value - to_float(unit_price), 0) if legacy_absolute else value)
    return prices


def ensure_material_catalog():
    conn = get_conn()
    cols = {row["name"] for row in conn.execute("PRAGMA table_info(materials)").fetchall()}
    additions = {
        "material_scope": "TEXT NOT NULL DEFAULT 'yakuotao'",
        "process_price": "REAL NOT NULL DEFAULT 0",
        "color_prices_json": "TEXT NOT NULL DEFAULT '{}'",
        "color_price_mode": "TEXT NOT NULL DEFAULT 'absolute'",
        "size_limit_mm": "REAL NOT NULL DEFAULT 0",
        "size_extra_price": "REAL NOT NULL DEFAULT 0",
        "horn_pair_price": "REAL NOT NULL DEFAULT 0",
        "assembly_price": "REAL NOT NULL DEFAULT 0",
    }
    for col, ddl in additions.items():
        if col not in cols:
            conn.execute(f"ALTER TABLE materials ADD COLUMN {col} {ddl}")

    order_cols = {row["name"] for row in conn.execute("PRAGMA table_info(orders)").fetchall()}
    if "printed_at" not in order_cols:
        conn.execute("ALTER TABLE orders ADD COLUMN printed_at TEXT DEFAULT ''")

    now = now_str()
    for item in DRAWING_MATERIAL_SEEDS:
        kind = item["dw_kind"]
        category = drawing_category_label(kind)
        codes = [item["code"]] + item.get("legacy_codes", [])
        ph = ",".join("?" for _ in codes)
        row = conn.execute(f"SELECT * FROM materials WHERE code IN ({ph})", codes).fetchone()
        if not row:
            row = conn.execute("SELECT * FROM materials WHERE name = ?", (item["name"],)).fetchone()

        seed_prices = drawing_color_price_map_for_kind("", item["unit_price"], kind, item["name"])

        if row:
            # 已存在材料只规范身份和分类，价格及附加规则由材料库维护。
            conn.execute("""
                UPDATE materials
                SET code = ?,
                    name = ?,
                    material_scope = 'drawing',
                    category = ?,
                    color = '多色',
                    updated_at = ?
                WHERE id = ?
            """, (
                item["code"], item["name"], category, now, row["id"],
            ))
        else:
            conn.execute("""
                INSERT INTO materials (
                    code, name, category, color, unit_price, unit, enabled, note, created_at, updated_at,
                    face_view_mm, package_type, main_width_mm, fit_wall_min_mm, fit_wall_max_mm,
                    default_cover_mm, max_trim_mm, material_scope, process_price, color_prices_json, color_price_mode,
                    size_limit_mm, size_extra_price, horn_pair_price, assembly_price
                )
                VALUES (?, ?, ?, '多色', ?, ?, 1, ?, ?, ?, 0, '', 0, 0, 0, 0, 0, 'drawing', ?, ?, 'extra', ?, ?, ?, ?)
            """, (
                item["code"],
                item["name"],
                category,
                item["unit_price"],
                item["unit"],
                "DW材料。垭口套规则不读取这里。",
                now,
                now,
                item["process_price"],
                json.dumps(seed_prices, ensure_ascii=False),
                item.get("size_limit_mm", 0),
                item.get("size_extra_price", 0),
                item.get("horn_pair_price", 0),
                item.get("assembly_price", 0),
            ))

    # 规范所有 DW 材料分类；修正“统一色价材料”主价变更后颜色价没跟随的问题；小板保持黑白/其他色差价。
    rows = conn.execute("SELECT * FROM materials WHERE material_scope = 'drawing'").fetchall()
    for row in rows:
        kind = infer_drawing_material_kind(row)
        category = drawing_category_label(kind)
        next_prices = normalize_drawing_color_prices(row)
        conn.execute("""
            UPDATE materials
            SET category = ?,
                color_prices_json = ?,
                color_price_mode = 'extra',
                updated_at = ?
            WHERE id = ?
        """, (category, json.dumps(next_prices, ensure_ascii=False), now, row["id"]))

    conn.commit()
    conn.close()






def default_drawing_price_context():
    return {k: int(v) if float(v).is_integer() else v for k, v in DRAWING_DEFAULT_PRICES.items()}


def default_customer_material_price_map():
    catalog = drawing_material_context()
    prices = {}
    for item in catalog["materials"]:
        name = item["name"]
        prices[name] = {
            "name": name,
            "category": item.get("category", ""),
            "dw_kind": item.get("dw_kind", ""),
            "unit": item.get("unit", ""),
            "unit_price": normalize_price(item.get("unit_price", 0)),
            "process_price": normalize_price(item.get("process_price", 0)),
        }
    return prices


def normalize_customer_material_prices(raw_json: str, legacy_prices: dict | None = None):
    defaults = default_customer_material_price_map()
    try:
        raw = json.loads(raw_json or "{}")
    except Exception:
        raw = {}
    if not isinstance(raw, dict):
        raw = {}

    normalized = {}
    for name, meta in defaults.items():
        saved = raw.get(name)
        if not isinstance(saved, dict):
            saved = {}
        unit_default = meta["unit_price"]
        process_default = meta["process_price"]
        if legacy_prices and not raw:
            if meta["dw_kind"] == "board":
                unit_default = legacy_prices.get("board_material_price", unit_default)
                process_default = legacy_prices.get("board_process_price", process_default)
            else:
                unit_default = legacy_prices.get("grid_material_price", unit_default)
                process_default = legacy_prices.get("grid_process_price", process_default)
        normalized[name] = {
            **meta,
            "unit_price": normalize_price(saved.get("unit_price", unit_default)),
            "process_price": normalize_price(saved.get("process_price", process_default)),
        }
    return normalized


def normalize_price(value):
    num = max(to_float(value), 0)
    return int(num) if float(num).is_integer() else num


def color_price_map_from_text(text, fallback_price=0):
    prices = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        if name:
            prices[name] = normalize_price(value)
    for color in DRAWING_COLOR_NAMES:
        prices.setdefault(color, normalize_price(fallback_price))
    return prices


def unified_drawing_color_price_map(text, fallback_price=0):
    """DW 颜色价格保存为加价：统一色价时加价为 0。"""
    unified = 0
    names = list(DRAWING_COLOR_NAMES)
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or "=" not in line:
            continue
        name = line.split("=", 1)[0].strip()
        if name and name not in names:
            names.append(name)
    return {name: unified for name in names}


def sync_all_drawing_color_prices_to_unit():
    """把已有雕刻材料的颜色价格同步为 0 加价；保留函数名兼容旧补丁。"""
    conn = get_conn()
    rows = conn.execute("""
        SELECT id, unit_price, color_prices_json
        FROM materials
        WHERE material_scope = 'drawing'
    """).fetchall()
    now = now_str()
    for row in rows:
        try:
            old_prices = json.loads(row["color_prices_json"] or "{}")
        except Exception:
            old_prices = {}
        names = list(DRAWING_COLOR_NAMES)
        for name in old_prices.keys():
            if name and name not in names:
                names.append(name)
        unified = 0
        next_prices = {name: unified for name in names}
        conn.execute("""
            UPDATE materials
            SET color_prices_json = ?, color_price_mode = 'extra', updated_at = ?
            WHERE id = ?
        """, (json.dumps(next_prices, ensure_ascii=False), now, row["id"]))
    conn.commit()
    conn.close()


def color_price_text_from_json(raw, fallback_price=0):
    try:
        prices = json.loads(raw or "{}")
    except Exception:
        prices = {}
    lines = []
    for color in DRAWING_COLOR_NAMES:
        lines.append(f"{color}={normalize_price(prices.get(color, 0))}")
    extra = sorted(k for k in prices.keys() if k not in DRAWING_COLOR_NAMES)
    for color in extra:
        lines.append(f"{color}={normalize_price(prices.get(color, 0))}")
    return "\n".join(lines)




def material_template_context(row=None):
    if row:
        material = dict(row)
        unit_price = material.get("unit_price", 0)
        kind = infer_drawing_material_kind_from_values(
            material.get("name", ""),
            material.get("code", ""),
            material.get("category", ""),
        )
        material["drawing_kind"] = kind
        material["color_prices_text"] = color_price_text_from_json(material.get("color_prices_json"), unit_price)
        return material
    return {
        "material_scope": "yakuotao",
        "drawing_kind": "board",
        "code": "",
        "name": "",
        "category": "垭口套型材",
        "color": "",
        "unit_price": 0,
        "process_price": 0,
        "unit": "米",
        "enabled": 1,
        "face_view_mm": 26,
        "package_type": "双包",
        "main_width_mm": 220,
        "fit_wall_min_mm": 180,
        "fit_wall_max_mm": 200,
        "default_cover_mm": 20,
        "max_trim_mm": 10,
        "size_limit_mm": 0,
        "size_extra_price": 0,
        "horn_pair_price": 0,
        "assembly_price": 0,
        "note": "",
        "color_prices_text": color_price_text_from_json("{}", 0),
    }


def drawing_material_context():
    ensure_material_catalog()
    conn = get_conn()
    rows = conn.execute("""
        SELECT *
        FROM materials
        WHERE enabled = 1 AND material_scope = 'drawing'
        ORDER BY CASE category
            WHEN 'DW板材' THEN 1
            WHEN 'DW格条' THEN 2
            WHEN 'DW外框' THEN 3
            WHEN 'DW固定' THEN 4
            ELSE 9
        END,
        CASE name
            WHEN '8MM铝塑大版' THEN 1
            WHEN '8MM铝塑小板' THEN 2
            WHEN '13*13格条' THEN 3
            WHEN '欧式格条' THEN 4
            WHEN '三角菱形格条' THEN 5
            WHEN '25内带边' THEN 6
            WHEN '4016光启' THEN 7
            ELSE 99
        END,
        id ASC
    """).fetchall()
    conn.close()

    colors = list(DRAWING_COLOR_NAMES)
    materials = []
    for row in rows:
        try:
            color_prices = json.loads(row["color_prices_json"] or "{}")
        except Exception:
            color_prices = {}
        kind = infer_drawing_material_kind(row)
        materials.append({
            "id": row["id"],
            "code": row["code"],
            "name": row["name"],
            "category": row["category"],
            "dw_kind": kind,
            "unit": row["unit"],
            "unit_price": normalize_price(row["unit_price"]),
            "process_price": normalize_price(row["process_price"]),
            "size_limit_mm": normalize_price(row["size_limit_mm"]),
            "size_extra_price": normalize_price(row["size_extra_price"]),
            "horn_pair_price": normalize_price(row["horn_pair_price"]),
            "assembly_price": normalize_price(row["assembly_price"]),
            "color_prices": {k: normalize_price(v) for k, v in color_prices.items()},
        })
        for color in color_prices.keys():
            if color and color not in colors:
                colors.append(color)
    return {"materials": materials, "colors": colors}




def customer_drawing_prices(row=None):
    prices = dict(DRAWING_DEFAULT_PRICES)
    is_special = bool(row and int(row["is_special_drawing_customer"] or 0))
    if is_special:
        prices = {
            "board_material_price": max(to_float(row["drawing_board_material_price"], DRAWING_DEFAULT_PRICES["board_material_price"]), 0),
            "grid_material_price": max(to_float(row["drawing_grid_material_price"], DRAWING_DEFAULT_PRICES["grid_material_price"]), 0),
            "board_process_price": max(to_float(row["drawing_board_process_price"], DRAWING_DEFAULT_PRICES["board_process_price"]), 0),
            "grid_process_price": max(to_float(row["drawing_grid_process_price"], DRAWING_DEFAULT_PRICES["grid_process_price"]), 0),
        }
    material_prices = default_customer_material_price_map()
    if is_special and row:
        material_prices = normalize_customer_material_prices(row["drawing_material_prices_json"], prices)
    return {
        "is_special": is_special,
        "prices": {k: int(v) if float(v).is_integer() else v for k, v in prices.items()},
        "material_prices": material_prices,
    }


def normalize_customer_price_form(is_special_raw, board_material, grid_material, board_process, grid_process):
    is_special = 1 if str(is_special_raw or "") == "1" else 0
    if not is_special:
        return (
            0,
            DRAWING_DEFAULT_PRICES["board_material_price"],
            DRAWING_DEFAULT_PRICES["grid_material_price"],
            DRAWING_DEFAULT_PRICES["board_process_price"],
            DRAWING_DEFAULT_PRICES["grid_process_price"],
        )
    return (
        1,
        max(to_float(board_material, DRAWING_DEFAULT_PRICES["board_material_price"]), 0),
        max(to_float(grid_material, DRAWING_DEFAULT_PRICES["grid_material_price"]), 0),
        max(to_float(board_process, DRAWING_DEFAULT_PRICES["board_process_price"]), 0),
        max(to_float(grid_process, DRAWING_DEFAULT_PRICES["grid_process_price"]), 0),
    )


def decode_png_data_url(data_url: str) -> bytes:
    match = re.match(r"^data:image/png;base64,(.+)$", data_url or "")
    if not match:
        raise ValueError("invalid image data")
    raw = base64.b64decode(match.group(1), validate=True)
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("image is not png")
    return raw


def remove_drawing_image_file(image_file: str):
    filename = os.path.basename(str(image_file or ""))
    if not filename:
        return
    image_root = os.path.abspath(DRAWING_IMAGE_DIR)
    image_path = os.path.abspath(os.path.join(image_root, filename))
    if not image_path.startswith(image_root + os.sep):
        return
    try:
        if os.path.exists(image_path):
            os.remove(image_path)
    except OSError:
        pass




















def resolve_customer(customer_id_raw: str, customer_name: str) -> int:
    customer_name = customer_name.strip()
    customer_id = to_int(customer_id_raw, 0)
    conn = get_conn()

    if customer_id:
        row = conn.execute(
            "SELECT * FROM customers WHERE id = ? AND is_active = 1",
            (customer_id,),
        ).fetchone()
        if row:
            conn.close()
            return customer_id

    existing = conn.execute(
        "SELECT * FROM customers WHERE name = ? AND is_active = 1 ORDER BY id DESC LIMIT 1",
        (customer_name,),
    ).fetchone()
    if existing:
        conn.close()
        return existing["id"]

    archived = conn.execute(
        "SELECT id FROM customers WHERE name = ? AND is_active = 0 ORDER BY id DESC LIMIT 1",
        (customer_name,),
    ).fetchone()
    if archived:
        conn.execute(
            "UPDATE customers SET is_active = 1, updated_at = ? WHERE id = ?",
            (now_str(), archived["id"]),
        )
        conn.commit()
        conn.close()
        return archived["id"]

    now = now_str()
    cur = conn.execute("""
        INSERT INTO customers (name, phone, address, note, created_at, updated_at)
        VALUES (?, '', '', '', ?, ?)
    """, (customer_name, now, now))
    conn.commit()
    new_id = cur.lastrowid
    conn.close()
    return new_id


def resolve_drawing_customer(customer_id_raw, customer_name: str):
    customer_name = (customer_name or "").strip()
    customer_id = to_int(customer_id_raw, 0)
    conn = get_conn()

    if customer_id:
        row = conn.execute(
            "SELECT id, name FROM customers WHERE id = ? AND is_active = 1",
            (customer_id,),
        ).fetchone()
        if row:
            conn.close()
            return row["id"], row["name"]

    if not customer_name:
        conn.close()
        return 0, ""

    row = conn.execute(
        "SELECT id, name FROM customers WHERE name = ? AND is_active = 1 ORDER BY id DESC LIMIT 1",
        (customer_name,),
    ).fetchone()
    if row:
        conn.close()
        return row["id"], row["name"]

    prefix_rows = conn.execute("""
        SELECT id, name
        FROM customers
        WHERE name LIKE ? AND is_active = 1
        ORDER BY id DESC
        LIMIT 2
    """, (f"{customer_name}%",)).fetchall()
    if len(prefix_rows) == 1:
        row = prefix_rows[0]
        conn.close()
        return row["id"], row["name"]

    now = now_str()
    archived = conn.execute(
        "SELECT id, name FROM customers WHERE name = ? AND is_active = 0 ORDER BY id DESC LIMIT 1",
        (customer_name,),
    ).fetchone()
    if archived:
        conn.execute(
            "UPDATE customers SET is_active = 1, updated_at = ? WHERE id = ?",
            (now_str(), archived["id"]),
        )
        conn.commit()
        conn.close()
        return archived["id"], archived["name"]

    cur = conn.execute("""
        INSERT INTO customers (name, phone, address, note, created_at, updated_at)
        VALUES (?, '', '', '画图工具自动新增', ?, ?)
    """, (customer_name, now, now))
    conn.commit()
    new_id = cur.lastrowid
    conn.close()
    return new_id, customer_name


DELETED_CUSTOMER_NOTE = "SYSTEM_DELETED_CUSTOMER"


def ensure_deleted_customer(conn) -> int:
    row = conn.execute(
        "SELECT id FROM customers WHERE note = ? ORDER BY id LIMIT 1",
        (DELETED_CUSTOMER_NOTE,),
    ).fetchone()
    if row:
        return row["id"]

    now = now_str()
    cursor = conn.execute("""
        INSERT INTO customers (
            name, phone, address, note, is_active, created_at, updated_at
        ) VALUES ('已删除顾客', '', '', ?, 0, ?, ?)
    """, (DELETED_CUSTOMER_NOTE, now, now))
    return cursor.lastrowid


def get_order_full(order_id: int):
    conn = get_conn()
    order = conn.execute("""
        SELECT o.*,
               CASE WHEN c.note = 'SYSTEM_DELETED_CUSTOMER' THEN '已删除顾客'
                    ELSE COALESCE(NULLIF(o.customer_name_snapshot, ''), c.name, '') END AS customer_name,
               CASE WHEN c.note = 'SYSTEM_DELETED_CUSTOMER' THEN ''
                    ELSE COALESCE(NULLIF(o.customer_phone_snapshot, ''), c.phone, '') END AS customer_phone,
               CASE WHEN c.note = 'SYSTEM_DELETED_CUSTOMER' THEN ''
                    ELSE COALESCE(NULLIF(o.customer_address_snapshot, ''), c.address, '') END AS customer_address,
               COALESCE(NULLIF(o.material_code_snapshot, ''), m.code, '') AS material_code,
               COALESCE(NULLIF(o.material_name_snapshot, ''), m.name, '') AS material_name,
               m.category AS material_category,
               COALESCE(NULLIF(o.material_color_snapshot, ''), m.color, '') AS material_color,
               m.unit_price AS material_current_unit_price,
               COALESCE(NULLIF(o.material_unit_snapshot, ''), m.unit, '') AS material_unit
        FROM orders o
        LEFT JOIN customers c ON c.id = o.customer_id
        LEFT JOIN materials m ON m.id = o.material_id
        WHERE o.id = ?
    """, (order_id,)).fetchone()
    conn.close()
    return order












@app.get("/health", response_class=PlainTextResponse)
def health():
    return "ok"


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if require_login(request):
        return RedirectResponse("/", status_code=302)
    return templates.TemplateResponse("login.html", {"request": request, "error": ""})


@app.post("/login", response_class=HTMLResponse)
def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    user, error = authenticate_user(username, password)
    if user is None:
        return templates.TemplateResponse(
            "login.html", {"request": request, "error": error}
        )
    start_user_session(request, user)
    return RedirectResponse("/", status_code=302)


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=302)


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    if not require_login(request):
        return redirect_login()

    conn = get_conn()
    customer_count = conn.execute("SELECT COUNT(*) AS c FROM customers WHERE is_active = 1").fetchone()["c"]
    material_count = conn.execute(
        "SELECT COUNT(*) AS c FROM materials WHERE enabled = 1"
    ).fetchone()["c"]
    yakuotao_order_count = conn.execute(
        "SELECT COUNT(*) AS c FROM orders"
    ).fetchone()["c"]
    drawing_order_count = conn.execute(
        "SELECT COUNT(*) AS c FROM drawing_orders"
    ).fetchone()["c"]
    order_count = yakuotao_order_count + drawing_order_count
    yakuotao_amount = conn.execute(
        "SELECT COALESCE(SUM(total_amount), 0) AS amount FROM orders WHERE status != '已取消'"
    ).fetchone()["amount"]
    drawing_amount = conn.execute(
        "SELECT COALESCE(SUM(total_amount), 0) AS amount FROM drawing_orders"
    ).fetchone()["amount"]
    total_amount = to_float(yakuotao_amount) + to_float(drawing_amount)
    yakuotao_unprinted_count = conn.execute(
        "SELECT COUNT(*) AS c FROM orders WHERE COALESCE(printed_at, '') = ''"
    ).fetchone()["c"]
    yakuotao_printed_count = max(yakuotao_order_count - yakuotao_unprinted_count, 0)
    drawing_unprinted_count = conn.execute(
        "SELECT COUNT(*) AS c FROM drawing_orders WHERE COALESCE(printed_at, '') = ''"
    ).fetchone()["c"]
    recent_orders = conn.execute("""
        SELECT o.*,
               CASE WHEN c.note = 'SYSTEM_DELETED_CUSTOMER' THEN '已删除顾客'
                    ELSE COALESCE(NULLIF(o.customer_name_snapshot, ''), c.name, '') END AS customer_name,
               COALESCE(NULLIF(o.material_code_snapshot, ''), m.code, '') AS material_code,
               COALESCE(NULLIF(o.material_name_snapshot, ''), m.name, '') AS material_name,
               COALESCE(NULLIF(o.material_color_snapshot, ''), m.color, '') AS material_color
        FROM orders o
        LEFT JOIN customers c ON c.id = o.customer_id
        LEFT JOIN materials m ON m.id = o.material_id
        ORDER BY o.id DESC
        LIMIT 6
    """).fetchall()
    recent_drawing_rows = conn.execute("""
        SELECT *
        FROM drawing_orders
        ORDER BY id DESC
        LIMIT 6
    """).fetchall()
    conn.close()
    recent_drawing_orders = [summarize_drawing_order(row) for row in recent_drawing_rows]

    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "active": "dashboard",
        "customer_count": customer_count,
        "material_count": material_count,
        "order_count": order_count,
        "total_amount": total_amount,
        "yakuotao_order_count": yakuotao_order_count,
        "drawing_order_count": drawing_order_count,
        "yakuotao_amount": to_float(yakuotao_amount),
        "drawing_amount": to_float(drawing_amount),
        "yakuotao_printed_count": yakuotao_printed_count,
        "yakuotao_unprinted_count": yakuotao_unprinted_count,
        "drawing_unprinted_count": drawing_unprinted_count,
        "recent_orders": recent_orders,
        "recent_drawing_orders": recent_drawing_orders,
    })


# ---------------- 客户 ----------------

@app.get("/api/customers/search")
def customers_search_api(request: Request, q: str = Query("")):
    if not require_login(request):
        return JSONResponse({"ok": False, "message": "not logged in"}, status_code=401)

    q = q.strip()
    if not q:
        return {"ok": True, "customers": []}

    conn = get_conn()
    rows = conn.execute("""
        SELECT *
        FROM customers
        WHERE name LIKE ? AND is_active = 1
        ORDER BY id DESC
        LIMIT 12
    """, (f"%{q}%",)).fetchall()
    conn.close()

    return {
        "ok": True,
        "customers": [
            {"id": r["id"], "name": r["name"], "drawing_price": customer_drawing_prices(r)}
            for r in rows
        ]
    }


@app.get("/api/customers/{customer_id}/drawing-prices")
def customer_drawing_prices_api(request: Request, customer_id: int):
    if not require_login(request):
        return JSONResponse({"ok": False, "message": "not logged in"}, status_code=401)

    conn = get_conn()
    row = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
    conn.close()
    return {
        "ok": True,
        "customer": {"id": row["id"], "name": row["name"]} if row else None,
        "drawing_price": customer_drawing_prices(row),
        "defaults": default_drawing_price_context(),
    }


@app.get("/customers", response_class=HTMLResponse)
def customers_page(
    request: Request,
    q: str = Query(""),
    show_inactive: int = Query(0),
    delete_blocked: int = Query(0),
):
    if not require_login(request):
        return redirect_login()

    q = q.strip()
    conn = get_conn()

    where = ["c.is_active = ?", "COALESCE(c.note, '') != ?"]
    params = [0 if show_inactive else 1, DELETED_CUSTOMER_NOTE]
    if q:
        where.append("c.name LIKE ?")
        params.append(f"%{q}%")
    customers = conn.execute(f"""
        SELECT c.*,
               (SELECT COUNT(*) FROM orders o WHERE o.customer_id = c.id) AS order_count,
               (SELECT COUNT(*) FROM drawing_orders d WHERE d.customer_id = c.id) AS drawing_order_count
        FROM customers c
        WHERE {' AND '.join(where)}
        ORDER BY c.id DESC
    """, params).fetchall()

    conn.close()

    return templates.TemplateResponse("customers.html", {
        "request": request,
        "active": "customers",
        "customers": customers,
        "q": q,
        "show_inactive": bool(show_inactive),
        "delete_blocked": bool(delete_blocked),
    })


@app.get("/customers/new", response_class=HTMLResponse)
def customer_new_page(request: Request):
    if not require_login(request):
        return redirect_login()

    drawing_catalog = drawing_material_context()
    return templates.TemplateResponse("customer_form.html", {
        "request": request,
        "active": "customers",
        "mode": "new",
        "customer": {},
        "drawing_defaults": default_drawing_price_context(),
        "drawing_materials": drawing_catalog["materials"],
        "customer_drawing_price": customer_drawing_prices(None),
    })


@app.post("/customers/new")
def customer_create(
    request: Request,
    name: str = Form(...),
    phone: str = Form(""),
    address: str = Form(""),
    note: str = Form(""),
    is_special_drawing_customer: str = Form("0"),
    drawing_board_material_price: str = Form(""),
    drawing_grid_material_price: str = Form(""),
    drawing_board_process_price: str = Form(""),
    drawing_grid_process_price: str = Form(""),
    drawing_material_prices_json: str = Form("{}"),
):
    if not require_login(request):
        return redirect_login()

    special, board_mat, grid_mat, board_proc, grid_proc = normalize_customer_price_form(
        is_special_drawing_customer,
        drawing_board_material_price,
        drawing_grid_material_price,
        drawing_board_process_price,
        drawing_grid_process_price,
    )
    material_prices = normalize_customer_material_prices(
        drawing_material_prices_json if special else "{}",
        {
            "board_material_price": board_mat,
            "grid_material_price": grid_mat,
            "board_process_price": board_proc,
            "grid_process_price": grid_proc,
        },
    )
    now = now_str()
    conn = get_conn()
    conn.execute("""
        INSERT INTO customers (
            name, phone, address, note,
            is_special_drawing_customer, drawing_board_material_price, drawing_grid_material_price,
            drawing_board_process_price, drawing_grid_process_price, drawing_material_prices_json,
            created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (name.strip(), phone.strip(), address.strip(), note.strip(), special, board_mat, grid_mat, board_proc, grid_proc, json.dumps(material_prices, ensure_ascii=False), now, now))
    conn.commit()
    conn.close()

    return RedirectResponse("/customers", status_code=302)


@app.get("/customers/{customer_id}/edit", response_class=HTMLResponse)
def customer_edit_page(request: Request, customer_id: int):
    if not require_login(request):
        return redirect_login()

    conn = get_conn()
    customer = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
    conn.close()

    if not customer:
        return RedirectResponse("/customers", status_code=302)

    drawing_catalog = drawing_material_context()
    return templates.TemplateResponse("customer_form.html", {
        "request": request,
        "active": "customers",
        "mode": "edit",
        "customer": customer,
        "drawing_defaults": default_drawing_price_context(),
        "drawing_materials": drawing_catalog["materials"],
        "customer_drawing_price": customer_drawing_prices(customer),
    })


@app.post("/customers/{customer_id}/edit")
def customer_update(
    request: Request,
    customer_id: int,
    name: str = Form(...),
    phone: str = Form(""),
    address: str = Form(""),
    note: str = Form(""),
    is_special_drawing_customer: str = Form("0"),
    drawing_board_material_price: str = Form(""),
    drawing_grid_material_price: str = Form(""),
    drawing_board_process_price: str = Form(""),
    drawing_grid_process_price: str = Form(""),
    drawing_material_prices_json: str = Form("{}"),
):
    if not require_login(request):
        return redirect_login()

    special, board_mat, grid_mat, board_proc, grid_proc = normalize_customer_price_form(
        is_special_drawing_customer,
        drawing_board_material_price,
        drawing_grid_material_price,
        drawing_board_process_price,
        drawing_grid_process_price,
    )
    material_prices = normalize_customer_material_prices(
        drawing_material_prices_json if special else "{}",
        {
            "board_material_price": board_mat,
            "grid_material_price": grid_mat,
            "board_process_price": board_proc,
            "grid_process_price": grid_proc,
        },
    )
    conn = get_conn()
    conn.execute("""
        UPDATE customers
        SET name = ?, phone = ?, address = ?, note = ?,
            is_special_drawing_customer = ?,
            drawing_board_material_price = ?,
            drawing_grid_material_price = ?,
            drawing_board_process_price = ?,
            drawing_grid_process_price = ?,
            drawing_material_prices_json = ?,
            updated_at = ?
        WHERE id = ?
    """, (name.strip(), phone.strip(), address.strip(), note.strip(), special, board_mat, grid_mat, board_proc, grid_proc, json.dumps(material_prices, ensure_ascii=False), now_str(), customer_id))
    conn.commit()
    conn.close()

    return RedirectResponse("/customers", status_code=302)


@app.post("/customers/{customer_id}/archive")
def customer_archive(request: Request, customer_id: int):
    if not require_login(request):
        return redirect_login()

    conn = get_conn()
    conn.execute(
        "UPDATE customers SET is_active = 0, updated_at = ? WHERE id = ?",
        (now_str(), customer_id),
    )
    conn.commit()
    conn.close()

    return RedirectResponse("/customers", status_code=302)


@app.post("/customers/{customer_id}/restore")
def customer_restore(request: Request, customer_id: int):
    if not require_login(request):
        return redirect_login()

    conn = get_conn()
    conn.execute(
        "UPDATE customers SET is_active = 1, updated_at = ? WHERE id = ?",
        (now_str(), customer_id),
    )
    conn.commit()
    conn.close()
    return RedirectResponse("/customers?show_inactive=1", status_code=302)


@app.post("/customers/{customer_id}/delete")
def customer_delete(request: Request, customer_id: int):
    if not require_login(request):
        return redirect_login()

    conn = get_conn()
    customer = conn.execute(
        "SELECT id, note FROM customers WHERE id = ?",
        (customer_id,),
    ).fetchone()
    if not customer or customer["note"] == DELETED_CUSTOMER_NOTE:
        conn.close()
        return RedirectResponse("/customers", status_code=302)

    deleted_customer_id = ensure_deleted_customer(conn)
    conn.execute(
        "UPDATE customer_payments SET customer_id = ? WHERE customer_id = ?",
        (deleted_customer_id, customer_id),
    )
    conn.execute(
        "UPDATE orders SET customer_id = ?, updated_at = ? WHERE customer_id = ?",
        (deleted_customer_id, now_str(), customer_id),
    )
    conn.execute(
        "UPDATE drawing_orders SET customer_id = ?, updated_at = ? WHERE customer_id = ?",
        (deleted_customer_id, now_str(), customer_id),
    )
    conn.execute("DELETE FROM customers WHERE id = ?", (customer_id,))
    conn.commit()
    conn.close()
    return RedirectResponse("/customers", status_code=302)


# ---------------- 型材规格 ----------------

@app.get("/materials", response_class=HTMLResponse)
def materials_page(request: Request, q: str = Query(""), show_disabled: int = Query(0)):
    if not require_login(request):
        return redirect_login()

    ensure_material_catalog()
    q = q.strip()
    conn = get_conn()

    where = []
    params = []
    if not show_disabled:
        where.append("enabled = 1")
    if q:
        where.append("(name LIKE ? OR code LIKE ? OR category LIKE ? OR color LIKE ? OR material_scope LIKE ?)")
        params.extend([f"%{q}%", f"%{q}%", f"%{q}%", f"%{q}%", f"%{q}%"])

    where_sql = ("WHERE " + " AND ".join(where)) if where else ""
    materials = conn.execute(f"""
        SELECT *
        FROM materials
        {where_sql}
        ORDER BY CASE material_scope WHEN 'yakuotao' THEN 1 ELSE 2 END,
                 face_view_mm ASC,
                 package_type ASC,
                 main_width_mm ASC,
                 CASE category
                    WHEN 'DW板材' THEN 1
                    WHEN 'DW格条' THEN 2
                    WHEN 'DW外框' THEN 3
                    WHEN 'DW固定' THEN 4
                    ELSE 9
                 END,
                 id ASC
    """, params).fetchall()
    conn.close()

    return templates.TemplateResponse("materials.html", {
        "request": request,
        "active": "materials",
        "materials": materials,
        "q": q,
        "show_disabled": show_disabled,
    })



@app.get("/materials/new", response_class=HTMLResponse)
def material_new_page(request: Request):
    if not require_login(request):
        return redirect_login()

    ensure_material_catalog()
    return templates.TemplateResponse("material_form.html", {
        "request": request,
        "active": "materials",
        "mode": "new",
        "material": material_template_context(),
        "drawing_colors": DRAWING_COLOR_NAMES,
    })


@app.post("/materials/new")
def material_create(
    request: Request,
    code: str = Form(""),
    name: str = Form(...),
    face_view_mm: int = Form(26),
    package_type: str = Form("双包"),
    main_width_mm: int = Form(220),
    fit_wall_min_mm: int = Form(180),
    fit_wall_max_mm: int = Form(200),
    default_cover_mm: int = Form(20),
    max_trim_mm: int = Form(10),
    category: str = Form("垭口套型材"),
    color: str = Form(""),
    unit_price: str = Form("0"),
    process_price: str = Form("0"),
    unit: str = Form("米"),
    size_limit_mm: str = Form("0"),
    size_extra_price: str = Form("0"),
    horn_pair_price: str = Form("0"),
    assembly_price: str = Form("0"),
    material_scope: str = Form("yakuotao"),
    drawing_kind: str = Form("board"),
    color_prices_text: str = Form(""),
    enabled: str = Form("1"),
    note: str = Form(""),
):
    if not require_login(request):
        return redirect_login()

    ensure_material_catalog()
    now = now_str()
    scope = "drawing" if material_scope == "drawing" else "yakuotao"
    kind = drawing_kind if drawing_kind in {"board", "grid", "frame", "fixed"} else infer_drawing_material_kind_from_values(name, code, category)
    final_category = drawing_category_label(kind) if scope == "drawing" else (category.strip() or "垭口套型材")
    final_unit = unit.strip() or ("张" if scope == "drawing" and kind == "board" else ("支" if scope == "drawing" and kind in {"frame", "fixed"} else "米"))
    if scope == "drawing":
        color_prices = drawing_color_price_map_for_kind(color_prices_text, unit_price, kind, name)
    else:
        color_prices = color_price_map_from_text(color_prices_text, unit_price)

    conn = get_conn()
    conn.execute("""
        INSERT INTO materials (
            code, name, category, color, unit_price, unit, enabled, note, created_at, updated_at,
            face_view_mm, package_type, main_width_mm, fit_wall_min_mm, fit_wall_max_mm, default_cover_mm, max_trim_mm,
            material_scope, process_price, color_prices_json, color_price_mode,
            size_limit_mm, size_extra_price, horn_pair_price, assembly_price
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        code.strip(),
        name.strip(),
        final_category,
        color.strip() or ("多色" if scope == "drawing" else ""),
        to_float(unit_price),
        final_unit,
        1 if enabled == "1" else 0,
        note.strip(),
        now,
        now,
        face_view_mm if scope != "drawing" else 0,
        package_type.strip() if scope != "drawing" else "",
        main_width_mm if scope != "drawing" else 0,
        fit_wall_min_mm if scope != "drawing" else 0,
        fit_wall_max_mm if scope != "drawing" else 0,
        default_cover_mm if scope != "drawing" else 0,
        max_trim_mm if scope != "drawing" else 0,
        scope,
        to_float(process_price),
        json.dumps(color_prices, ensure_ascii=False),
        "extra" if scope == "drawing" else "absolute",
        max(to_float(size_limit_mm), 0) if scope == "drawing" else 0,
        max(to_float(size_extra_price), 0) if scope == "drawing" else 0,
        max(to_float(horn_pair_price), 0) if scope == "drawing" else 0,
        max(to_float(assembly_price), 0) if scope == "drawing" else 0,
    ))
    conn.commit()
    conn.close()

    return RedirectResponse("/materials", status_code=302)



@app.get("/materials/{material_id}/edit", response_class=HTMLResponse)
def material_edit_page(request: Request, material_id: int):
    if not require_login(request):
        return redirect_login()

    ensure_material_catalog()
    conn = get_conn()
    material = conn.execute("SELECT * FROM materials WHERE id = ?", (material_id,)).fetchone()
    conn.close()

    if not material:
        return RedirectResponse("/materials", status_code=302)

    return templates.TemplateResponse("material_form.html", {
        "request": request,
        "active": "materials",
        "mode": "edit",
        "material": material_template_context(material),
        "drawing_colors": DRAWING_COLOR_NAMES,
    })


@app.post("/materials/{material_id}/edit")
def material_update(
    request: Request,
    material_id: int,
    code: str = Form(""),
    name: str = Form(...),
    face_view_mm: int = Form(26),
    package_type: str = Form("双包"),
    main_width_mm: int = Form(220),
    fit_wall_min_mm: int = Form(180),
    fit_wall_max_mm: int = Form(200),
    default_cover_mm: int = Form(20),
    max_trim_mm: int = Form(10),
    category: str = Form("垭口套型材"),
    color: str = Form(""),
    unit_price: str = Form("0"),
    process_price: str = Form("0"),
    unit: str = Form("米"),
    size_limit_mm: str = Form("0"),
    size_extra_price: str = Form("0"),
    horn_pair_price: str = Form("0"),
    assembly_price: str = Form("0"),
    material_scope: str = Form("yakuotao"),
    drawing_kind: str = Form("board"),
    color_prices_text: str = Form(""),
    enabled: str = Form("1"),
    note: str = Form(""),
):
    if not require_login(request):
        return redirect_login()

    ensure_material_catalog()
    scope = "drawing" if material_scope == "drawing" else "yakuotao"
    kind = drawing_kind if drawing_kind in {"board", "grid", "frame", "fixed"} else infer_drawing_material_kind_from_values(name, code, category)
    final_category = drawing_category_label(kind) if scope == "drawing" else (category.strip() or "垭口套型材")
    final_unit = unit.strip() or ("张" if scope == "drawing" and kind == "board" else ("支" if scope == "drawing" and kind in {"frame", "fixed"} else "米"))
    if scope == "drawing":
        color_prices = drawing_color_price_map_for_kind(color_prices_text, unit_price, kind, name)
    else:
        color_prices = color_price_map_from_text(color_prices_text, unit_price)

    conn = get_conn()
    conn.execute("""
        UPDATE materials
        SET code = ?, name = ?, category = ?, color = ?, unit_price = ?, unit = ?, enabled = ?, note = ?, updated_at = ?,
            face_view_mm = ?, package_type = ?, main_width_mm = ?, fit_wall_min_mm = ?, fit_wall_max_mm = ?,
            default_cover_mm = ?, max_trim_mm = ?, material_scope = ?, process_price = ?, color_prices_json = ?, color_price_mode = ?,
            size_limit_mm = ?, size_extra_price = ?, horn_pair_price = ?, assembly_price = ?
        WHERE id = ?
    """, (
        code.strip(),
        name.strip(),
        final_category,
        color.strip() or ("多色" if scope == "drawing" else ""),
        to_float(unit_price),
        final_unit,
        1 if enabled == "1" else 0,
        note.strip(),
        now_str(),
        face_view_mm if scope != "drawing" else 0,
        package_type.strip() if scope != "drawing" else "",
        main_width_mm if scope != "drawing" else 0,
        fit_wall_min_mm if scope != "drawing" else 0,
        fit_wall_max_mm if scope != "drawing" else 0,
        default_cover_mm if scope != "drawing" else 0,
        max_trim_mm if scope != "drawing" else 0,
        scope,
        to_float(process_price),
        json.dumps(color_prices, ensure_ascii=False),
        "extra" if scope == "drawing" else "absolute",
        max(to_float(size_limit_mm), 0) if scope == "drawing" else 0,
        max(to_float(size_extra_price), 0) if scope == "drawing" else 0,
        max(to_float(horn_pair_price), 0) if scope == "drawing" else 0,
        max(to_float(assembly_price), 0) if scope == "drawing" else 0,
        material_id,
    ))
    conn.commit()
    conn.close()

    return RedirectResponse("/materials", status_code=302)




@app.post("/materials/{material_id}/delete")
def material_soft_delete(request: Request, material_id: int):
    if not require_login(request):
        return redirect_login()
    conn = get_conn()
    conn.execute("UPDATE materials SET enabled = 0, updated_at = ? WHERE id = ?", (now_str(), material_id))
    conn.commit()
    conn.close()
    return RedirectResponse("/materials", status_code=302)


@app.post("/materials/{material_id}/restore")
def material_restore(request: Request, material_id: int):
    if not require_login(request):
        return redirect_login()
    conn = get_conn()
    conn.execute("UPDATE materials SET enabled = 1, updated_at = ? WHERE id = ?", (now_str(), material_id))
    conn.commit()
    conn.close()
    return RedirectResponse("/materials?show_disabled=1", status_code=302)


@app.get("/api/materials/match")
def material_match_api(
    request: Request,
    face_view_mm: int,
    package_type: str,
    wall_thickness_mm: int
):
    if not require_login(request):
        return JSONResponse({"ok": False, "message": "not logged in"}, status_code=401)

    conn = get_conn()
    materials = conn.execute("""
        SELECT * FROM materials
        WHERE enabled = 1
          AND COALESCE(material_scope, 'yakuotao') = 'yakuotao'
          AND face_view_mm = ?
          AND package_type = ?
          AND fit_wall_min_mm <= ?
          AND fit_wall_max_mm >= ?
        ORDER BY main_width_mm ASC, id ASC
    """, (face_view_mm, package_type, wall_thickness_mm, wall_thickness_mm)).fetchall()
    conn.close()

    if not materials:
        return {"ok": False, "message": "未找到匹配规格"}

    m = materials[0]
    return {
        "ok": True,
        "material": {
            "id": m["id"],
            "code": m["code"],
            "name": m["name"],
            "color": m["color"],
            "unit_price": m["unit_price"],
            "main_width_mm": m["main_width_mm"],
            "fit_wall_min_mm": m["fit_wall_min_mm"],
            "fit_wall_max_mm": m["fit_wall_max_mm"],
            "face_view_mm": m["face_view_mm"],
            "package_type": m["package_type"],
        }
    }


# ---------------- 订单 ----------------

@app.get("/orders", response_class=HTMLResponse)
def orders_page(
    request: Request,
    q: str = Query(""),
    print_status: str = Query(""),
):
    if not require_login(request):
        return redirect_login()

    q = q.strip()
    print_status = print_status if print_status in {"printed", "unprinted"} else ""

    sql = """
        SELECT o.*,
               CASE WHEN c.note = 'SYSTEM_DELETED_CUSTOMER' THEN '已删除顾客'
                    ELSE COALESCE(NULLIF(o.customer_name_snapshot, ''), c.name, '') END AS customer_name,
               COALESCE(NULLIF(o.material_code_snapshot, ''), m.code, '') AS material_code,
               COALESCE(NULLIF(o.material_name_snapshot, ''), m.name, '') AS material_name,
               COALESCE(NULLIF(o.material_color_snapshot, ''), m.color, '') AS material_color
        FROM orders o
        LEFT JOIN customers c ON c.id = o.customer_id
        LEFT JOIN materials m ON m.id = o.material_id
        WHERE 1 = 1
    """
    params = []

    if q:
        sql += """ AND (
            o.order_no LIKE ?
            OR COALESCE(NULLIF(o.customer_name_snapshot, ''), c.name, '') LIKE ?
            OR COALESCE(NULLIF(o.material_code_snapshot, ''), m.code, '') LIKE ?
            OR COALESCE(NULLIF(o.material_name_snapshot, ''), m.name, '') LIKE ?
        )"""
        params.extend([f"%{q}%", f"%{q}%", f"%{q}%", f"%{q}%"])

    if print_status == "printed":
        sql += " AND COALESCE(o.printed_at, '') != ''"
    elif print_status == "unprinted":
        sql += " AND COALESCE(o.printed_at, '') = ''"

    sql += " ORDER BY o.id DESC"

    conn = get_conn()
    orders = [dict(row) for row in conn.execute(sql, params).fetchall()]
    conn.close()

    for order in orders:
        order["archive_amount"] = 0.0 if order.get("status") == "已取消" else to_float(order.get("total_amount"))
    order_groups = group_orders_by_calendar(orders)
    today_summary = summarize_today(orders)

    return templates.TemplateResponse("orders.html", {
        "request": request,
        "active": "orders",
        "orders": orders,
        "order_groups": order_groups,
        "today_summary": today_summary,
        "q": q,
        "print_status": print_status,
    })


@app.get("/orders/new", response_class=HTMLResponse)
def order_new_page(request: Request):
    if not require_login(request):
        return redirect_login()

    return templates.TemplateResponse("order_form.html", {
        "request": request,
        "active": "order_new",
        "mode": "new",
        "order": {},
        "default_delivery_date": today_plus_10(),
        "product_types": PRODUCT_TYPES,
    })


@app.post("/orders/new")
def order_create(
    request: Request,
    customer_id: str = Form(""),
    customer_name: str = Form(...),
    face_view_mm: int = Form(...),
    package_type: str = Form(...),
    wall_thickness_mm: int = Form(...),
    material_id: int = Form(...),
    matched_main_width_mm: int = Form(...),
    unit_price_snapshot: str = Form(...),
    product_type: str = Form("三边垭口套"),
    dimension_type: str = Form("内口含筋"),
    width_mm: int = Form(...),
    height_mm: int = Form(...),
    quantity: int = Form(1),
    delivery_date: str = Form(""),
    customer_note: str = Form(""),
    production_note: str = Form(""),
):
    if not require_login(request):
        return redirect_login()

    customer_name = customer_name.strip()
    if not customer_name:
        return RedirectResponse("/orders/new", status_code=302)

    if product_type not in PRODUCT_TYPES:
        product_type = "三边垭口套"

    customer_id_final = resolve_customer(customer_id, customer_name)

    conn = get_conn()
    material = conn.execute(
        "SELECT * FROM materials WHERE id = ? AND enabled = 1 AND material_scope = 'yakuotao'",
        (material_id,),
    ).fetchone()
    if not material:
        conn.close()
        return RedirectResponse("/orders/new", status_code=302)
    customer = conn.execute(
        "SELECT name, phone, address FROM customers WHERE id = ?",
        (customer_id_final,),
    ).fetchone()

    unit_price = max(to_float(material["unit_price"]), 0)

    result = calc_order(
        product_type,
        width_mm,
        height_mm,
        quantity,
        unit_price,
    )

    now = now_str()
    order_no = make_order_no()

    conn.execute("""
        INSERT INTO orders (
            order_no, customer_id, status, product_type, material_id,
            width_mm, height_mm, wall_thickness_mm, quantity,
            unit_length_m, total_length_m, material_amount,
            processing_fee, installation_fee, delivery_fee, other_fee, discount_amount, total_amount,
            customer_note, production_note, created_at, updated_at,
            face_view_mm, package_type, matched_main_width_mm, dimension_type, issue_state,
            delivery_date, unit_price_snapshot,
            customer_name_snapshot, customer_phone_snapshot, customer_address_snapshot,
            material_code_snapshot, material_name_snapshot, material_color_snapshot, material_unit_snapshot
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 0, 0, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        order_no,
        customer_id_final,
        "待生产",
        product_type,
        material_id,
        width_mm,
        height_mm,
        wall_thickness_mm,
        quantity,
        result["unit_length_m"],
        result["total_length_m"],
        result["material_amount"],
        result["total_amount"],
        customer_note.strip(),
        production_note.strip(),
        now,
        now,
        face_view_mm,
        package_type,
        matched_main_width_mm,
        dimension_type,
        "已出单",
        delivery_date.strip(),
        unit_price,
        customer["name"] if customer else customer_name,
        customer["phone"] if customer else "",
        customer["address"] if customer else "",
        material["code"] or "",
        material["name"] or "",
        material["color"] or "",
        material["unit"] or "",
    ))
    conn.commit()
    new_id = conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]
    conn.close()

    return RedirectResponse(f"/orders/{new_id}/issue", status_code=302)


@app.get("/orders/{order_id}", response_class=HTMLResponse)
def order_detail_page(request: Request, order_id: int):
    if not require_login(request):
        return redirect_login()

    order = get_order_full(order_id)
    if not order:
        return RedirectResponse("/orders", status_code=302)

    return templates.TemplateResponse("order_detail.html", {
        "request": request,
        "active": "orders",
        "order": order,
    })


@app.get("/orders/{order_id}/issue", response_class=HTMLResponse)
def order_issue_page(request: Request, order_id: int):
    if not require_login(request):
        return redirect_login()

    order = get_order_full(order_id)
    if not order:
        return RedirectResponse("/orders", status_code=302)

    return templates.TemplateResponse("order_issue.html", {
        "request": request,
        "active": "orders",
        "order": order,
    })


@app.post("/orders/{order_id}/delete")
def order_delete(request: Request, order_id: int):
    if not require_login(request):
        return redirect_login()

    conn = get_conn()
    conn.execute("DELETE FROM orders WHERE id = ?", (order_id,))
    conn.commit()
    conn.close()

    return RedirectResponse("/orders", status_code=302)




@app.get("/orders/{order_id}/print/receipt")
def legacy_print_receipt(request: Request, order_id: int):
    if not require_login(request):
        return redirect_login()
    return RedirectResponse(f"/orders/{order_id}/issue", status_code=302)


@app.get("/orders/{order_id}/print/production")
def legacy_print_production(request: Request, order_id: int):
    if not require_login(request):
        return redirect_login()
    return RedirectResponse(f"/orders/{order_id}/issue#productionDoc", status_code=302)


@app.get("/audit")
def legacy_audit_redirect(request: Request):
    if not require_login(request):
        return redirect_login()
    return RedirectResponse("/orders", status_code=302)



@app.get("/production", response_class=HTMLResponse)
def production_page(request: Request):
    if not require_login(request):
        return redirect_login()

    conn = get_conn()
    orders = conn.execute("""
        SELECT o.*,
               CASE WHEN c.note = 'SYSTEM_DELETED_CUSTOMER' THEN '已删除顾客'
                    ELSE COALESCE(NULLIF(o.customer_name_snapshot, ''), c.name, '') END AS customer_name,
               COALESCE(NULLIF(o.material_code_snapshot, ''), m.code, '') AS material_code,
               COALESCE(NULLIF(o.material_name_snapshot, ''), m.name, '') AS material_name,
               COALESCE(NULLIF(o.material_color_snapshot, ''), m.color, '') AS material_color
        FROM orders o
        LEFT JOIN customers c ON c.id = o.customer_id
        LEFT JOIN materials m ON m.id = o.material_id
        WHERE o.status != '已取消'
        ORDER BY o.id DESC
    """).fetchall()
    conn.close()

    return templates.TemplateResponse("production.html", {
        "request": request,
        "active": "production",
        "orders": orders,
    })


@app.get("/prints", response_class=HTMLResponse)
def prints_page(request: Request, q: str = Query(""), status: str = Query("")):
    if not require_login(request):
        return redirect_login()
    query = []
    if q.strip():
        query.append(f"q={quote_plus(q.strip())}")
    if status in {"printed", "unprinted"}:
        query.append(f"print_status={status}")
    suffix = "?" + "&".join(query) if query else ""
    return RedirectResponse(f"/orders{suffix}", status_code=302)


@app.get("/prints/batch", response_class=HTMLResponse)
def batch_print_page(request: Request, item: list[str] = Query(default=[])):
    if not require_login(request):
        return redirect_login()

    order_ids = []
    for raw in item:
        kind, _, id_raw = raw.partition(":")
        if kind == "order":
            order_ids.append(to_int(id_raw, 0))
    order_ids = [i for i in order_ids if i > 0]

    conn = get_conn()
    printed_at = now_str()
    if order_ids:
        ph = ",".join("?" for _ in order_ids)
        conn.execute(f"UPDATE orders SET printed_at = ? WHERE id IN ({ph})", [printed_at] + order_ids)
    conn.commit()

    orders = []
    if order_ids:
        ph = ",".join("?" for _ in order_ids)
        rows = conn.execute(f"""
            SELECT o.*,
                   CASE WHEN c.note = 'SYSTEM_DELETED_CUSTOMER' THEN '已删除顾客'
                        ELSE COALESCE(NULLIF(o.customer_name_snapshot, ''), c.name, '') END AS customer_name,
                   CASE WHEN c.note = 'SYSTEM_DELETED_CUSTOMER' THEN ''
                        ELSE COALESCE(NULLIF(o.customer_phone_snapshot, ''), c.phone, '') END AS customer_phone,
                   CASE WHEN c.note = 'SYSTEM_DELETED_CUSTOMER' THEN ''
                        ELSE COALESCE(NULLIF(o.customer_address_snapshot, ''), c.address, '') END AS customer_address,
                   COALESCE(NULLIF(o.material_code_snapshot, ''), m.code, '') AS material_code,
                   COALESCE(NULLIF(o.material_name_snapshot, ''), m.name, '') AS material_name,
                   COALESCE(NULLIF(o.material_color_snapshot, ''), m.color, '') AS material_color
            FROM orders o
            LEFT JOIN customers c ON c.id = o.customer_id
            LEFT JOIN materials m ON m.id = o.material_id
            WHERE o.id IN ({ph})
            ORDER BY o.id DESC
        """, order_ids).fetchall()
        orders = rows

    conn.close()

    return templates.TemplateResponse("batch_print.html", {
        "request": request,
        "orders": orders,
    })



def grid_label_from_type(value: str) -> str:
    mapping = {
        "grid13": "13*13格条",
        "euro": "欧式格条",
        "triangle": "三角菱形格条",
    }
    value = value or ""
    return mapping.get(value, value or "13*13格条")


def profile_label_from_category(value: str) -> str:
    mapping = {
        "frame": "25内带边",
        "fixed": "4016光启",
    }
    return mapping.get(value or "frame", "25内带边")


def normalize_date_label(date_text: str) -> str:
    raw = (date_text or "")[:10]
    try:
        dt = datetime.strptime(raw, "%Y-%m-%d")
        return f"{dt.month}.{dt.day}"
    except Exception:
        return raw or "未记日期"


def drawing_display_order_no(drawing: dict) -> str:
    if not isinstance(drawing, dict):
        return ""
    manual = str(drawing.get("manual_order_no") or drawing.get("order_no") or "").strip()
    if manual and not manual.startswith("DT"):
        return manual[:80]
    boards = drawing.get("boards") if isinstance(drawing.get("boards"), list) else []
    for item in boards:
        if isinstance(item, dict):
            no = str(item.get("boardNo") or "").strip()
            if no and not no.startswith("DT"):
                return no[:80]
    return ""


def value_summary(value):
    if isinstance(value, list):
        return " / ".join(str(v) for v in value if str(v).strip())
    return str(value or "")


def drawing_item_quantity(item):
    if not isinstance(item, dict):
        return 1
    qty = to_int(item.get("quantity", item.get("qty", 1)), 1)
    return max(qty, 1)


def simple_drawing_quantity_summary(boards, drawing=None, row=None):
    panel_count = 0
    pair_count = 0
    support_count = 0
    if isinstance(boards, list) and boards:
        for item in boards:
            if not isinstance(item, dict):
                continue
            qty = drawing_item_quantity(item)
            kind = item.get("kind") or "panel"
            if kind == "gridArc":
                pair_count += qty
                continue
            if kind == "profileArc":
                support_count += qty
                continue
            panel_count += qty
            board_type = item.get("type") or "standard"
            if item.get("hasGridBars") and board_type not in {"small", "square"}:
                if board_type == "holes" and item.get("holeShape") == "square":
                    continue
                if board_type == "holes":
                    pair_count += qty * max(to_int(item.get("holeCount"), 1), 1)
                else:
                    pair_count += qty
    else:
        drawing = drawing if isinstance(drawing, dict) else {}
        panel_count = to_int(drawing.get("quantity"), to_int((row or {}).get("quantity") if isinstance(row, dict) else 0, 0))
        pair_count = to_int(drawing.get("grid_pair_quantity"), 0)
        price_summary = drawing.get("price_summary") if isinstance(drawing.get("price_summary"), dict) else {}
        support_count = to_int(price_summary.get("profile_support_quantity"), 0)

    parts = []
    if panel_count:
        parts.append(f"{panel_count}块")
    if pair_count:
        parts.append(f"{pair_count}对")
    if support_count:
        parts.append(f"{support_count}支")
    return "".join(parts) or "0块"


def summarize_drawing_order(row):
    data = dict(row)
    try:
        drawing = json.loads(data.get("drawing_json") or "{}")
    except Exception:
        drawing = {}
    if not isinstance(drawing, dict):
        drawing = {}

    boards = drawing.get("boards") if isinstance(drawing.get("boards"), list) else []

    material_summary = value_summary(drawing.get("material_summary"))
    color_summary = value_summary(drawing.get("color_summary"))
    quantity_summary = simple_drawing_quantity_summary(boards, drawing, data)

    if not material_summary:
        material_counts = {}
        base_material = str(drawing.get("material_name") or data.get("material_name") or "8MM铝塑大版").strip()
        base_color = str(drawing.get("color_name") or data.get("color_name") or "").strip()
        colors = [base_color] if base_color else []

        def add(name, unit, qty=1):
            name = str(name or "").strip()
            if not name:
                return
            key = (name, unit)
            material_counts[key] = material_counts.get(key, 0) + qty

        for item in boards:
            if not isinstance(item, dict):
                continue
            qty = drawing_item_quantity(item)
            item_color = str(item.get("colorName") or item.get("color_name") or base_color or "").strip()
            if item_color and item_color not in colors:
                colors.append(item_color)
            kind = item.get("kind") or "panel"
            if kind == "gridArc":
                add(grid_label_from_type(item.get("gridType")), "对", qty)
            elif kind == "profileArc":
                add(item.get("profileMaterialName") or profile_label_from_category(item.get("profileCategory")), "对", qty)
            else:
                mat = item.get("materialName")
                if not mat:
                    mat = "8MM铝塑小板" if item.get("type") == "small" else base_material
                add(mat, "块", qty)
                if item.get("hasGridBars"):
                    add(grid_label_from_type(item.get("gridType")), "对", qty)

        if not material_counts and base_material:
            add(base_material, "块", max(to_int(data.get("quantity"), 0), 1))

        material_names = []
        quantity_parts = []
        for (name, unit), qty in material_counts.items():
            if name not in material_names:
                material_names.append(name)
            quantity_parts.append(f"{name}{qty}{unit}")

        material_summary = material_summary or " / ".join(material_names)
        color_summary = color_summary or " / ".join(colors)
        quantity_summary = simple_drawing_quantity_summary(boards, drawing, data)

    display_no = drawing_display_order_no(drawing)
    data["display_order_no"] = display_no
    data["date_label"] = normalize_date_label(data.get("created_at"))
    data["material_summary"] = material_summary or str(data.get("material_name") or "")
    data["color_summary"] = color_summary or str(data.get("color_name") or "")
    data["quantity_summary"] = quantity_summary or (f"{data.get('quantity') or 0}块")
    return data


def load_customer_order_archive_rows(conn, *, business="all", q=""):
    """Normalize both business order sources into one read-only accounting contract."""
    business = business if business in {"all", "yakuotao", "drawing"} else "all"
    q = str(q or "").strip().lower()
    archive_rows = []
    customer_name_candidates = {}
    for customer in conn.execute("""
        SELECT id, name, is_active
        FROM customers
        WHERE COALESCE(note, '') != ?
    """, (DELETED_CUSTOMER_NOTE,)).fetchall():
        key = str(customer["name"] or "").strip().lower()
        if key:
            customer_name_candidates.setdefault(key, []).append(dict(customer))
    customer_by_unique_name = {
        key: matches[0]
        for key, matches in customer_name_candidates.items()
        if len(matches) == 1
    }

    if business in {"all", "yakuotao"}:
        rows = conn.execute("""
            SELECT o.*, c.name AS linked_customer_name, c.is_active AS customer_is_active,
                   COALESCE(NULLIF(o.material_code_snapshot, ''), m.code, '') AS material_code,
                   COALESCE(NULLIF(o.material_name_snapshot, ''), m.name, '') AS material_name,
                   COALESCE(NULLIF(o.material_color_snapshot, ''), m.color, '') AS color_name
            FROM orders o
            LEFT JOIN customers c ON c.id = o.customer_id
            LEFT JOIN materials m ON m.id = o.material_id
            WHERE COALESCE(c.note, '') != ?
            ORDER BY o.created_at DESC, o.id DESC
        """, (DELETED_CUSTOMER_NOTE,)).fetchall()
        for source in rows:
            row = dict(source)
            linked_customer_id = to_int(row.get("customer_id"), 0)
            customer_name = str(
                row.get("customer_name_snapshot")
                or row.get("linked_customer_name")
                or "未命名顾客"
            ).strip()
            name_match = customer_by_unique_name.get(customer_name.lower())
            if linked_customer_id <= 0 and name_match:
                linked_customer_id = to_int(name_match.get("id"), 0)
            if q and q not in customer_name.lower():
                continue
            material_text = " ".join(filter(None, [
                str(row.get("material_code") or "").strip(),
                str(row.get("material_name") or "").strip(),
            ]))
            content = str(row.get("product_type") or "垭口套")
            if material_text:
                content = f"{content} · {material_text}"
            archive_rows.append({
                "id": row["id"],
                "order_id": row["id"],
                "customer_key": f"id:{linked_customer_id}" if linked_customer_id > 0 else f"unbound:{customer_name.lower()}",
                "customer_id": linked_customer_id or None,
                "customer_name": customer_name,
                "customer_is_active": (
                    bool(name_match.get("is_active")) if name_match and row.get("customer_is_active") is None
                    else True if row.get("customer_is_active") is None
                    else bool(row.get("customer_is_active"))
                ),
                "business_key": "yakuotao",
                "business_label": "垭口套",
                "order_key": f"yakuotao:{row['id']}",
                "display_order_no": row.get("order_no") or "",
                "created_at": row.get("created_at") or "",
                "total_amount": to_float(row.get("total_amount")),
                "archive_amount": 0.0 if row.get("status") == "已取消" else to_float(row.get("total_amount")),
                "content_summary": content,
                "material_summary": material_text or row.get("material_name") or "垭口套型材",
                "color_summary": row.get("color_name") or "",
                "quantity_summary": "1套",
                "status": row.get("status") or "",
                "detail_url": f"/orders/{row['id']}/issue",
            })

    if business in {"all", "drawing"}:
        rows = conn.execute("""
            SELECT d.*, c.name AS linked_customer_name, c.is_active AS customer_is_active
            FROM drawing_orders d
            LEFT JOIN customers c ON c.id = d.customer_id
            WHERE COALESCE(c.note, '') != ?
            ORDER BY d.created_at DESC, d.id DESC
        """, (DELETED_CUSTOMER_NOTE,)).fetchall()
        for source in rows:
            item = summarize_drawing_order(source)
            linked_customer_id = to_int(item.get("customer_id"), 0)
            customer_name = str(
                item.get("linked_customer_name")
                or item.get("shop_name")
                or "未命名顾客"
            ).strip()
            name_match = customer_by_unique_name.get(customer_name.lower())
            if linked_customer_id <= 0 and name_match:
                linked_customer_id = to_int(name_match.get("id"), 0)
            if q and q not in customer_name.lower():
                continue
            archive_rows.append({
                "id": item["id"],
                "order_id": item["id"],
                "customer_key": f"id:{linked_customer_id}" if linked_customer_id > 0 else f"unbound:{customer_name.lower()}",
                "customer_id": linked_customer_id or None,
                "customer_name": customer_name,
                "customer_is_active": (
                    bool(name_match.get("is_active")) if name_match and item.get("customer_is_active") is None
                    else True if item.get("customer_is_active") is None
                    else bool(item.get("customer_is_active"))
                ),
                "business_key": "drawing",
                "business_label": "雕刻与弯圆",
                "order_key": f"drawing:{item['id']}",
                "display_order_no": item.get("display_order_no") or "",
                "created_at": item.get("created_at") or "",
                "total_amount": to_float(item.get("total_amount")),
                "archive_amount": to_float(item.get("total_amount")),
                "content_summary": " · ".join(filter(None, [
                    item.get("material_summary") or "雕弯订单",
                    item.get("quantity_summary") or "",
                ])),
                "material_summary": item.get("material_summary") or "雕弯材料",
                "color_summary": item.get("color_summary") or "",
                "quantity_summary": item.get("quantity_summary") or "",
                "status": "已打印" if item.get("printed_at") else "未打印",
                "detail_url": f"/drawing-orders/{item['id']}",
            })
    return archive_rows


@app.get("/drawing-prints", response_class=HTMLResponse)
def drawing_prints_page(request: Request, q: str = Query(""), status: str = Query("")):
    if not require_login(request):
        return redirect_login()

    ensure_drawing_order_tables()
    q = q.strip()
    status = status if status in {"printed", "unprinted"} else ""
    drawing_sql = """
        SELECT *
        FROM drawing_orders
        WHERE 1 = 1
    """
    params = []
    if status == "printed":
        drawing_sql += " AND COALESCE(printed_at, '') != ''"
    elif status == "unprinted":
        drawing_sql += " AND COALESCE(printed_at, '') = ''"
    drawing_sql += " ORDER BY id DESC LIMIT 300"

    conn = get_conn()
    raw_orders = conn.execute(drawing_sql, params).fetchall()
    conn.close()

    drawing_orders = [summarize_drawing_order(row) for row in raw_orders]
    if q:
        q_lower = q.lower()
        def hit(item):
            fields = [
                item.get("display_order_no", ""),
                item.get("shop_name", ""),
                item.get("material_summary", ""),
                item.get("color_summary", ""),
                item.get("quantity_summary", ""),
                item.get("order_no", ""),
            ]
            return any(q_lower in str(field or "").lower() for field in fields)
        drawing_orders = [item for item in drawing_orders if hit(item)]

    for item in drawing_orders:
        item["archive_amount"] = to_float(item.get("total_amount"))
    drawing_groups = group_orders_by_calendar(drawing_orders)
    today_summary = summarize_today(drawing_orders)

    return templates.TemplateResponse("drawing_prints.html", {
        "request": request,
        "active": "drawing_prints",
        "drawing_orders": drawing_orders,
        "drawing_groups": drawing_groups,
        "today_summary": today_summary,
        "q": q,
        "status": status,
    })


@app.get("/customer-orders", response_class=HTMLResponse)
def customer_orders_page(
    request: Request,
    q: str = Query(""),
    business: str = Query("all"),
):
    if not require_login(request):
        return redirect_login()

    ensure_drawing_order_tables()
    q = q.strip()
    business = business if business in {"all", "yakuotao", "drawing"} else "all"
    conn = get_conn()
    archive_rows = load_customer_order_archive_rows(conn, business=business, q=q)
    conn.close()

    customer_groups = group_customer_orders(archive_rows)
    total_amount = sum(group["amount"] for group in customer_groups)
    total_orders = sum(group["order_count"] for group in customer_groups)

    return templates.TemplateResponse("customer_orders.html", {
        "request": request,
        "active": "customer_orders",
        "customer_groups": customer_groups,
        "customer_count": len(customer_groups),
        "total_orders": total_orders,
        "total_amount": total_amount,
        "q": q,
        "business": business,
    })


def load_finance_ledger(conn):
    archive_rows = load_customer_order_archive_rows(conn)
    payments = conn.execute("""
        SELECT p.*, c.name AS customer_name
        FROM customer_payments p
        JOIN customers c ON c.id = p.customer_id
        WHERE COALESCE(c.note, '') != ?
        ORDER BY p.received_on DESC, p.id DESC
    """, (DELETED_CUSTOMER_NOTE,)).fetchall()
    customers = conn.execute("""
        SELECT id, name, is_active
        FROM customers
        WHERE COALESCE(note, '') != ?
        ORDER BY is_active DESC, name COLLATE NOCASE
    """, (DELETED_CUSTOMER_NOTE,)).fetchall()
    return build_finance_ledger(archive_rows, payments, customers), customers, archive_rows


@app.get("/finance", response_class=HTMLResponse)
def finance_page(
    request: Request,
    q: str = Query(""),
    view: str = Query("customer"),
    customer_id: int = Query(0),
    month: str = Query(""),
    saved: int = Query(0),
    deleted: int = Query(0),
    error: str = Query(""),
):
    if not require_login(request):
        return redirect_login()

    ensure_drawing_order_tables()
    conn = get_conn()
    ledger, customers, _ = load_finance_ledger(conn)
    payment_methods = [
        row["payment_method"]
        for row in conn.execute("""
            SELECT DISTINCT TRIM(payment_method) AS payment_method
            FROM customer_payments
            WHERE TRIM(COALESCE(payment_method, '')) != ''
            ORDER BY payment_method COLLATE NOCASE
        """).fetchall()
    ]
    conn.close()
    view = view if view in {"customer", "month"} else "customer"
    current_month = date.today().strftime("%Y-%m")
    if not re.fullmatch(r"\d{4}-\d{2}", month or ""):
        month = current_month
    else:
        try:
            date.fromisoformat(f"{month}-01")
        except ValueError:
            month = current_month
    q = q.strip()
    visible_customers = ledger["customers"]
    if customer_id > 0:
        visible_customers = [
            item for item in visible_customers
            if item.get("customer_id") == customer_id
        ]
    if q:
        q_lower = q.lower()
        visible_customers = [
            item for item in visible_customers
            if q_lower in str(item.get("customer_name") or "").lower()
        ]
    summary = summarize_finance(visible_customers)
    month_orders = []
    for customer in ledger["customers"]:
        for year in customer["years"]:
            for month_group in year["months"]:
                if month_group["month_key"] == month:
                    month_orders.extend(month_group["orders"])
    month_orders.sort(
        key=lambda item: (
            item.get("entry_date") != "unknown",
            item.get("entry_date") or "",
            int(item.get("id") or 0),
        ),
        reverse=True,
    )
    month_summary = {
        "order_count": len(month_orders),
        "customer_count": len({item.get("customer_id") for item in month_orders}),
        "order_total": round(sum(to_float(item.get("entry_amount")) for item in month_orders), 2),
        "payment_total": round(sum(to_float(item.get("allocated_payment")) for item in month_orders), 2),
        "outstanding_total": round(sum(to_float(item.get("unpaid_amount")) for item in month_orders), 2),
    }
    if view == "month":
        summary = {
            "order_total": month_summary["order_total"],
            "payment_total": month_summary["payment_total"],
            "outstanding_total": month_summary["outstanding_total"],
            "credit_total": 0.0,
        }
        return_to = f"/finance?view=month&month={month}"
    else:
        return_to = f"/finance?view=customer&customer_id={max(customer_id, 0)}"
    return templates.TemplateResponse("finance.html", {
        "request": request,
        "active": "finance",
        "finance_customers": visible_customers,
        "customer_options": customers,
        "payment_methods": payment_methods,
        "summary": summary,
        "view": view,
        "selected_customer_id": customer_id,
        "selected_month": month,
        "month_orders": month_orders,
        "month_summary": month_summary,
        "return_to": return_to,
        "unbound_order_count": ledger["unbound_order_count"],
        "unbound_order_amount": ledger["unbound_order_amount"],
        "q": q,
        "today": date.today().isoformat(),
        "saved": bool(saved),
        "deleted": bool(deleted),
        "error": error[:120],
    })


def finance_return_url(return_to: str, key: str, value: str) -> str:
    target = (return_to or "").strip()
    if not re.fullmatch(r"/finance(?:\?[A-Za-z0-9_.=&%+-]*)?", target):
        target = "/finance"
    separator = "&" if "?" in target else "?"
    return f"{target}{separator}{key}={quote_plus(value)}"


@app.post("/finance/payments")
def finance_payment_create(
    request: Request,
    customer_id: int = Form(...),
    amount: str = Form(...),
    received_on: str = Form(...),
    payment_method: str = Form(""),
    target_order_key: str = Form(""),
    note: str = Form(""),
    return_to: str = Form("/finance"),
):
    user = get_login_user(request)
    if user is None:
        return redirect_login()
    value = round(to_float(amount, 0), 2)
    try:
        received_date = date.fromisoformat(received_on).isoformat()
    except (TypeError, ValueError):
        return RedirectResponse(finance_return_url(return_to, "error", "收款日期无效"), status_code=302)
    if value <= 0:
        return RedirectResponse(finance_return_url(return_to, "error", "收款金额必须大于0"), status_code=302)

    conn = get_conn()
    customer = conn.execute("""
        SELECT id FROM customers
        WHERE id = ? AND COALESCE(note, '') != ?
    """, (customer_id, DELETED_CUSTOMER_NOTE)).fetchone()
    if customer is None:
        conn.close()
        return RedirectResponse(finance_return_url(return_to, "error", "顾客不存在或已删除"), status_code=302)
    target_business = ""
    target_order_id = 0
    target_order_key = target_order_key.strip()
    if target_order_key:
        target_business, separator, raw_order_id = target_order_key.partition(":")
        target_order_id = to_int(raw_order_id, 0)
        archive_rows = load_customer_order_archive_rows(conn)
        valid_target = separator and any(
            row.get("order_key") == target_order_key
            and to_int(row.get("customer_id"), 0) == customer_id
            for row in archive_rows
        )
        if not valid_target:
            conn.close()
            return RedirectResponse(finance_return_url(return_to, "error", "指定订单无效或不属于该顾客"), status_code=302)
    operator = str(user["display_name"] or user["username"] or "").strip()
    conn.execute("""
        INSERT INTO customer_payments (
            customer_id, amount, received_on, payment_method,
            target_business, target_order_id, note, created_by, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        customer_id, value, received_date, payment_method.strip()[:40],
        target_business, target_order_id, note.strip()[:200], operator, now_str(),
    ))
    conn.commit()
    conn.close()
    return RedirectResponse(finance_return_url(return_to, "saved", "1"), status_code=302)


@app.post("/finance/payments/{payment_id}/delete")
def finance_payment_delete(
    request: Request,
    payment_id: int,
    return_to: str = Form("/finance"),
):
    if not require_login(request):
        return redirect_login()
    conn = get_conn()
    conn.execute("DELETE FROM customer_payments WHERE id = ?", (payment_id,))
    conn.commit()
    conn.close()
    return RedirectResponse(finance_return_url(return_to, "deleted", "1"), status_code=302)


@app.get("/finance/export")
def finance_month_export(
    request: Request,
    customer_id: int = Query(0),
    month: str = Query(...),
):
    if not require_login(request):
        return redirect_login()
    if not re.fullmatch(r"\d{4}-\d{2}", month or ""):
        return PlainTextResponse("月份格式无效", status_code=400)
    try:
        date.fromisoformat(f"{month}-01")
    except ValueError:
        return PlainTextResponse("月份格式无效", status_code=400)

    conn = get_conn()
    ledger, customers, _ = load_finance_ledger(conn)
    conn.close()
    export_customers = ledger["customers"]
    customer = None
    if customer_id > 0:
        customer = next(
            (item for item in ledger["customers"] if item["customer_id"] == customer_id),
            None,
        )
        customer_row = next((dict(item) for item in customers if item["id"] == customer_id), None)
        if customer is None and customer_row is None:
            return PlainTextResponse("顾客不存在", status_code=404)
        customer_name = customer["customer_name"] if customer else customer_row["name"]
        export_customers = [customer] if customer else []
    else:
        customer_name = "全部顾客"

    month_groups = [
        item
        for group in export_customers
        for year in group["years"]
        for item in year["months"]
        if item["month_key"] == month
    ]
    month_data = {
        "entries": [],
        "orders": [order for item in month_groups for order in item["orders"]],
        "payments": [payment for item in month_groups for payment in item["payments"]],
        "order_amount": round(sum(item["order_amount"] for item in month_groups), 2),
        "payment_amount": round(sum(item["payment_amount"] for item in month_groups), 2),
        "cleared_amount": round(sum(item["cleared_amount"] for item in month_groups), 2),
        "unpaid_amount": round(sum(item["unpaid_amount"] for item in month_groups), 2),
    }
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    except ImportError:
        return PlainTextResponse("Excel导出组件尚未安装", status_code=503)

    workbook = Workbook()
    order_sheet = workbook.active
    order_sheet.title = "订单收支"
    order_headers = ["顾客", "日期", "订单号", "颜色", "数量", "型材", "应付", "实付", "收款方式", "备注"]
    order_sheet.append(order_headers)
    for order in month_data["orders"]:
        allocations = order.get("payment_allocations") or []
        payment_dates = list(dict.fromkeys(
            item.get("received_on") for item in allocations if item.get("received_on")
        ))
        methods = list(dict.fromkeys(
            item.get("payment_method") for item in allocations if item.get("payment_method")
        ))
        notes = list(dict.fromkeys(
            item.get("note") for item in allocations if item.get("note")
        ))
        order_sheet.append([
            order.get("customer_name") or customer_name,
            " / ".join(payment_dates) or order.get("entry_date") or "",
            order.get("display_order_no") or "",
            order.get("color_summary") or "",
            order.get("quantity_summary") or "",
            order.get("material_summary") or order.get("content_summary") or "",
            order.get("entry_amount") or 0,
            order.get("allocated_payment") or 0,
            " / ".join(methods),
            " / ".join(notes),
        ])

    summary_sheet = workbook.create_sheet("汇总")
    summary_sheet.append(["铝铝顺顾客月度收支统计表"])
    summary_sheet.append(["顾客", customer_name])
    summary_sheet.append(["月份", month])
    summary_sheet.append(["本月订单应收", month_data["order_amount"]])
    summary_sheet.append(["本月实际收款", month_data["payment_amount"]])
    summary_sheet.append(["本月应收已冲销", month_data["cleared_amount"]])
    summary_sheet.append(["本月订单当前未付", month_data["unpaid_amount"]])
    aggregate = (customer or {}) if customer_id > 0 else ledger["summary"]
    summary_sheet.append(["历史累计订单", aggregate.get("order_total", 0)])
    summary_sheet.append(["历史累计收款", aggregate.get("payment_total", 0)])
    summary_sheet.append(["当前试算欠款", aggregate.get("outstanding", aggregate.get("outstanding_total", 0))])
    summary_sheet.append(["当前预收余额", aggregate.get("credit", aggregate.get("credit_total", 0))])

    receipt_sheet = workbook.create_sheet("收款流水")
    receipt_headers = ["顾客", "收款日期", "收款方式", "订单号", "颜色", "数量", "型材", "应付", "本次实付", "备注"]
    receipt_sheet.append(receipt_headers)
    for payment in month_data["payments"]:
        allocations = payment.get("allocations") or []
        for allocation in allocations:
            order = allocation.get("order") or {}
            receipt_sheet.append([
                payment.get("customer_name") or order.get("customer_name") or customer_name,
                payment.get("entry_date") or "",
                payment.get("payment_method") or "",
                order.get("display_order_no") or "统一收款/预收",
                order.get("color_summary") or "",
                order.get("quantity_summary") or "",
                order.get("material_summary") or order.get("content_summary") or "",
                order.get("entry_amount") or 0,
                allocation.get("amount") or 0,
                payment.get("note") or "",
            ])

    header_fill = PatternFill("solid", fgColor="DCE8F5")
    header_font = Font(bold=True, color="17324D")
    thin_side = Side(style="thin", color="AEBCCA")
    thin_border = Border(bottom=thin_side)
    grid_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    for sheet, widths in (
        (summary_sheet, [22, 22]),
        (order_sheet, [16, 22, 22, 16, 12, 28, 14, 14, 16, 28]),
        (receipt_sheet, [16, 14, 16, 22, 16, 12, 28, 14, 14, 28]),
    ):
        sheet.freeze_panes = "A2" if sheet is not summary_sheet else None
        sheet.sheet_view.showGridLines = False
        for index, width in enumerate(widths, start=1):
            sheet.column_dimensions[chr(64 + index)].width = width
        for cell in sheet[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.border = thin_border
            cell.alignment = Alignment(vertical="center")
        for row in sheet.iter_rows():
            for cell in row:
                cell.alignment = Alignment(vertical="center", wrap_text=True)
        if sheet is not summary_sheet:
            sheet.auto_filter.ref = sheet.dimensions
    for row in order_sheet.iter_rows():
        for cell in row:
            cell.border = grid_border
    summary_sheet["A1"].font = Font(bold=True, size=16, color="17324D")
    for row in range(4, summary_sheet.max_row + 1):
        summary_sheet.cell(row=row, column=2).number_format = '¥#,##0.00'
    for row in range(2, order_sheet.max_row + 1):
        order_sheet.cell(row=row, column=7).number_format = '¥#,##0.00'
        order_sheet.cell(row=row, column=8).number_format = '¥#,##0.00'
    for row in range(2, receipt_sheet.max_row + 1):
        receipt_sheet.cell(row=row, column=8).number_format = '¥#,##0.00'
        receipt_sheet.cell(row=row, column=9).number_format = '¥#,##0.00'

    output = io.BytesIO()
    workbook.save(output)
    filename = f"{customer_name}_{month}_收支统计.xlsx"
    headers = {
        "Content-Disposition": (
            "attachment; filename=customer_statement.xlsx; "
            f"filename*=UTF-8''{quote(filename)}"
        )
    }
    return Response(
        content=output.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=headers,
    )


@app.get("/drawing-prints/batch", response_class=HTMLResponse)
def drawing_batch_print_page(request: Request, item: list[str] = Query(default=[])):
    if not require_login(request):
        return redirect_login()

    drawing_ids = []
    for raw in item:
        kind, _, id_raw = raw.partition(":")
        if kind == "drawing":
            drawing_ids.append(to_int(id_raw, 0))
    drawing_ids = [i for i in drawing_ids if i > 0]

    conn = get_conn()
    printed_at = now_str()
    if drawing_ids:
        ph = ",".join("?" for _ in drawing_ids)
        conn.execute(f"UPDATE drawing_orders SET printed_at = ? WHERE id IN ({ph})", [printed_at] + drawing_ids)
        conn.commit()
        drawing_orders = conn.execute(f"""
            SELECT *
            FROM drawing_orders
            WHERE id IN ({ph})
            ORDER BY id DESC
        """, drawing_ids).fetchall()
    else:
        drawing_orders = []
    conn.close()

    return templates.TemplateResponse("drawing_batch_print.html", {
        "request": request,
        "drawing_orders": drawing_orders,
    })


@app.get("/reports", response_class=HTMLResponse)
def reports_page(request: Request):
    if not require_login(request):
        return redirect_login()
    return RedirectResponse("/orders", status_code=302)




@app.get("/ai-analysis", response_class=HTMLResponse)
def ai_analysis_page(request: Request):
    if not require_login(request):
        return redirect_login()

    now = datetime.now()
    date_7 = (now - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    date_30 = (now - timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
    today = now.strftime("%Y-%m-%d")
    due_3 = (now + timedelta(days=3)).strftime("%Y-%m-%d")

    conn = get_conn()

    main_pool = dict(conn.execute("""
        SELECT COUNT(*) AS count,
               COALESCE(SUM(total_length_m), 0) AS meters,
               COALESCE(SUM(total_amount), 0) AS amount,
               COALESCE(AVG(total_length_m), 0) AS avg_meters,
               COALESCE(AVG(total_amount), 0) AS avg_amount
        FROM orders
        WHERE status != '已取消'
    """).fetchone())

    all_valid = dict(conn.execute("""
        SELECT COUNT(*) AS count,
               COALESCE(SUM(total_length_m), 0) AS meters,
               COALESCE(SUM(total_amount), 0) AS amount
        FROM orders
        WHERE status != '已取消'
    """).fetchone())

    recent_7 = dict(conn.execute("""
        SELECT COUNT(*) AS count,
               COALESCE(SUM(total_length_m), 0) AS meters,
               COALESCE(SUM(total_amount), 0) AS amount
        FROM orders
        WHERE status != '已取消' AND created_at >= ?
    """, (date_7,)).fetchone())

    recent_30 = dict(conn.execute("""
        SELECT COUNT(*) AS count,
               COALESCE(SUM(total_length_m), 0) AS meters,
               COALESCE(SUM(total_amount), 0) AS amount
        FROM orders
        WHERE status != '已取消' AND created_at >= ?
    """, (date_30,)).fetchone())

    delivery = dict(conn.execute("""
        SELECT
            SUM(CASE WHEN delivery_date != '' AND delivery_date < ? AND status != '已取消' THEN 1 ELSE 0 END) AS overdue_count,
            SUM(CASE WHEN delivery_date != '' AND delivery_date >= ? AND delivery_date <= ? AND status != '已取消' THEN 1 ELSE 0 END) AS due_3_count
        FROM orders
    """, (today, today, due_3)).fetchone())

    top_materials_raw = [dict(r) for r in conn.execute("""
        SELECT COALESCE(NULLIF(m.code, ''), '未编号') AS code,
               COALESCE(m.name, '未记录型材') AS name,
               COALESCE(m.color, '') AS color_name,
               COUNT(*) AS count,
               COALESCE(SUM(o.total_length_m), 0) AS meters,
               COALESCE(SUM(o.total_amount), 0) AS amount
        FROM orders o
        LEFT JOIN materials m ON m.id = o.material_id
        WHERE o.status != '已取消'
        GROUP BY o.material_id
        ORDER BY count DESC, amount DESC
        LIMIT 6
    """).fetchall()]

    top_customers_raw = [dict(r) for r in conn.execute("""
        SELECT COALESCE(c.name, '未记录客户') AS name,
               COUNT(*) AS count,
               COALESCE(SUM(o.total_length_m), 0) AS meters,
               COALESCE(SUM(o.total_amount), 0) AS amount
        FROM orders o
        LEFT JOIN customers c ON c.id = o.customer_id
        WHERE o.status != '已取消'
          AND COALESCE(c.note, '') != 'SYSTEM_DELETED_CUSTOMER'
        GROUP BY o.customer_id
        ORDER BY count DESC, amount DESC
        LIMIT 6
    """).fetchall()]

    top_faces_raw = [dict(r) for r in conn.execute("""
        SELECT CAST(face_view_mm AS TEXT) || '看面' AS name,
               COUNT(*) AS count,
               COALESCE(SUM(total_length_m), 0) AS meters,
               COALESCE(SUM(total_amount), 0) AS amount
        FROM orders
        WHERE status != '已取消'
        GROUP BY face_view_mm
        ORDER BY count DESC, amount DESC
        LIMIT 6
    """).fetchall()]

    top_widths_raw = [dict(r) for r in conn.execute("""
        SELECT CAST(matched_main_width_mm AS TEXT) || 'mm' AS name,
               COUNT(*) AS count,
               COALESCE(SUM(total_length_m), 0) AS meters,
               COALESCE(SUM(total_amount), 0) AS amount
        FROM orders
        WHERE status != '已取消'
          AND matched_main_width_mm > 0
        GROUP BY matched_main_width_mm
        ORDER BY count DESC, amount DESC
        LIMIT 6
    """).fetchall()]

    wall_ranges_raw = [dict(r) for r in conn.execute("""
        SELECT
            CASE
                WHEN wall_thickness_mm < 160 THEN '160mm以下'
                WHEN wall_thickness_mm BETWEEN 160 AND 179 THEN '160-179mm'
                WHEN wall_thickness_mm BETWEEN 180 AND 199 THEN '180-199mm'
                WHEN wall_thickness_mm BETWEEN 200 AND 219 THEN '200-219mm'
                WHEN wall_thickness_mm BETWEEN 220 AND 239 THEN '220-239mm'
                ELSE '240mm以上'
            END AS name,
            COUNT(*) AS count,
            COALESCE(SUM(total_length_m), 0) AS meters,
            COALESCE(SUM(total_amount), 0) AS amount
        FROM orders
        WHERE status != '已取消'
        GROUP BY name
        ORDER BY count DESC, amount DESC
        LIMIT 6
    """).fetchall()]

    top_products = [dict(r) for r in conn.execute("""
        SELECT product_type AS name,
               COUNT(*) AS count,
               COALESCE(SUM(total_length_m), 0) AS meters,
               COALESCE(SUM(total_amount), 0) AS amount
        FROM orders
        WHERE status != '已取消'
        GROUP BY product_type
        ORDER BY count DESC, amount DESC
        LIMIT 8
    """).fetchall()]

    latest_orders = [dict(r) for r in conn.execute("""
        SELECT o.*,
               CASE WHEN c.note = 'SYSTEM_DELETED_CUSTOMER' THEN '已删除顾客'
                    ELSE COALESCE(NULLIF(o.customer_name_snapshot, ''), c.name, '') END AS customer_name,
               COALESCE(NULLIF(o.material_code_snapshot, ''), m.code, '') AS material_code,
               COALESCE(NULLIF(o.material_name_snapshot, ''), m.name, '') AS material_name
        FROM orders o
        LEFT JOIN customers c ON c.id = o.customer_id
        LEFT JOIN materials m ON m.id = o.material_id
        WHERE o.status != '已取消'
        ORDER BY o.id DESC
        LIMIT 10
    """).fetchall()]

    drawing_orders_raw = [dict(r) for r in conn.execute("""
        SELECT d.*, c.name AS customer_name, c.note AS customer_note
        FROM drawing_orders d
        LEFT JOIN customers c ON c.id = d.customer_id
        ORDER BY d.id DESC
    """).fetchall()]

    conn.close()

    colors = ["#2563eb", "#16a34a", "#f59e0b", "#dc2626", "#7c3aed", "#0891b2", "#64748b"]

    def enrich(rows, label_builder=None):
        total_count = sum(float(r.get("count") or 0) for r in rows)
        out = []
        offset = 0.0
        for i, r in enumerate(rows):
            count = float(r.get("count") or 0)
            percent = round(count / total_count * 100, 1) if total_count > 0 else 0
            label = label_builder(r) if label_builder else r.get("name", "-")
            item = dict(r)
            item["rank"] = i + 1
            item["label"] = label
            item["percent"] = percent
            item["offset"] = round(offset, 1)
            item["color"] = colors[i % len(colors)]
            offset += percent
            out.append(item)
        return out

    top_materials = enrich(
        top_materials_raw,
        lambda r: ((r.get("code") or "未编号") + " " + (r.get("name") or "未记录型材")).strip()
    )
    top_customers = enrich(top_customers_raw)
    top_faces = enrich(top_faces_raw)
    top_widths = enrich(top_widths_raw)
    wall_ranges = enrich(wall_ranges_raw)

    drawing_type_labels = {
        "standard": "标准圆头",
        "noRound": "无圆直洞",
        "track": "轨道圆头",
        "small": "小板",
        "horn": "羊角",
        "gridArc": "格条半弧",
        "offsetArch": "偏洞圆",
        "multiHole": "多孔板",
        "sideArch": "偏弧板",
        "doubleRound": "双圆头",
        "profileArc": "弧形型材",
        "fixedArc": "固定弧件",
    }
    drawing_kind_labels = {
        "panel": "铝塑板",
        "gridArc": "格条",
        "profileArc": "外框",
        "fixedArc": "固定",
    }

    def _to_int(value, default=0):
        try:
            return int(float(value or 0))
        except (TypeError, ValueError):
            return default

    def _to_float(value, default=0.0):
        try:
            return float(value or 0)
        except (TypeError, ValueError):
            return default

    def _parse_json_object(value):
        try:
            obj = json.loads(value or "{}")
        except Exception:
            return {}
        return obj if isinstance(obj, dict) else {}

    def _accumulate(bucket, name, count=1, amount=0.0):
        name = str(name or "").strip() or "未记录"
        item = bucket.setdefault(name, {"name": name, "count": 0, "amount": 0.0})
        item["count"] += int(count or 0)
        item["amount"] += float(amount or 0)

    def _bucket_rows(bucket, limit=6):
        rows = sorted(bucket.values(), key=lambda x: (x["count"], x["amount"]), reverse=True)
        return [dict(r) for r in rows[:limit]]

    drawing_material_bucket = {}
    drawing_color_bucket = {}
    drawing_customer_bucket = {}
    drawing_shape_bucket = {}
    drawing_kind_bucket = {}
    drawing_latest_orders = []
    drawing_total_orders = 0
    drawing_total_quantity = 0
    drawing_total_amount = 0.0
    drawing_recent_7 = {"count": 0, "quantity": 0, "amount": 0.0}
    drawing_recent_30 = {"count": 0, "quantity": 0, "amount": 0.0}
    drawing_grid_count = 0
    drawing_lock_count = 0
    drawing_assembly_count = 0
    drawing_panel_count = 0
    drawing_hole_count = 0
    drawing_widths = []
    drawing_heights = []

    for row in drawing_orders_raw:
        data = _parse_json_object(row.get("drawing_json"))
        boards = data.get("boards") if isinstance(data.get("boards"), list) else []
        order_amount = _to_float(row.get("total_amount") or data.get("total_amount"))
        fallback_quantity = _to_int(row.get("quantity") or data.get("quantity"), 1)
        board_quantity = sum(max(_to_int(b.get("quantity"), 1), 1) for b in boards if isinstance(b, dict))
        order_quantity = board_quantity or fallback_quantity or 1
        created_at = str(row.get("created_at") or "")
        customer_name = (
            str(row.get("customer_name") or "").strip()
            or str(row.get("shop_name") or "").strip()
            or str(data.get("shop_name") or "").strip()
            or "未记录客户"
        )

        drawing_total_orders += 1
        drawing_total_quantity += order_quantity
        drawing_total_amount += order_amount
        if row.get("customer_note") != DELETED_CUSTOMER_NOTE:
            _accumulate(drawing_customer_bucket, customer_name, 1, order_amount)

        if created_at >= date_7:
            drawing_recent_7["count"] += 1
            drawing_recent_7["quantity"] += order_quantity
            drawing_recent_7["amount"] += order_amount
        if created_at >= date_30:
            drawing_recent_30["count"] += 1
            drawing_recent_30["quantity"] += order_quantity
            drawing_recent_30["amount"] += order_amount

        if not boards:
            boards = [{
                "kind": "panel",
                "type": "",
                "materialName": row.get("material_name") or data.get("material_name"),
                "colorName": row.get("color_name") or data.get("color_name"),
                "quantity": order_quantity,
            }]

        unit_amount = order_amount / max(order_quantity, 1)

        for board in boards:
            if not isinstance(board, dict):
                continue
            qty = max(_to_int(board.get("quantity"), 1), 1)
            item_amount = unit_amount * qty
            material_name = board.get("materialName") or row.get("material_name") or data.get("material_name") or "未记录型材"
            color_name = board.get("colorName") or row.get("color_name") or data.get("color_name") or "未记录颜色"
            kind = board.get("kind") or ""
            type_key = board.get("type") or kind or "unknown"
            type_label = drawing_type_labels.get(type_key, drawing_kind_labels.get(kind, "其他工艺"))
            kind_label = drawing_kind_labels.get(kind, "其他")

            _accumulate(drawing_material_bucket, material_name, qty, item_amount)
            _accumulate(drawing_color_bucket, color_name, qty, item_amount)
            _accumulate(drawing_shape_bucket, type_label, qty, item_amount)
            _accumulate(drawing_kind_bucket, kind_label, qty, item_amount)

            if kind == "panel" or "铝塑" in str(material_name):
                drawing_panel_count += qty
            if board.get("hasGridBars") or kind == "gridArc" or "格条" in str(material_name):
                drawing_grid_count += qty
            if board.get("hasLock"):
                drawing_lock_count += qty
            if board.get("assembly") or board.get("isAssembly") or board.get("assembled"):
                drawing_assembly_count += qty

            hole_count = _to_int(board.get("holeCount"))
            if hole_count > 0:
                drawing_hole_count += hole_count * qty

            width = _to_float(board.get("width"))
            height = _to_float(board.get("height"))
            if width > 0:
                drawing_widths.append(width)
            if height > 0:
                drawing_heights.append(height)

        drawing_latest_orders.append({
            "id": row.get("id"),
            "order_no": row.get("order_no") or "",
            "customer_name": customer_name,
            "material_name": row.get("material_name") or data.get("material_name") or "-",
            "color_name": row.get("color_name") or data.get("color_name") or "-",
            "quantity": order_quantity,
            "amount": order_amount,
            "created_at": created_at[:10],
        })

    drawing_materials = enrich(_bucket_rows(drawing_material_bucket))
    drawing_colors = enrich(_bucket_rows(drawing_color_bucket))
    drawing_customers = enrich(_bucket_rows(drawing_customer_bucket))
    drawing_shapes = enrich(_bucket_rows(drawing_shape_bucket))
    drawing_kinds = enrich(_bucket_rows(drawing_kind_bucket))

    drawing_pool = {
        "count": drawing_total_orders,
        "quantity": drawing_total_quantity,
        "amount": drawing_total_amount,
        "avg_amount": drawing_total_amount / drawing_total_orders if drawing_total_orders > 0 else 0,
        "avg_piece_amount": drawing_total_amount / drawing_total_quantity if drawing_total_quantity > 0 else 0,
    }

    drawing_grid_rate = round(drawing_grid_count / drawing_total_quantity * 100, 1) if drawing_total_quantity else 0
    drawing_lock_rate = round(drawing_lock_count / drawing_total_quantity * 100, 1) if drawing_total_quantity else 0
    drawing_assembly_rate = round(drawing_assembly_count / drawing_total_quantity * 100, 1) if drawing_total_quantity else 0
    drawing_hole_density = round(drawing_hole_count / drawing_panel_count, 1) if drawing_panel_count else 0
    avg_drawing_width = sum(drawing_widths) / len(drawing_widths) if drawing_widths else 0
    avg_drawing_height = sum(drawing_heights) / len(drawing_heights) if drawing_heights else 0
    drawing_complexity_score = min(
        99,
        round(
            42
            + len(drawing_shapes) * 4
            + drawing_grid_rate * 0.18
            + drawing_lock_rate * 0.16
            + drawing_hole_density * 4
            + (drawing_total_quantity / max(drawing_total_orders, 1)) * 2
        )
    ) if drawing_total_orders else 0
    drawing_process_score = min(
        99,
        round(58 + drawing_grid_rate * 0.12 + drawing_lock_rate * 0.12 + drawing_assembly_rate * 0.2 + min(drawing_total_orders, 20) * 0.7)
    ) if drawing_total_orders else 0

    drawing_color_summary = "暂无颜色数据"
    if drawing_colors:
        drawing_color_summary = f"{drawing_colors[0]['name']} 占比 {drawing_colors[0]['percent']}%，是当前雕弯主色。"

    drawing_customer_summary = "暂无客户数据"
    if drawing_customers:
        drawing_customer_summary = f"{drawing_customers[0]['name']} 贡献最多订单，占比 {drawing_customers[0]['percent']}%。"

    drawing_shape_summary = "暂无工艺数据"
    if drawing_shapes:
        drawing_shape_summary = f"{drawing_shapes[0]['name']} 当前最多，占比 {drawing_shapes[0]['percent']}%。"

    drawing_insights = []

    def add_drawing(level, title, text):
        drawing_insights.append({"level": level, "title": title, "text": text})

    if drawing_total_orders == 0:
        add_drawing("normal", "暂无雕弯样本", "当前还没有雕刻与弯圆订单，录入后会自动形成颜色、客户和工艺判断。")
    else:
        if drawing_colors:
            r = drawing_colors[0]
            if r["percent"] >= 65:
                add_drawing("good", "主色非常明确", f"{r['name']} 占 {r['percent']}%，可作为默认备料色和样图展示色，减少客户选择成本。")
            else:
                add_drawing("normal", "颜色结构较分散", f"当前主色为 {r['name']}，但占比 {r['percent']}%，建议保留多色展示。")

        if drawing_customers:
            r = drawing_customers[0]
            if r["percent"] >= 45:
                add_drawing("warn", "客户集中度偏高", f"{r['name']} 占 {r['percent']}%，这类客户应优先维护交付稳定性，同时避免排产被单一客户牵引。")
            else:
                add_drawing("good", "客户结构有弹性", f"最大客户 {r['name']} 占 {r['percent']}%，雕弯需求来源相对健康。")

        if drawing_shapes:
            r = drawing_shapes[0]
            add_drawing("normal", "工艺路径可标准化", f"{r['name']} 出现最多，建议把这类图纸参数做成默认模板，减少重复标注。")

        if drawing_grid_rate >= 30:
            add_drawing("good", "格条配套率可观", f"格条相关件占 {drawing_grid_rate}%，说明客户能接受成套出图，可继续强化配套销售。")
        else:
            add_drawing("warn", "格条配套仍有空间", f"当前格条相关件占 {drawing_grid_rate}%，可在圆弧、羊角、双圆头订单里主动提示配格条。")

        if drawing_lock_rate > 0:
            add_drawing("normal", "锁孔需求需要前置确认", f"锁孔相关件占 {drawing_lock_rate}%，建议接单时固定询问左右方向、宽高和下距，减少返工沟通。")

        add_drawing("good", "综合工艺指数", f"当前雕弯复杂度评分 {drawing_complexity_score}/100，工艺覆盖已经具备展示价值，适合对外强调“可视化出图 + 价格明细”。")

    main_count = int(main_pool["count"] or 0)
    main_meters = float(main_pool["meters"] or 0)
    main_amount = float(main_pool["amount"] or 0)
    avg_meter_price = main_amount / main_meters if main_meters > 0 else 0

    material_summary = "暂无型材使用数据"
    if top_materials:
        material_summary = f"{top_materials[0]['label']} 使用最多，占比 {top_materials[0]['percent']}%"

    customer_summary = "暂无客户订单数据"
    if top_customers:
        customer_summary = f"{top_customers[0]['name']} 当前订单最多，占比 {top_customers[0]['percent']}%"

    face_summary = "暂无看面数据"
    if top_faces:
        face_summary = f"{top_faces[0]['name']} 为当前主力看面"

    width_summary = "暂无面宽数据"
    if top_widths:
        width_summary = f"{top_widths[0]['name']} 面宽使用最集中"

    insights = []

    def add(level, title, text):
        insights.append({"level": level, "title": title, "text": text})

    if main_count == 0:
        add("normal", "暂无订单样本", "当前订单数量较少，暂时无法形成稳定的经营判断。")
    else:
        if top_materials:
            r = top_materials[0]
            add("good", "主力型材明确", f"{r['label']} 使用最多，共 {int(r['count'])} 单，占比 {r['percent']}%，建议优先维护该型材库存和报价。")

        if top_customers:
            r = top_customers[0]
            if r["percent"] >= 40:
                add("warn", "客户集中度较高", f"{r['name']} 当前订单占比 {r['percent']}%，应重点维护，同时适当拓展其他客户来源。")
            else:
                add("normal", "客户结构较均衡", f"当前最大客户 {r['name']} 占比 {r['percent']}%，订单来源相对分散。")

        if top_faces:
            r = top_faces[0]
            add("normal", "看面偏好稳定", f"{r['name']} 当前使用最多，可作为门店报价和展示的优先规格。")

        if top_widths:
            r = top_widths[0]
            add("normal", "面宽需求集中", f"{r['name']} 当前订单最多，后续可重点检查对应墙厚匹配规则。")

        if wall_ranges:
            r = wall_ranges[0]
            add("normal", "墙厚区间集中", f"墙厚主要集中在 {r['name']}，说明当前订单以常规墙体为主。")

        overdue_count = int(delivery["overdue_count"] or 0)
        due_3_count = int(delivery["due_3_count"] or 0)

        if overdue_count > 0:
            add("warn", "交货时间需核对", f"当前有 {overdue_count} 张订单超过交货时间，建议核对是否已实际完成。")
        elif due_3_count > 0:
            add("warn", "近期交货较近", f"未来 3 天内有 {due_3_count} 张订单到交货时间，建议提前安排。")
        else:
            add("good", "交货压力较低", "当前未发现明显临近或超期交货压力。")

    return templates.TemplateResponse("ai_analysis.html", {
        "request": request,
        "active": "ai_analysis",
        "main_pool": main_pool,
        "all_valid": all_valid,
        "recent_7": recent_7,
        "recent_30": recent_30,
        "delivery": delivery,
        "avg_meter_price": avg_meter_price,
        "top_materials": top_materials,
        "top_customers": top_customers,
        "top_faces": top_faces,
        "top_widths": top_widths,
        "wall_ranges": wall_ranges,
        "top_products": top_products,
        "latest_orders": latest_orders,
        "material_summary": material_summary,
        "customer_summary": customer_summary,
        "face_summary": face_summary,
        "width_summary": width_summary,
        "insights": insights,
        "drawing_pool": drawing_pool,
        "drawing_recent_7": drawing_recent_7,
        "drawing_recent_30": drawing_recent_30,
        "drawing_materials": drawing_materials,
        "drawing_colors": drawing_colors,
        "drawing_customers": drawing_customers,
        "drawing_shapes": drawing_shapes,
        "drawing_kinds": drawing_kinds,
        "drawing_latest_orders": drawing_latest_orders[:10],
        "drawing_color_summary": drawing_color_summary,
        "drawing_customer_summary": drawing_customer_summary,
        "drawing_shape_summary": drawing_shape_summary,
        "drawing_insights": drawing_insights,
        "drawing_grid_rate": drawing_grid_rate,
        "drawing_lock_rate": drawing_lock_rate,
        "drawing_assembly_rate": drawing_assembly_rate,
        "drawing_hole_density": drawing_hole_density,
        "drawing_complexity_score": drawing_complexity_score,
        "drawing_process_score": drawing_process_score,
        "avg_drawing_width": avg_drawing_width,
        "avg_drawing_height": avg_drawing_height,
    })


@app.get("/drawing-tool", response_class=HTMLResponse)
def drawing_tool_page(request: Request):
    if not require_login(request):
        return redirect_login()

    ensure_drawing_order_tables()
    drawing_catalog = drawing_material_context()
    return templates.TemplateResponse("drawing_tool.html", {
        "request": request,
        "active": "drawing_tool",
        "today": datetime.now().strftime("%Y. %-m. %-d"),
        "drawing_defaults": default_drawing_price_context(),
        "drawing_materials": drawing_catalog["materials"],
        "drawing_colors": drawing_catalog["colors"],
    })


@app.get("/drawing-orders", response_class=HTMLResponse)
def drawing_orders_page(request: Request):
    if not require_login(request):
        return redirect_login()

    return RedirectResponse("/drawing-prints", status_code=302)


@app.get("/drawing-orders/{order_id}", response_class=HTMLResponse)
def drawing_order_detail_page(request: Request, order_id: int):
    if not require_login(request):
        return redirect_login()

    ensure_drawing_order_tables()
    conn = get_conn()
    row = conn.execute("SELECT * FROM drawing_orders WHERE id = ?", (order_id,)).fetchone()
    conn.close()
    if not row:
        return RedirectResponse("/drawing-orders", status_code=302)

    try:
        price_detail = json.loads(row["price_detail_json"] or "[]")
    except Exception:
        price_detail = []
    try:
        drawing = json.loads(row["drawing_json"] or "{}")
    except Exception:
        drawing = {}

    order_view = summarize_drawing_order(row)

    return templates.TemplateResponse("drawing_order_detail.html", {
        "request": request,
        "active": "drawing_prints",
        "order": order_view,
        "price_detail": price_detail,
        "drawing": drawing,
    })


@app.post("/drawing-orders/{order_id}/delete")
def drawing_order_delete(request: Request, order_id: int):
    if not require_login(request):
        return redirect_login()

    ensure_drawing_order_tables()
    conn = get_conn()
    row = conn.execute("SELECT image_file FROM drawing_orders WHERE id = ?", (order_id,)).fetchone()
    if row:
        remove_drawing_image_file(row["image_file"])
        conn.execute("DELETE FROM drawing_orders WHERE id = ?", (order_id,))
        conn.commit()
    conn.close()

    return RedirectResponse("/drawing-prints", status_code=302)


@app.get("/drawing-orders/{order_id}/image")
def drawing_order_image(request: Request, order_id: int):
    if not require_login(request):
        return redirect_login()

    ensure_drawing_order_tables()
    conn = get_conn()
    row = conn.execute("SELECT image_file FROM drawing_orders WHERE id = ?", (order_id,)).fetchone()
    conn.close()
    if not row or not row["image_file"]:
        return RedirectResponse("/drawing-orders", status_code=302)

    image_path = os.path.abspath(os.path.join(DRAWING_IMAGE_DIR, row["image_file"]))
    image_root = os.path.abspath(DRAWING_IMAGE_DIR)
    if not image_path.startswith(image_root + os.sep) or not os.path.exists(image_path):
        return RedirectResponse("/drawing-orders", status_code=302)

    return FileResponse(image_path, media_type="image/png")


@app.get("/drawing-orders/{order_id}/glass", response_class=HTMLResponse)
def drawing_order_glass_page(request: Request, order_id: int):
    if not require_login(request):
        return redirect_login()

    ensure_drawing_order_tables()
    conn = get_conn()
    row = conn.execute("SELECT * FROM drawing_orders WHERE id = ?", (order_id,)).fetchone()
    conn.close()
    if not row:
        return RedirectResponse("/drawing-orders", status_code=302)

    try:
        drawing = json.loads(row["drawing_json"] or "{}")
    except Exception:
        drawing = {}
    glass_items = build_glass_items_from_drawing(drawing)

    order_view = summarize_drawing_order(row)

    return templates.TemplateResponse("drawing_glass.html", {
        "request": request,
        "active": "drawing_prints",
        "order": order_view,
        "drawing": drawing,
        "glass_items": glass_items,
    })


@app.post("/api/drawing-orders")
async def drawing_order_create_api(request: Request):
    if not require_login(request):
        return JSONResponse({"ok": False, "message": "not logged in"}, status_code=401)

    ensure_drawing_order_tables()
    try:
        payload = await request.json()
        image_bytes = decode_png_data_url(payload.get("image_data", ""))
        drawing = normalize_drawing_payload(payload.get("drawing") or {})
    except DrawingValidationError as exc:
        return JSONResponse({"ok": False, "message": str(exc)}, status_code=400)
    except Exception:
        return JSONResponse({"ok": False, "message": "图片或图纸数据无效"}, status_code=400)

    if len(image_bytes) > 12 * 1024 * 1024:
        return JSONResponse({"ok": False, "message": "图片过大"}, status_code=400)

    shop_name = str(drawing.get("shop_name") or "")[:80]
    customer_id, shop_name = resolve_drawing_customer(drawing.get("customer_id"), shop_name)
    drawing["customer_id"] = customer_id
    drawing["shop_name"] = shop_name
    drawing["manual_order_no"] = drawing_display_order_no(drawing)

    customer_row = None
    if customer_id:
        conn = get_conn()
        customer_row = conn.execute(
            "SELECT * FROM customers WHERE id = ?", (customer_id,)
        ).fetchone()
        conn.close()
    customer_prices = customer_drawing_prices(customer_row)
    catalog = drawing_material_context()
    quote = calculate_drawing_price(drawing, catalog["materials"], customer_prices)

    client_total = max(to_float(drawing.get("total_amount"), 0), 0)
    calculated_total = quote["total"]
    if abs(client_total - calculated_total) > 0.01:
        return JSONResponse({
            "ok": False,
            "message": "价格已更新，请刷新页面后重新出单",
            "client_total": client_total,
            "calculated_total": calculated_total,
        }, status_code=409)

    drawing["schema_version"] = DRAWING_SCHEMA_VERSION
    drawing["total_amount"] = calculated_total
    drawing["quantity"] = quote["panel_count"]
    drawing["grid_pair_quantity"] = quote["grid_pair_count"]
    drawing["price_summary"] = {
        "board_material": quote["board_material"],
        "board_process": quote["board_process"],
        "grid_material": round(quote["grid_material"], 2),
        "grid_process": quote["grid_process"],
        "calculated_total": quote["calculated_total"],
        "discount_total": quote["discount_total"],
        "total": quote["total"],
        "price_label": "特价客户" if customer_prices["is_special"] else "规格默认价",
    }

    order_no = make_drawing_order_no()
    image_file = f"{order_no}.png"
    image_path = os.path.join(DRAWING_IMAGE_DIR, image_file)
    with open(image_path, "wb") as file_handle:
        file_handle.write(image_bytes)

    now = now_str()
    created_by = request.session.get("username") or request.session.get("user") or ""
    material_name = str(drawing.get("material_name") or "")[:120]
    color_name = str(drawing.get("color_name") or "")[:80]
    global_remark = str(drawing.get("global_remark") or "")[:200]
    red_remark = str(drawing.get("red_remark") or "")[:200]

    try:
        conn = get_conn()
        cursor = conn.execute("""
            INSERT INTO drawing_orders (
                order_no, customer_id, shop_name, material_name, color_name,
                global_remark, red_remark, quantity, total_amount,
                client_total_amount, calculated_total_amount, price_audit_status,
                schema_version, price_detail_json, drawing_json, image_file,
                created_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            order_no, customer_id, shop_name, material_name, color_name,
            global_remark, red_remark, quote["panel_count"], calculated_total,
            client_total, quote["calculated_total"], "verified",
            DRAWING_SCHEMA_VERSION,
            json.dumps(quote["lines"], ensure_ascii=False),
            json.dumps(drawing, ensure_ascii=False), image_file,
            created_by, now, now,
        ))
        conn.commit()
        new_id = cursor.lastrowid
        conn.close()
    except Exception:
        remove_drawing_image_file(image_file)
        raise

    return {
        "ok": True,
        "id": new_id,
        "order_no": order_no,
        "total_amount": calculated_total,
        "url": f"/drawing-orders/{new_id}",
    }


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request):
    if not require_login(request):
        return redirect_login()

    return templates.TemplateResponse("settings.html", {
        "request": request,
        "active": "settings",
    })
