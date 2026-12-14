import ast
import re
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class SourceContractTests(unittest.TestCase):
    def test_main_has_one_auth_boundary_and_no_literal_secret(self):
        source = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        local_names = [
            node.name for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        duplicates = {
            name: count for name, count in Counter(local_names).items() if count > 1
        }
        self.assertEqual(duplicates, {})
        for name in ("get_login_user", "require_login", "redirect_login", "ensure_fixed_login_users"):
            self.assertNotIn(name, local_names)
        self.assertNotIn("FIXED_AUTH_LOCK", source)
        self.assertNotRegex(source, r"secret_key\s*=\s*['\"]")

    def test_drawing_template_has_no_duplicate_top_level_functions(self):
        source = (ROOT / "app" / "templates" / "drawing_tool.html").read_text(encoding="utf-8")
        names = re.findall(r"(?m)^function\s+([A-Za-z0-9_]+)\s*\(", source)
        duplicates = {name: count for name, count in Counter(names).items() if count > 1}
        self.assertEqual(duplicates, {})
        self.assertIn("schema_version: 1", source)
        self.assertIn("hornFixedPrice", source)

    def test_customer_routes_do_not_call_removed_schema_helper(self):
        source = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
        self.assertNotIn("ensure_customer_price_columns", source)

    def test_yakuotao_print_views_share_one_proportional_frame(self):
        macro = (ROOT / "app" / "templates" / "_yakuotao_frame.html").read_text(encoding="utf-8")
        issue = (ROOT / "app" / "templates" / "order_issue.html").read_text(encoding="utf-8")
        batch = (ROOT / "app" / "templates" / "batch_print.html").read_text(encoding="utf-8")

        self.assertIn("preserveAspectRatio=\"xMidYMid meet\"", macro)
        self.assertIn("pad_x = (frame_w * 0.04)", macro)
        self.assertIn("pad_y = (frame_h * 0.04)", macro)
        self.assertIn("yakuotao_frame(order.product_type", issue)
        self.assertIn("yakuotao_frame(o.product_type", batch)
        self.assertNotIn('class="frame-svg"', issue)
        self.assertNotIn('class="production-frame-svg"', batch)

    def test_navigation_uses_parallel_business_hierarchy(self):
        base = (ROOT / "app" / "templates" / "base.html").read_text(encoding="utf-8")
        orders = (ROOT / "app" / "templates" / "orders.html").read_text(encoding="utf-8")
        self.assertIn('<div class="menu-group">垭口套</div>', base)
        self.assertIn('<div class="menu-group">雕刻与弯圆</div>', base)
        self.assertNotIn('href="/prints"', base)
        self.assertIn('action="/prints/batch"', orders)
        self.assertIn('name="print_status"', orders)

    def test_dashboard_and_ai_have_complete_entry_states(self):
        dashboard = (ROOT / "app" / "templates" / "dashboard.html").read_text(encoding="utf-8")
        ai_page = (ROOT / "app" / "templates" / "ai_analysis.html").read_text(encoding="utf-8")
        self.assertIn("yakuotao_order_count", dashboard)
        self.assertIn("recent_drawing_orders", dashboard)
        self.assertIn("铝铝顺工作台", dashboard)
        self.assertIn('id="aiBootScreen"', ai_page)
        self.assertIn("runBootSequence", ai_page)
        self.assertIn("AI分析", ai_page)

    def test_order_archives_and_customer_order_entry_share_calendar_contract(self):
        base = (ROOT / "app" / "templates" / "base.html").read_text(encoding="utf-8")
        orders = (ROOT / "app" / "templates" / "orders.html").read_text(encoding="utf-8")
        drawing = (ROOT / "app" / "templates" / "drawing_prints.html").read_text(encoding="utf-8")
        customers = (ROOT / "app" / "templates" / "customer_orders.html").read_text(encoding="utf-8")
        main = (ROOT / "app" / "main.py").read_text(encoding="utf-8")

        self.assertIn('href="/customer-orders"', base)
        self.assertIn('@app.get("/customer-orders"', main)
        for page in (orders, drawing):
            self.assertIn("year.is_current", page)
            self.assertIn("month.is_current", page)
            self.assertIn("day.is_today", page)
            self.assertIn("今日营业额", page)
        self.assertIn("customer.years", customers)
        self.assertIn("month.orders", customers)
        self.assertNotIn("month.days", customers)

    def test_finance_is_an_independent_ledger_with_month_export(self):
        base = (ROOT / "app" / "templates" / "base.html").read_text(encoding="utf-8")
        page = (ROOT / "app" / "templates" / "finance.html").read_text(encoding="utf-8")
        main = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
        migrations = (ROOT / "app" / "migrations.py").read_text(encoding="utf-8")

        self.assertIn('href="/finance"', base)
        self.assertIn('@app.get("/finance"', main)
        self.assertIn('@app.post("/finance/payments")', main)
        self.assertIn('@app.get("/finance/export")', main)
        self.assertIn("customer_payments", migrations)
        self.assertIn("导出本月Excel", page)
        self.assertIn("收款方式", page)
        self.assertIn("按月份查看全部订单", page)
        self.assertIn("直接收款", page)
        self.assertIn("target_order_key", page)
        self.assertIn('order_sheet = workbook.active', main)
        self.assertIn('order_sheet.title = "订单收支"', main)
        self.assertIn("当前试算欠款", page)
        self.assertIn('id="financePaymentDialog"', page)
        self.assertIn("data-finance-pay", page)
        self.assertNotIn('class="finance-inline-payment"', page)

    def test_yakuotao_has_no_review_step(self):
        main = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
        orders = (ROOT / "app" / "templates" / "orders.html").read_text(encoding="utf-8")
        detail = (ROOT / "app" / "templates" / "order_detail.html").read_text(encoding="utf-8")
        dashboard = (ROOT / "app" / "templates" / "dashboard.html").read_text(encoding="utf-8")

        self.assertNotIn('@app.post("/orders/{order_id}/audit")', main)
        self.assertNotIn("待审核", main)
        self.assertNotIn('name="status"', orders)
        self.assertNotIn("审核处理", detail)
        self.assertIn("yakuotao_printed_count", dashboard)

    def test_runtime_paths_do_not_depend_on_working_directory(self):
        main = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
        paths = (ROOT / "app" / "paths.py").read_text(encoding="utf-8")

        self.assertIn("directory=TEMPLATE_DIR", main)
        self.assertIn("directory=STATIC_DIR", main)
        self.assertNotIn('directory="app/templates"', main)
        self.assertIn("LVLVSHUN_DATA_DIR", paths)
        self.assertIn("LOCALAPPDATA", paths)


if __name__ == "__main__":
    unittest.main()
