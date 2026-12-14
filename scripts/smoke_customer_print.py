import os
import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
os.environ.setdefault("LVLVSHUN_SESSION_SECRET", "smoke-check-only-secret-32-chars")

from jinja2 import Environment, FileSystemLoader
from starlette.requests import Request

from app import main


def make_request(path: str) -> Request:
    return Request({
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("utf-8"),
        "query_string": b"",
        "headers": [],
        "client": ("127.0.0.1", 0),
        "server": ("localhost", 8200),
    })


def svg_size(markup: str) -> tuple[int, int]:
    match = re.search(r'<svg\s+width="(\d+)"\s+height="(\d+)"', markup)
    if not match:
        raise AssertionError("比例图没有输出固有宽高")
    return int(match.group(1)), int(match.group(2))


def main_check() -> None:
    original_require_login = main.require_login
    main.require_login = lambda _request: True
    try:
        customers = main.customers_page(make_request("/customers"), q="")
        customer_new = main.customer_new_page(make_request("/customers/new"))
    finally:
        main.require_login = original_require_login

    assert customers.status_code == 200
    assert customer_new.status_code == 200
    assert "客户档案" in customers.body.decode("utf-8")

    environment = Environment(loader=FileSystemLoader(ROOT / "app" / "templates"))
    environment.get_template("order_issue.html")
    environment.get_template("batch_print.html")
    render_frame = environment.get_template("_yakuotao_frame.html").module.yakuotao_frame

    assert svg_size(render_frame("三边垭口套", 1000, 1000, "batch")) == (1080, 1080)
    assert svg_size(render_frame("三边垭口套", 1000, 2000, "batch")) == (1080, 2160)
    print("customer pages: ok")
    print("production templates: ok")
    print("frame ratios: 1:1 and 1:2 ok")

    if len(sys.argv) > 1:
        output_path = Path(sys.argv[1]).resolve()
        stylesheet = (ROOT / "app" / "static" / "style.css").read_text(encoding="utf-8")
        preview = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><style>{stylesheet}</style>
<style>
body {{ background:#f3f5f8; padding:24px; }}
.preview-grid {{ display:grid; grid-template-columns:repeat(3, 300px); gap:20px; }}
.preview-card {{ background:#fff; border:1px solid #ccd2da; padding:16px; }}
.preview-card h2 {{ margin:0 0 12px; font-size:16px; text-align:center; }}
</style></head><body><div class="preview-grid">
<div class="preview-card"><h2>批量 1000 x 1000</h2>{render_frame("三边垭口套", 1000, 1000, "batch")}</div>
<div class="preview-card"><h2>批量 1000 x 2000</h2>{render_frame("三边垭口套", 1000, 2000, "batch")}</div>
<div class="preview-card"><h2>单独 1000 x 2000</h2>{render_frame("三边垭口套", 1000, 2000, "single")}</div>
</div></body></html>"""
        output_path.write_text(preview, encoding="utf-8")
        print(f"preview: {output_path}")


if __name__ == "__main__":
    main_check()
