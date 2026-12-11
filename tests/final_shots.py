"""최종 스크린샷 — 실수집(live) 상태의 화면을 저장한다.

실행: python3 tests/final_shots.py
"""

from __future__ import annotations

import os
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.pop("CREWPASS_OFFLINE", None)
os.environ.setdefault("CREWPASS_DB", os.path.join(ROOT, "data", "crewpass.db"))

from werkzeug.serving import make_server  # noqa: E402

import app as cp  # noqa: E402

PORT = 8846
SHOTS = os.path.join(ROOT, "shots")
os.makedirs(SHOTS, exist_ok=True)

if os.environ.get("CREWPASS_SKIP_COLLECT") != "1":
    print("실수집 시작…")
    result = cp.refresh_live()
    print("수집:", result["ok"], result["count"], cp.COLLECT_STATE)

srv = make_server("127.0.0.1", PORT, cp.app, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{PORT}"

from playwright.sync_api import sync_playwright  # noqa: E402

with sync_playwright() as pw:
    b = pw.chromium.launch()

    ctx = b.new_context(viewport={"width": 1280, "height": 1000})
    page = ctx.new_page()
    page.goto(BASE + "/", wait_until="networkidle")
    page.screenshot(path=os.path.join(SHOTS, "final-01-home-desktop.png"), full_page=True)

    page.goto(BASE + "/?q=내일 하남 철근 일당 18만", wait_until="networkidle")
    page.screenshot(path=os.path.join(SHOTS, "final-02-search-desktop.png"), full_page=True)

    page.goto(BASE + "/tool", wait_until="networkidle")
    page.wait_for_timeout(800)
    page.screenshot(path=os.path.join(SHOTS, "final-03-tool-desktop.png"), full_page=True)

    page.goto(BASE + "/legal", wait_until="networkidle")
    page.screenshot(path=os.path.join(SHOTS, "final-04-legal-desktop.png"), full_page=True)

    page.goto(BASE + "/jobs/하남", wait_until="networkidle")
    page.screenshot(path=os.path.join(SHOTS, "final-08-region.png"), full_page=True)

    page.goto(BASE + "/dashboard?token=local-admin", wait_until="networkidle")
    page.screenshot(path=os.path.join(SHOTS, "final-09-dashboard.png"), full_page=True)
    ctx.close()

    ctx = b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, device_scale_factor=2,
                        geolocation={"latitude": 37.5636, "longitude": 127.1926}, permissions=["geolocation"])
    page = ctx.new_page()
    page.goto(BASE + "/", wait_until="networkidle")
    page.screenshot(path=os.path.join(SHOTS, "final-05-home-mobile.png"), full_page=True)

    page.goto(BASE + "/?q=하남 일용", wait_until="networkidle")
    page.screenshot(path=os.path.join(SHOTS, "final-06-search-mobile.png"), full_page=True)

    page.goto(BASE + "/tool", wait_until="networkidle")
    page.wait_for_timeout(800)
    page.screenshot(path=os.path.join(SHOTS, "final-07-tool-mobile.png"), full_page=True)

    page.goto(BASE + "/", wait_until="networkidle")
    page.click("#geoBtn")
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(1000)
    page.screenshot(path=os.path.join(SHOTS, "final-10-geo-mobile.png"), full_page=True)
    ctx.close()
    b.close()

srv.shutdown()
print("저장 완료:", SHOTS)
