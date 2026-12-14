"""DW drawing contracts and geometry shared by save, history, and glass views."""

from copy import deepcopy


DRAWING_SCHEMA_VERSION = 1
GLASS_INSET_MM = 1.5
MAX_DRAWING_ITEMS = 64

PANEL_TYPES = {
    "standard",
    "square",
    "track",
    "doubleRound",
    "holes",
    "offsetArch",
    "horn",
    "small",
}
ITEM_KINDS = {"panel", "gridArc", "profileArc"}

SHAPE_CONTRACTS = {
    "standard": {"label": "标准", "glass": True, "grid": True},
    "square": {"label": "无圆", "glass": True, "grid": False},
    "track": {"label": "轨道", "glass": True, "grid": True},
    "doubleRound": {"label": "双圆头", "glass": True, "grid": True, "glass_count": 2},
    "holes": {"label": "单/多孔", "glass": True, "grid": "circle_only"},
    "offsetArch": {"label": "偏洞圆", "glass": True, "grid": True},
    "horn": {"label": "羊角", "glass": True, "grid": True},
    "small": {"label": "小板", "glass": False, "grid": False},
}


class DrawingValidationError(ValueError):
    pass


def _number(value, default=0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if number >= 0 else default


def _integer(value, default=0, minimum=0, maximum=999) -> int:
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        number = default
    return min(max(number, minimum), maximum)


def _truthy(value, default=False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in {"", "0", "false", "no", "off"}


def _text(value, limit=200) -> str:
    return str(value or "").strip()[:limit]


def _fmt_mm(value) -> str:
    number = _number(value)
    if abs(number - round(number)) < 0.05:
        return str(int(round(number)))
    return f"{number:.1f}".rstrip("0").rstrip(".")


def item_quantity(item: dict) -> int:
    return _integer(item.get("quantity"), 1, 1, 99)


def normalize_drawing_payload(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise DrawingValidationError("图纸数据格式不正确")

    drawing = deepcopy(raw)
    drawing["schema_version"] = DRAWING_SCHEMA_VERSION
    for key, limit in {
        "shop_name": 80,
        "manual_order_no": 80,
        "material_name": 120,
        "color_name": 80,
        "global_remark": 200,
        "red_remark": 200,
    }.items():
        drawing[key] = _text(drawing.get(key), limit)

    boards = drawing.get("boards")
    if not isinstance(boards, list):
        raise DrawingValidationError("图纸项目必须是列表")
    if not boards:
        raise DrawingValidationError("请至少生成一个图形")
    if len(boards) > MAX_DRAWING_ITEMS:
        raise DrawingValidationError(f"单张图纸最多保存 {MAX_DRAWING_ITEMS} 个图形")

    normalized = []
    for index, source in enumerate(boards, start=1):
        if not isinstance(source, dict):
            raise DrawingValidationError(f"第 {index} 个图形格式不正确")
        item = deepcopy(source)
        kind = item.get("kind") or "panel"
        if kind == "board":
            kind = "panel"
        if kind not in ITEM_KINDS:
            raise DrawingValidationError(f"第 {index} 个图形类型不受支持")
        item["kind"] = kind
        item["quantity"] = item_quantity(item)
        item["boardNo"] = _text(item.get("boardNo"), 80)
        item["remark"] = _text(item.get("remark"), 200)
        item["colorName"] = _text(item.get("colorName", item.get("color_name")), 80)

        if kind == "panel":
            board_type = item.get("type") or "standard"
            if board_type not in PANEL_TYPES:
                raise DrawingValidationError(f"第 {index} 个板型不受支持: {board_type}")
            item["type"] = board_type
            item["width"] = _number(item.get("width"))
            item["height"] = _number(item.get("height"))
            if item["width"] <= 0 or item["height"] <= 0:
                raise DrawingValidationError(f"第 {index} 个板件的宽高必须大于 0")
            item["materialName"] = _text(item.get("materialName"), 120)
            item["hasGridBars"] = _truthy(item.get("hasGridBars"))
            item["holeCount"] = _integer(item.get("holeCount"), 1, 1, 12)
            item["doubleRoundSymmetric"] = _truthy(
                item.get("doubleRoundSymmetric"), True
            )
        elif kind == "gridArc":
            item["width"] = _number(item.get("width"))
            item["rise"] = _number(item.get("rise"))
            if item["width"] <= 0 or item["rise"] <= 0:
                raise DrawingValidationError(f"第 {index} 个格条的宽和拱高必须大于 0")
            item["gridType"] = _text(item.get("gridType"), 120)
        else:
            item["width"] = _number(item.get("width"))
            item["rise"] = _number(item.get("rise"))
            if item["width"] <= 0 or item["rise"] <= 0:
                raise DrawingValidationError(f"第 {index} 个型材的宽和拱高必须大于 0")
            item["profileCategory"] = (
                "fixed" if item.get("profileCategory") == "fixed" else "frame"
            )
            item["profileMaterialName"] = _text(item.get("profileMaterialName"), 120)
            item["assembled"] = _truthy(item.get("assembled"))
        normalized.append(item)

    drawing["boards"] = normalized
    drawing["quantity"] = sum(
        item_quantity(item) for item in normalized if item["kind"] == "panel"
    )
    return drawing


def build_glass_items_from_drawing(drawing: dict) -> list[dict]:
    boards = drawing.get("boards") if isinstance(drawing, dict) else []
    if not isinstance(boards, list):
        return []

    items: list[dict] = []
    panel_sequence = 0
    for raw in boards:
        if not isinstance(raw, dict) or raw.get("kind", "panel") not in {"panel", "board"}:
            continue
        board_type = raw.get("type") or "standard"
        if board_type not in PANEL_TYPES or not SHAPE_CONTRACTS[board_type]["glass"]:
            continue

        panel_sequence += 1
        quantity = item_quantity(raw)
        base_label = _text(raw.get("boardNo"), 80) or f"第{panel_sequence}块"
        label = f"{base_label} x{quantity}" if quantity > 1 else base_label
        width = _number(raw.get("width"))
        height = _number(raw.get("height"))
        inset = _number(raw.get("inset", raw.get("insetLeft")))
        top_gap = _number(raw.get("topGap"))
        bottom_gap = _number(raw.get("bottomGap"))
        if width <= 0 or height <= 0:
            continue

        common_note = "洞口轮廓四周统一内缩1.5"
        if board_type == "horn":
            foot = _number(raw.get("hornFoot"))
            glass_width = max(width - foot * 2, 1)
            glass_height = height - top_gap
            if glass_height <= 0:
                continue
            radius = glass_width / 2
            items.append({
                "shape": "arch",
                "label": label,
                "source_type": "羊角",
                "width": _fmt_mm(glass_width),
                "radius": _fmt_mm(radius),
                "side_h": _fmt_mm(max(glass_height - radius, 0)),
                "total_h": _fmt_mm(glass_height),
                "svg_w": glass_width,
                "svg_h": glass_height,
                "note": "羊角不内缩，玻璃高=玻璃总高-上距",
            })
            continue

        if board_type == "holes":
            hole_count = _integer(raw.get("holeCount"), 1, 1, 12)
            hole_shape = raw.get("holeShape") or "circle"
            glass_size = max(_number(raw.get("holeSize"), 1) - GLASS_INSET_MM * 2, 1)
            for hole_index in range(hole_count):
                hole_label = label
                if hole_count > 1:
                    hole_label = f"{base_label}-孔{hole_index + 1}"
                    if quantity > 1:
                        hole_label += f" x{quantity}"
                if hole_shape == "square":
                    items.append({
                        "shape": "rect", "label": hole_label, "source_type": "方孔",
                        "width": _fmt_mm(glass_size), "height": _fmt_mm(glass_size),
                        "svg_w": glass_size, "svg_h": glass_size, "note": common_note,
                    })
                else:
                    items.append({
                        "shape": "circle", "label": hole_label, "source_type": "圆孔",
                        "diameter": _fmt_mm(glass_size), "radius": _fmt_mm(glass_size / 2),
                        "svg_w": glass_size, "svg_h": glass_size, "note": common_note,
                    })
            continue

        if board_type == "offsetArch":
            arch_inset = _number(raw.get("archInset"), 103)
            arch_radius = max(_number(raw.get("archRadius"), width), 1)
            arch_bottom_gap = _number(raw.get("archBottomGap"), arch_inset)
            cut_width = max(width - arch_inset * 2, 1)
            cut_height = max(height - arch_inset - arch_bottom_gap, 1)
            glass_width = max(cut_width - GLASS_INSET_MM * 2, 1)
            glass_height = max(cut_height - GLASS_INSET_MM * 2, 1)
            radius = max(arch_radius - arch_inset - GLASS_INSET_MM, 1)
            items.append({
                "shape": "offset_arch", "label": label, "source_type": "偏洞圆",
                "width": _fmt_mm(glass_width), "radius": _fmt_mm(radius),
                "total_h": _fmt_mm(glass_height), "svg_w": glass_width,
                "svg_h": glass_height, "svg_radius": radius, "note": common_note,
            })
            continue

        if board_type == "doubleRound":
            inner_width = max(width - inset * 2, 1)
            radius = inner_width / 2
            symmetric = _truthy(raw.get("doubleRoundSymmetric"), True)
            top = min(_number(raw.get("doubleRoundTopGap", raw.get("topGap")), 150), max(height - 2, 0))
            bottom = top if symmetric else _number(raw.get("doubleRoundBottomGap", raw.get("bottomGap")), top)
            bottom = min(bottom, max(height - top - 1, 0))
            middle = min(
                _number(raw.get("doubleRoundGap"), 200),
                max(height - top - bottom - radius * 2, 0),
            )
            available = max(height - top - bottom - middle, 1)
            if symmetric:
                top_height = available / 2
            else:
                requested = _number(raw.get("doubleRoundTopLength"), available / 2)
                top_height = min(max(requested, radius), max(available - radius, radius))
            bottom_height = max(available - top_height, 1)
            glass_width = max(inner_width - GLASS_INSET_MM * 2, 1)
            glass_radius = max(glass_width / 2, 1)
            for position, glass_height, shape in (
                ("上洞", max(top_height - GLASS_INSET_MM * 2, 1), "ellipse_arch"),
                ("下洞", max(bottom_height - GLASS_INSET_MM * 2, 1), "bottom_ellipse_arch"),
            ):
                part_label = f"{base_label}-{position}" + (f" x{quantity}" if quantity > 1 else "")
                items.append({
                    "shape": shape, "label": part_label,
                    "source_type": f"双圆头{position}", "width": _fmt_mm(glass_width),
                    "arch_h": _fmt_mm(glass_radius),
                    "side_h": _fmt_mm(max(glass_height - glass_radius, 0)),
                    "total_h": _fmt_mm(glass_height), "svg_w": glass_width,
                    "svg_h": glass_height, "svg_arch_h": min(glass_radius, glass_height),
                    "note": common_note,
                })
            continue

        hole_width = max(width - inset * 2, 1)
        hole_height = max(height - top_gap - bottom_gap, 1)
        glass_width = max(hole_width - GLASS_INSET_MM * 2, 1)
        glass_height = max(hole_height - GLASS_INSET_MM * 2, 1)
        if board_type == "square":
            items.append({
                "shape": "rect", "label": label, "source_type": "无圆",
                "width": _fmt_mm(glass_width), "height": _fmt_mm(glass_height),
                "svg_w": glass_width, "svg_h": glass_height, "note": common_note,
            })
        elif board_type == "track":
            radius = min(glass_width, glass_height) / 2
            items.append({
                "shape": "track", "label": label, "source_type": "轨道",
                "width": _fmt_mm(glass_width), "radius": _fmt_mm(radius),
                "side_h": _fmt_mm(max(glass_height - radius * 2, 0)),
                "total_h": _fmt_mm(glass_height), "svg_w": glass_width,
                "svg_h": glass_height, "note": common_note,
            })
        else:
            radius = glass_width / 2
            items.append({
                "shape": "arch", "label": label, "source_type": "标准上圆",
                "width": _fmt_mm(glass_width), "radius": _fmt_mm(radius),
                "side_h": _fmt_mm(max(glass_height - radius, 0)),
                "total_h": _fmt_mm(glass_height), "svg_w": glass_width,
                "svg_h": glass_height, "note": common_note,
            })
    return items

