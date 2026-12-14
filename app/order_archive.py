from __future__ import annotations

from collections import OrderedDict
from datetime import date
from typing import Any, Iterable


def _row_dict(row: Any) -> dict:
    if isinstance(row, dict):
        return dict(row)
    return dict(row)


def _safe_amount(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _date_key(value: Any) -> str:
    text = str(value or "").strip()
    key = text[:10]
    if len(key) == 10 and key[4] == "-" and key[7] == "-":
        try:
            date.fromisoformat(key)
            return key
        except ValueError:
            pass
    return "unknown"


def _add_stats(group: dict, amount: float) -> None:
    group["order_count"] += 1
    group["amount"] += amount


def group_orders_by_calendar(
    rows: Iterable[Any],
    *,
    reference_date: date | None = None,
    date_field: str = "created_at",
    amount_field: str = "archive_amount",
) -> list[dict]:
    """Group normalized order rows into year/month/day without changing source data."""
    current = reference_date or date.today()
    current_year = current.strftime("%Y")
    current_month = current.strftime("%Y-%m")
    current_day = current.isoformat()

    items = []
    for source in rows:
        item = _row_dict(source)
        item["archive_date_key"] = _date_key(item.get(date_field))
        item["archive_amount"] = _safe_amount(item.get(amount_field, item.get("total_amount")))
        items.append(item)

    items.sort(
        key=lambda item: (
            item["archive_date_key"] != "unknown",
            item["archive_date_key"],
            int(item.get("id") or item.get("order_id") or 0),
        ),
        reverse=True,
    )

    years: OrderedDict[str, dict] = OrderedDict()
    for item in items:
        day_key = item["archive_date_key"]
        if day_key == "unknown":
            year_key = month_key = "unknown"
            year_label = "日期未知"
            month_label = "日期未知"
            day_label = "日期未知"
        else:
            year_key = day_key[:4]
            month_key = day_key[:7]
            year_label = f"{int(year_key)}年"
            month_label = f"{int(day_key[5:7])}月"
            day_label = f"{int(day_key[5:7])}.{int(day_key[8:10])}"

        year = years.setdefault(year_key, {
            "year_key": year_key,
            "year_label": year_label,
            "is_current": year_key == current_year,
            "order_count": 0,
            "amount": 0.0,
            "months_by_key": OrderedDict(),
        })
        month = year["months_by_key"].setdefault(month_key, {
            "month_key": month_key,
            "month_label": month_label,
            "is_current": month_key == current_month,
            "order_count": 0,
            "amount": 0.0,
            "orders": [],
            "days_by_key": OrderedDict(),
        })
        day = month["days_by_key"].setdefault(day_key, {
            "date_key": day_key,
            "date_label": day_label,
            "is_today": day_key == current_day,
            "order_count": 0,
            "amount": 0.0,
            "orders": [],
        })

        amount = item["archive_amount"]
        _add_stats(year, amount)
        _add_stats(month, amount)
        _add_stats(day, amount)
        month["orders"].append(item)
        day["orders"].append(item)

    result = []
    for year in years.values():
        year["months"] = []
        for month in year.pop("months_by_key").values():
            month["days"] = list(month.pop("days_by_key").values())
            year["months"].append(month)
        result.append(year)
    return result


def summarize_today(
    rows: Iterable[Any],
    *,
    reference_date: date | None = None,
    date_field: str = "created_at",
    amount_field: str = "archive_amount",
) -> dict:
    current_key = (reference_date or date.today()).isoformat()
    count = 0
    amount = 0.0
    for source in rows:
        item = _row_dict(source)
        if _date_key(item.get(date_field)) != current_key:
            continue
        count += 1
        amount += _safe_amount(item.get(amount_field, item.get("total_amount")))
    return {"order_count": count, "amount": amount}


def group_customer_orders(
    rows: Iterable[Any],
    *,
    reference_date: date | None = None,
) -> list[dict]:
    customers: OrderedDict[str, dict] = OrderedDict()
    normalized_rows = []
    for source in rows:
        item = _row_dict(source)
        customer_key = str(item.get("customer_key") or item.get("customer_id") or "unknown")
        item["customer_key"] = customer_key
        normalized_rows.append(item)

    normalized_rows.sort(
        key=lambda item: (
            _date_key(item.get("created_at")) != "unknown",
            _date_key(item.get("created_at")),
            int(item.get("order_id") or item.get("id") or 0),
        ),
        reverse=True,
    )

    for item in normalized_rows:
        key = item["customer_key"]
        group = customers.setdefault(key, {
            "customer_key": key,
            "customer_id": item.get("customer_id"),
            "customer_name": item.get("customer_name") or "未命名顾客",
            "customer_is_active": bool(item.get("customer_is_active", True)),
            "order_count": 0,
            "amount": 0.0,
            "latest_date": _date_key(item.get("created_at")),
            "orders": [],
        })
        amount = _safe_amount(item.get("archive_amount", item.get("total_amount")))
        group["order_count"] += 1
        group["amount"] += amount
        group["orders"].append(item)

    result = []
    for group in customers.values():
        group["years"] = group_orders_by_calendar(
            group.pop("orders"),
            reference_date=reference_date,
        )
        result.append(group)
    return result
