"""Authoritative DW pricing engine.

The browser renders an estimate for responsiveness. Saved orders are recalculated
with this module so quantity, customer pricing, color extras, and assembly fees
cannot drift between screens.
"""

import math
from dataclasses import dataclass

from app.drawing_domain import item_quantity


DEFAULT_PRICES = {
    "board_material_price": 215.0,
    "grid_material_price": 6.0,
    "board_process_price": 50.0,
    "grid_process_price": 25.0,
}
def _number(value, default=0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) and number >= 0 else default


def _truthy(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() not in {"", "0", "false", "no", "off"}


def _owned(note, *targets: str) -> bool:
    text = str(note or "")
    return "顾客自带材料" in text or any(target in text for target in targets)


def _half_ellipse_length(a: float, b: float) -> float:
    a = max(a, 0.5)
    b = max(b, 0.5)
    return math.pi * (3 * (a + b) - math.sqrt((3 * a + b) * (a + 3 * b))) / 2


def _standalone_arc_length(item: dict) -> float:
    width = max(_number(item.get("width"), 1), 1)
    rise = max(_number(item.get("rise"), 1), 1)
    side = _number(item.get("sideLeave"))
    return _half_ellipse_length(width / 2, rise) + side * 2


def _double_round_geometry(item: dict) -> tuple[float, float, float]:
    width = max(_number(item.get("width"), 1), 1)
    height = max(_number(item.get("height"), 1), 1)
    inset = _number(item.get("inset", item.get("insetLeft")))
    inset = min(inset, max((width - 1) / 2, 0))
    inner_width = max(width - inset * 2, 1)
    radius = inner_width / 2
    symmetric = item.get("doubleRoundSymmetric", True) is not False
    top_gap = min(_number(item.get("doubleRoundTopGap", item.get("topGap")), 150), max(height - 2, 0))
    bottom_gap = top_gap if symmetric else _number(item.get("doubleRoundBottomGap", item.get("bottomGap")), top_gap)
    bottom_gap = min(bottom_gap, max(height - top_gap - 1, 0))
    middle = min(
        _number(item.get("doubleRoundGap"), 200),
        max(height - top_gap - bottom_gap - radius * 2, 0),
    )
    available = max(height - top_gap - bottom_gap - middle, 1)
    if symmetric:
        top_length = available / 2
    else:
        requested = _number(item.get("doubleRoundTopLength"), available / 2)
        top_length = min(max(requested, radius), max(available - radius, radius))
    return radius, top_length, max(available - top_length, 1)


def panel_grid_length(item: dict) -> float:
    board_type = item.get("type") or "standard"
    if board_type == "horn":
        foot = _number(item.get("hornFoot"))
        radius = max((_number(item.get("width"), 1) - foot * 2) / 2, 1)
        return math.pi * radius
    if board_type == "holes":
        if item.get("holeShape") == "square":
            return 0
        count = min(max(int(_number(item.get("holeCount"), 1)), 1), 12)
        return math.pi * max(_number(item.get("holeSize"), 1), 1) * count
    if board_type == "offsetArch":
        width = max(_number(item.get("width"), 1), 1)
        radius = max(_number(item.get("archRadius"), width), 1)
        chord = min(math.sqrt(width * width + radius * radius), radius * 2)
        return radius * 2 * math.asin(chord / (2 * radius))
    if board_type == "doubleRound":
        radius, top_length, bottom_length = _double_round_geometry(item)
        return (
            math.pi * radius * 2
            + max(top_length - radius, 0) * 2
            + max(bottom_length - radius, 0) * 2
        )

    width = max(_number(item.get("width"), 1), 1)
    height = max(_number(item.get("height"), 1), 1)
    inset = _number(item.get("inset", item.get("insetLeft")))
    inner_width = max(width - inset * 2, 1)
    inner_height = max(height - _number(item.get("topGap")) - _number(item.get("bottomGap")), 1)
    radius = min(inner_width / 2, inner_height / 2)
    if board_type == "track":
        return math.pi * radius * 2 + max(inner_height - radius * 2, 0) * 2
    if board_type == "standard":
        return math.pi * radius + max(inner_height - radius, 0) * 2
    return 0


def _grid_pair_count(item: dict) -> int:
    quantity = item_quantity(item)
    if item.get("type") == "holes":
        return quantity * min(max(int(_number(item.get("holeCount"), 1)), 1), 12)
    if item.get("type") == "doubleRound":
        return quantity * 2
    return quantity


def _grid_extra_length(item: dict) -> float:
    if item.get("type") == "holes":
        return min(max(int(_number(item.get("holeCount"), 1)), 1), 12) * 300
    if item.get("type") == "doubleRound":
        return 1200
    return 600


@dataclass(frozen=True)
class MaterialPrice:
    unit_price: float
    process_price: float
    unit: str
    kind: str
    size_limit_mm: float
    size_extra_price: float
    horn_pair_price: float
    assembly_price: float


class PriceCatalog:
    def __init__(self, materials: list[dict], customer: dict | None = None):
        self.materials = {str(item.get("name") or ""): item for item in materials}
        self.customer = customer or {}

    def get(self, name: str, fallback_kind: str) -> MaterialPrice:
        material = self.materials.get(name, {})
        kind = str(material.get("dw_kind") or fallback_kind)
        fallbacks = {
            "board": (DEFAULT_PRICES["board_material_price"], DEFAULT_PRICES["board_process_price"]),
            "grid": (DEFAULT_PRICES["grid_material_price"], DEFAULT_PRICES["grid_process_price"]),
            "frame": (0.0, 0.0),
            "fixed": (80.0, 120.0),
        }
        fallback_unit, fallback_process = fallbacks.get(kind, (0.0, 0.0))
        unit_price = _number(material.get("unit_price"), fallback_unit)
        process_price = _number(material.get("process_price"), fallback_process)

        if self.customer.get("is_special"):
            special = (self.customer.get("material_prices") or {}).get(name) or {}
            unit_price = _number(special.get("unit_price"), unit_price)
            process_price = _number(special.get("process_price"), process_price)

        color = self.customer.get("active_color", "")
        extras = material.get("color_prices") or {}
        unit_price += _number(extras.get(color), 0)
        return MaterialPrice(
            unit_price=unit_price,
            process_price=process_price,
            unit=str(material.get("unit") or ""),
            kind=kind,
            size_limit_mm=_number(material.get("size_limit_mm")),
            size_extra_price=_number(material.get("size_extra_price")),
            horn_pair_price=_number(material.get("horn_pair_price")),
            assembly_price=_number(material.get("assembly_price")),
        )

    def for_item(self, item: dict, name: str, fallback_kind: str) -> MaterialPrice:
        color = str(item.get("colorName") or item.get("color_name") or "")
        scoped_customer = dict(self.customer)
        scoped_customer["active_color"] = color
        return PriceCatalog(list(self.materials.values()), scoped_customer).get(name, fallback_kind)


def calculate_drawing_price(
    drawing: dict,
    materials: list[dict],
    customer_prices: dict | None = None,
) -> dict:
    catalog = PriceCatalog(materials, customer_prices)
    totals = {
        "panel_count": 0,
        "grid_pair_count": 0,
        "profile_support_count": 0,
        "board_material": 0.0,
        "board_process": 0.0,
        "grid_material": 0.0,
        "grid_process": 0.0,
    }
    lines: list[str] = []

    for index, item in enumerate(drawing.get("boards") or [], start=1):
        quantity = item_quantity(item)
        kind = item.get("kind") or "panel"
        if kind == "gridArc":
            name = str(item.get("gridType") or "13*13格条")
            price = catalog.for_item(item, name, "grid")
            raw_length = _standalone_arc_length(item)
            billed_length = raw_length + 600
            material_fee = 0 if _owned(item.get("remark"), "顾客自带格条") else billed_length / 1000 * price.unit_price
            totals["grid_pair_count"] += quantity
            totals["grid_material"] += material_fee * quantity
            totals["grid_process"] += price.process_price * quantity
            lines.append(f"第{index}项{name}{quantity}对：材料{material_fee * quantity:.2f}元，加工{price.process_price * quantity:.2f}元")
            continue

        if kind == "profileArc":
            name = str(item.get("profileMaterialName") or "")
            fallback_kind = "fixed" if item.get("profileCategory") == "fixed" else "frame"
            price = catalog.for_item(item, name, fallback_kind)
            fixed = price.kind == "fixed" or item.get("profileCategory") == "fixed" or "4016" in name
            length_pricing = "米" in price.unit or "/m" in price.unit.lower() or "每米" in price.unit
            billed_length = _standalone_arc_length(item) + 600
            owned = _owned(item.get("remark"), "顾客自带型材")
            if owned:
                material_fee = 0
            elif length_pricing and not fixed:
                material_fee = billed_length / 1000 * price.unit_price
            else:
                material_fee = price.unit_price
            assembly = price.assembly_price if fixed and _truthy(item.get("assembled")) else 0
            if "对" in price.unit:
                totals["grid_pair_count"] += quantity
            else:
                totals["profile_support_count"] += quantity
            totals["grid_material"] += material_fee * quantity
            totals["grid_process"] += (price.process_price + assembly) * quantity
            lines.append(f"第{index}项{name}{quantity}{price.unit or '支'}：材料{material_fee * quantity:.2f}元，加工及组装{(price.process_price + assembly) * quantity:.2f}元")
            continue

        quantity = item_quantity(item)
        totals["panel_count"] += quantity
        name = str(item.get("materialName") or drawing.get("material_name") or "8MM铝塑板")
        price = catalog.for_item(item, name, "board")
        owned = _owned(item.get("remark"), "顾客自带板子")
        material_fee = 0 if owned else price.unit_price * quantity
        extra = 0.0
        if (
            item.get("type") == "small"
            and price.size_limit_mm > 0
            and min(_number(item.get("width")), _number(item.get("height"))) > price.size_limit_mm
        ):
            extra = price.size_extra_price
        process_fee = (price.process_price + extra) * quantity
        totals["board_material"] += material_fee
        totals["board_process"] += process_fee
        lines.append(f"第{index}项{name}{quantity}块：材料{material_fee:.2f}元，加工{process_fee:.2f}元")

        if not _truthy(item.get("hasGridBars")):
            continue
        raw_length = panel_grid_length(item)
        if raw_length <= 0:
            continue
        grid_name = str(item.get("gridType") or "13*13格条")
        grid_price = catalog.for_item(item, grid_name, "grid")
        pair_count = _grid_pair_count(item)
        totals["grid_pair_count"] += pair_count
        grid_owned = _owned(item.get("remark"), "顾客自带格条")
        if item.get("type") == "horn" and grid_price.horn_pair_price > 0:
            grid_material = 0 if grid_owned else grid_price.horn_pair_price * quantity
            grid_process = 0
        else:
            billed_length = raw_length + _grid_extra_length(item)
            grid_material = 0 if grid_owned else billed_length / 1000 * grid_price.unit_price * quantity
            grid_process = grid_price.process_price * pair_count
        totals["grid_material"] += grid_material
        totals["grid_process"] += grid_process
        lines.append(f"第{index}项配{grid_name}{pair_count}对：材料{grid_material:.2f}元，加工{grid_process:.2f}元")

    raw_total = sum(
        totals[key]
        for key in ("board_material", "board_process", "grid_material", "grid_process")
    )
    calculated_total = math.floor(max(raw_total, 0))
    price_summary = drawing.get("price_summary") or {}
    discount_value = price_summary.get("discount_total")
    discount_total = None if discount_value in (None, "") else math.floor(_number(discount_value))
    total = calculated_total if discount_total is None else discount_total
    if discount_total is not None:
        difference = calculated_total - discount_total
        if difference > 0:
            lines.append(f"已优惠{difference}元，合计{discount_total}元")
        elif difference < 0:
            lines.append(f"手动加价{abs(difference)}元，合计{discount_total}元")
    lines.append(f"合计：{total}元")
    return {
        **totals,
        "calculated_total_raw": raw_total,
        "calculated_total": calculated_total,
        "discount_total": discount_total,
        "total": total,
        "lines": lines,
    }
