from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any, Iterable


def _as_dict(row: Any) -> dict:
    return dict(row)


def _money(value: Any) -> float:
    try:
        return round(float(value or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def _date_key(value: Any) -> str:
    text = str(value or "").strip()[:10]
    try:
        return date.fromisoformat(text).isoformat()
    except (TypeError, ValueError):
        return "unknown"


def _month_key(value: Any) -> str:
    key = _date_key(value)
    return key[:7] if key != "unknown" else "unknown"


def _month_label(month_key: str) -> str:
    if month_key == "unknown":
        return "日期未知"
    return f"{int(month_key[5:7])}月"


def _year_label(year_key: str) -> str:
    return "日期未知" if year_key == "unknown" else f"{int(year_key)}年"


def summarize_finance(customers: Iterable[dict]) -> dict:
    groups = list(customers)
    return {
        "customer_count": len(groups),
        "order_total": round(sum(_money(item.get("order_total")) for item in groups), 2),
        "payment_total": round(sum(_money(item.get("payment_total")) for item in groups), 2),
        "outstanding_total": round(sum(_money(item.get("outstanding")) for item in groups), 2),
        "credit_total": round(sum(_money(item.get("credit")) for item in groups), 2),
    }


def build_finance_ledger(
    order_rows: Iterable[Any],
    payment_rows: Iterable[Any],
    customer_rows: Iterable[Any],
    *,
    reference_date: date | None = None,
) -> dict:
    """Build a read-only customer ledger with FIFO allocation of receipts to debt months."""
    current = reference_date or date.today()
    current_year = current.strftime("%Y")
    current_month = current.strftime("%Y-%m")

    customer_index = {
        int(row["id"]): _as_dict(row)
        for row in customer_rows
        if int(row["id"] or 0) > 0
    }
    grouped_orders: dict[int, list[dict]] = defaultdict(list)
    grouped_payments: dict[int, list[dict]] = defaultdict(list)
    unbound_count = 0
    unbound_amount = 0.0

    for source in order_rows:
        row = _as_dict(source)
        customer_id = int(row.get("customer_id") or 0)
        amount = _money(row.get("archive_amount", row.get("total_amount")))
        if customer_id <= 0:
            unbound_count += 1
            unbound_amount += amount
            continue
        row.update({
            "entry_type": "order",
            "entry_label": "订单应收",
            "entry_date": _date_key(row.get("created_at")),
            "entry_amount": amount,
            "order_key": row.get("order_key") or f"{row.get('business_key') or 'order'}:{row.get('order_id') or row.get('id')}",
            "allocated_payment": 0.0,
            "payment_allocations": [],
        })
        grouped_orders[customer_id].append(row)

    for source in payment_rows:
        row = _as_dict(source)
        customer_id = int(row.get("customer_id") or 0)
        if customer_id <= 0:
            continue
        amount = _money(row.get("amount"))
        row.update({
            "entry_type": "payment",
            "entry_label": "实际收款",
            "entry_date": _date_key(row.get("received_on")),
            "entry_amount": amount,
            "target_order_key": (
                f"{row.get('target_business')}:{int(row.get('target_order_id') or 0)}"
                if row.get("target_business") and int(row.get("target_order_id") or 0) > 0
                else ""
            ),
            "allocations": [],
        })
        grouped_payments[customer_id].append(row)

    results = []
    all_customer_ids = set(grouped_orders) | set(grouped_payments)
    for customer_id in all_customer_ids:
        customer = customer_index.get(customer_id, {})
        orders = grouped_orders.get(customer_id, [])
        payments = grouped_payments.get(customer_id, [])
        orders.sort(
            key=lambda item: (
                item["entry_date"] == "unknown",
                item["entry_date"],
                int(item.get("id") or 0),
            )
        )
        payments.sort(
            key=lambda item: (
                item["entry_date"] == "unknown",
                item["entry_date"],
                int(item.get("id") or 0),
            )
        )
        order_total = round(sum(item["entry_amount"] for item in orders), 2)
        payment_total = round(sum(item["entry_amount"] for item in payments), 2)

        order_by_key = {item["order_key"]: item for item in orders}

        def allocate(payment: dict, order: dict, amount: float) -> None:
            amount = _money(amount)
            if amount <= 0:
                return
            allocation = {
                "payment_id": payment.get("id"),
                "received_on": payment.get("entry_date"),
                "payment_method": payment.get("payment_method") or "",
                "note": payment.get("note") or "",
                "amount": amount,
                "order_key": order["order_key"],
            }
            payment["allocations"].append({**allocation, "order": order})
            order["payment_allocations"].append(allocation)
            order["allocated_payment"] = round(order["allocated_payment"] + amount, 2)

        for payment in payments:
            remaining = payment["entry_amount"]
            target_order_key = payment.get("target_order_key") or ""
            target = order_by_key.get(target_order_key)
            if target is not None:
                allocate(payment, target, remaining)
                continue
            if target_order_key:
                payment["target_missing"] = True
                payment["allocations"].append({
                    "payment_id": payment.get("id"),
                    "received_on": payment.get("entry_date"),
                    "payment_method": payment.get("payment_method") or "",
                    "note": payment.get("note") or "",
                    "amount": remaining,
                    "order_key": target_order_key,
                    "order": None,
                })
                continue

            last_order = None
            for order in orders:
                unpaid = round(max(order["entry_amount"] - order["allocated_payment"], 0.0), 2)
                if unpaid <= 0:
                    continue
                applied = min(remaining, unpaid)
                allocate(payment, order, applied)
                remaining = round(remaining - applied, 2)
                last_order = order
                if remaining <= 0:
                    break
            if remaining > 0 and orders:
                allocate(payment, last_order or orders[-1], remaining)
                remaining = 0.0
            if remaining > 0:
                payment["allocations"].append({
                    "payment_id": payment.get("id"),
                    "received_on": payment.get("entry_date"),
                    "payment_method": payment.get("payment_method") or "",
                    "note": payment.get("note") or "",
                    "amount": remaining,
                    "order_key": "",
                    "order": None,
                })

        for order in orders:
            order["cleared_amount"] = round(min(order["entry_amount"], order["allocated_payment"]), 2)
            order["unpaid_amount"] = round(max(order["entry_amount"] - order["allocated_payment"], 0.0), 2)

        cleared_total = round(sum(order["cleared_amount"] for order in orders), 2)
        outstanding_total = round(sum(order["unpaid_amount"] for order in orders), 2)

        orders_by_month: dict[str, list[dict]] = defaultdict(list)
        payments_by_month: dict[str, list[dict]] = defaultdict(list)
        for item in orders:
            orders_by_month[_month_key(item.get("created_at"))].append(item)
        for item in payments:
            payments_by_month[_month_key(item.get("received_on"))].append(item)

        months = []
        month_keys = set(orders_by_month) | set(payments_by_month)
        for month_key in month_keys:
            month_orders = orders_by_month.get(month_key, [])
            month_payments = payments_by_month.get(month_key, [])
            order_amount = round(sum(item["entry_amount"] for item in month_orders), 2)
            payment_amount = round(sum(item["entry_amount"] for item in month_payments), 2)
            entries = sorted(
                [*month_orders, *month_payments],
                key=lambda item: (
                    item.get("entry_date") != "unknown",
                    item.get("entry_date") or "",
                    int(item.get("id") or 0),
                ),
                reverse=True,
            )
            months.append({
                "month_key": month_key,
                "month_label": _month_label(month_key),
                "year_key": month_key[:4] if month_key != "unknown" else "unknown",
                "is_current": month_key == current_month,
                "order_count": len(month_orders),
                "payment_count": len(month_payments),
                "order_amount": order_amount,
                "payment_amount": payment_amount,
                "cash_difference": round(order_amount - payment_amount, 2),
                "cleared_amount": round(sum(item["cleared_amount"] for item in month_orders), 2),
                "unpaid_amount": round(sum(item["unpaid_amount"] for item in month_orders), 2),
                "orders": month_orders,
                "payments": month_payments,
                "entries": entries,
            })
        months.sort(key=lambda item: item["month_key"], reverse=True)

        years_by_key: dict[str, dict] = {}
        for month in months:
            year_key = month["year_key"]
            year = years_by_key.setdefault(year_key, {
                "year_key": year_key,
                "year_label": _year_label(year_key),
                "is_current": year_key == current_year,
                "order_count": 0,
                "payment_count": 0,
                "order_amount": 0.0,
                "payment_amount": 0.0,
                "unpaid_amount": 0.0,
                "months": [],
            })
            year["order_count"] += month["order_count"]
            year["payment_count"] += month["payment_count"]
            year["order_amount"] = round(year["order_amount"] + month["order_amount"], 2)
            year["payment_amount"] = round(year["payment_amount"] + month["payment_amount"], 2)
            year["unpaid_amount"] = round(year["unpaid_amount"] + month["unpaid_amount"], 2)
            year["months"].append(month)

        years = sorted(years_by_key.values(), key=lambda item: item["year_key"], reverse=True)
        latest_dates = [item["entry_date"] for item in [*orders, *payments] if item["entry_date"] != "unknown"]
        fallback_name = orders[0].get("customer_name") if orders else "未命名顾客"
        results.append({
            "customer_id": customer_id,
            "customer_name": customer.get("name") or fallback_name,
            "customer_is_active": bool(customer.get("is_active", 1)),
            "order_count": len(orders),
            "payment_count": len(payments),
            "order_total": order_total,
            "payment_total": payment_total,
            "outstanding": outstanding_total,
            "credit": round(max(payment_total - cleared_total, 0.0), 2),
            "latest_date": max(latest_dates) if latest_dates else "unknown",
            "years": years,
        })

    results.sort(
        key=lambda item: (
            item["latest_date"] != "unknown",
            item["latest_date"],
            item["customer_id"],
        ),
        reverse=True,
    )
    return {
        "customers": results,
        "summary": summarize_finance(results),
        "unbound_order_count": unbound_count,
        "unbound_order_amount": round(unbound_amount, 2),
    }
