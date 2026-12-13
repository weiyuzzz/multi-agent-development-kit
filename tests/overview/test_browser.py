import shutil
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

from madk_core.overview.__main__ import demo


def test_overview_browser(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    chrome = shutil.which("chromium")
    if not chrome:
        pytest.skip("Optional system Chromium required")
    data = demo().encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(data)

    with HTTPServer(("127.0.0.1", 0), Handler) as server, playwright.sync_playwright() as pw:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            browser = pw.chromium.launch(executable_path=chrome)
            page = browser.new_page()
            page.set_default_timeout(3000)
            errors = []
            page.on("pageerror", lambda exc: errors.append(exc))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            calls = []
            page.on("request", lambda req: calls.append(req.url))
            for width in (1360, 390, 320):
                page.set_viewport_size({"width": width, "height": 920})
                page.evaluate("scrollTo(0,0)")
                page.screenshot(path=tmp_path / f"{width}.png")
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                panel = page.locator("section:visible")
                assert panel.locator("h1").inner_text() == "atlas 需关注"
                panel.get_by_text("受阻派单", exact=True).click()
                assert panel.locator(".tasks details:visible").count() == 1
                summary = panel.locator(".tasks summary:visible")
                summary.focus()
                page.keyboard.press("Enter")
                assert "run-2" in panel.locator(".tasks .extra:visible").inner_text()
                panel.get_by_label("派单状态").select_option("reserved")
                assert "demo/atlas#87" in panel.locator(".tasks summary:visible").inner_text()
                panel.locator(".workers summary").filter(has_text="codex-01").click()
                assert "剩余额度 13%" in panel.locator(".workers .extra:visible").inner_text()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.get_by_label("项目", exact=True).select_option("orbit")
                assert panel.get_by_text("暂无 Worker").is_visible()
                assert panel.get_by_role("status").is_visible()
                page.get_by_label("项目", exact=True).select_option("atlas")
                assert panel.locator(".tasks details:visible").count() == 6
                assert not panel.locator("details[open]").count()
            assert not calls and not errors
            browser.close()
        finally:
            server.shutdown()
            thread.join()
