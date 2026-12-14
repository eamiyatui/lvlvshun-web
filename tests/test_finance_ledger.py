import unittest
from datetime import date

from app.finance_ledger import build_finance_ledger


class FinanceLedgerTests(unittest.TestCase):
    def setUp(self):
        self.customers = [{"id": 1, "name": "千居客", "is_active": 1}]

    def test_later_receipt_clears_oldest_debt_month(self):
        ledger = build_finance_ledger(
            [{
                "id": 1,
                "customer_id": 1,
                "customer_name": "千居客",
                "created_at": "2026-07-15 10:00:00",
                "archive_amount": 250,
            }],
            [{
                "id": 1,
                "customer_id": 1,
                "received_on": "2026-08-07",
                "amount": 200,
                "note": "转账",
            }],
            self.customers,
            reference_date=date(2026, 8, 7),
        )
        customer = ledger["customers"][0]
        months = {m["month_key"]: m for y in customer["years"] for m in y["months"]}
        self.assertEqual(customer["outstanding"], 50)
        self.assertEqual(months["2026-07"]["unpaid_amount"], 50)
        self.assertEqual(months["2026-07"]["cleared_amount"], 200)
        self.assertEqual(months["2026-08"]["payment_amount"], 200)

    def test_same_month_order_and_receipt_leave_month_unpaid(self):
        ledger = build_finance_ledger(
            [{
                "id": 1,
                "customer_id": 1,
                "created_at": "2026-08-01",
                "archive_amount": 250,
            }],
            [{
                "id": 1,
                "customer_id": 1,
                "received_on": "2026-08-07",
                "amount": 200,
            }],
            self.customers,
            reference_date=date(2026, 8, 7),
        )
        month = ledger["customers"][0]["years"][0]["months"][0]
        self.assertEqual(month["order_amount"], 250)
        self.assertEqual(month["payment_amount"], 200)
        self.assertEqual(month["unpaid_amount"], 50)
        self.assertTrue(month["is_current"])

    def test_overpayment_is_recorded_as_credit(self):
        ledger = build_finance_ledger(
            [{"id": 1, "customer_id": 1, "created_at": "2026-08-01", "archive_amount": 100}],
            [{"id": 1, "customer_id": 1, "received_on": "2026-08-02", "amount": 120}],
            self.customers,
        )
        customer = ledger["customers"][0]
        self.assertEqual(customer["outstanding"], 0)
        self.assertEqual(customer["credit"], 20)

    def test_unbound_orders_are_reported_but_not_assigned(self):
        ledger = build_finance_ledger(
            [{"id": 1, "customer_id": None, "created_at": "2026-08-01", "archive_amount": 80}],
            [],
            self.customers,
        )
        self.assertEqual(ledger["customers"], [])
        self.assertEqual(ledger["unbound_order_count"], 1)
        self.assertEqual(ledger["unbound_order_amount"], 80)

    def test_general_receipt_puts_excess_on_last_order(self):
        orders = [
            {"id": 1, "business_key": "yakuotao", "customer_id": 1, "created_at": "2026-08-01", "archive_amount": 100},
            {"id": 2, "business_key": "yakuotao", "customer_id": 1, "created_at": "2026-08-02", "archive_amount": 20},
            {"id": 3, "business_key": "drawing", "customer_id": 1, "created_at": "2026-08-03", "archive_amount": 70},
        ]
        ledger = build_finance_ledger(
            orders,
            [{"id": 1, "customer_id": 1, "received_on": "2026-08-07", "amount": 200}],
            self.customers,
        )
        month_orders = ledger["customers"][0]["years"][0]["months"][0]["orders"]
        self.assertEqual([item["allocated_payment"] for item in month_orders], [100, 20, 80])
        self.assertEqual(ledger["customers"][0]["credit"], 10)

    def test_targeted_receipt_only_changes_selected_order(self):
        orders = [
            {"id": 1, "business_key": "yakuotao", "customer_id": 1, "created_at": "2026-08-01", "archive_amount": 100},
            {"id": 2, "business_key": "drawing", "customer_id": 1, "created_at": "2026-08-02", "archive_amount": 70},
        ]
        ledger = build_finance_ledger(
            orders,
            [{
                "id": 1,
                "customer_id": 1,
                "received_on": "2026-08-07",
                "amount": 50,
                "target_business": "drawing",
                "target_order_id": 2,
            }],
            self.customers,
        )
        month_orders = ledger["customers"][0]["years"][0]["months"][0]["orders"]
        self.assertEqual([item["allocated_payment"] for item in month_orders], [0, 50])
        self.assertEqual([item["unpaid_amount"] for item in month_orders], [100, 20])

    def test_receipt_for_deleted_target_is_not_reallocated(self):
        orders = [
            {"id": 1, "business_key": "yakuotao", "customer_id": 1, "created_at": "2026-08-01", "archive_amount": 100},
        ]
        ledger = build_finance_ledger(
            orders,
            [{
                "id": 1,
                "customer_id": 1,
                "received_on": "2026-08-07",
                "amount": 50,
                "target_business": "drawing",
                "target_order_id": 99,
            }],
            self.customers,
        )
        customer = ledger["customers"][0]
        order = customer["years"][0]["months"][0]["orders"][0]
        self.assertEqual(order["allocated_payment"], 0)
        self.assertEqual(order["unpaid_amount"], 100)
        self.assertEqual(customer["payment_total"], 50)
        self.assertEqual(customer["credit"], 50)
        self.assertTrue(customer["years"][0]["months"][0]["payments"][0]["target_missing"])

    def test_targeted_overpayment_does_not_hide_other_order_debt(self):
        orders = [
            {"id": 1, "business_key": "yakuotao", "customer_id": 1, "created_at": "2026-08-01", "archive_amount": 100},
            {"id": 2, "business_key": "drawing", "customer_id": 1, "created_at": "2026-08-02", "archive_amount": 70},
        ]
        ledger = build_finance_ledger(
            orders,
            [{
                "id": 1,
                "customer_id": 1,
                "received_on": "2026-08-07",
                "amount": 100,
                "target_business": "drawing",
                "target_order_id": 2,
            }],
            self.customers,
        )
        customer = ledger["customers"][0]
        self.assertEqual(customer["outstanding"], 100)
        self.assertEqual(customer["credit"], 30)


if __name__ == "__main__":
    unittest.main()
