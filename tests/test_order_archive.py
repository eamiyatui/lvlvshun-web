import unittest
from datetime import date

from app.order_archive import (
    group_customer_orders,
    group_orders_by_calendar,
    summarize_today,
)


class OrderArchiveTests(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 8, 7)
        self.rows = [
            {"id": 3, "created_at": "2026-08-07 09:00:00", "archive_amount": 120},
            {"id": 2, "created_at": "2026-07-16 10:00:00", "archive_amount": 80},
            {"id": 1, "created_at": "2025-12-01 10:00:00", "archive_amount": 50},
        ]

    def test_current_year_month_and_day_open_only_when_they_exist(self):
        groups = group_orders_by_calendar(self.rows, reference_date=self.today)
        self.assertTrue(groups[0]["is_current"])
        self.assertTrue(groups[0]["months"][0]["is_current"])
        self.assertTrue(groups[0]["months"][0]["days"][0]["is_today"])
        self.assertFalse(groups[0]["months"][1]["is_current"])
        self.assertFalse(groups[1]["is_current"])

    def test_current_year_stays_open_when_current_month_has_no_orders(self):
        groups = group_orders_by_calendar(self.rows[1:], reference_date=self.today)
        self.assertTrue(groups[0]["is_current"])
        self.assertFalse(any(month["is_current"] for month in groups[0]["months"]))

    def test_calendar_totals_and_today_summary(self):
        groups = group_orders_by_calendar(self.rows, reference_date=self.today)
        self.assertEqual(groups[0]["order_count"], 2)
        self.assertEqual(groups[0]["amount"], 200)
        self.assertEqual(summarize_today(self.rows, reference_date=self.today), {
            "order_count": 1,
            "amount": 120,
        })

    def test_customer_year_and_month_keep_orders_in_date_order(self):
        rows = [
            {**self.rows[1], "customer_key": "1", "customer_id": 1, "customer_name": "千居客"},
            {**self.rows[0], "customer_key": "1", "customer_id": 1, "customer_name": "千居客"},
        ]
        customers = group_customer_orders(rows, reference_date=self.today)
        self.assertEqual(customers[0]["customer_name"], "千居客")
        august = customers[0]["years"][0]["months"][0]
        self.assertEqual(august["orders"][0]["id"], 3)
        self.assertEqual(august["order_count"], 1)


if __name__ == "__main__":
    unittest.main()
