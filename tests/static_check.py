"""정적 배포본(dist/) 검증 — 로컬 HTTP 서버 + Playwright.

- 콘솔/페이지 오류 0
- 정적 검색: 부산 / 강남역 10km / 하남
- 소장 툴: 카드·세후·PNG 캔버스·명세서
- 모바일(390) / PC(1280) 스크린샷
사용: python3 tests/static_check.py [dist경로]
"""

from __future__ import annotations

import functools
import http.server
import json
import os
import socketserver
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "dist")
PORT = int(os.environ.get("STATIC_PORT", "8842"))
BASE = f"http://127.0.0.1:{PORT}"
SHOTS = os.path.join(ROOT, "shots")
os.makedirs(SHOTS, exist_ok=True)

Handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=DIST)
httpd = socketserver.ThreadingTCPServer(("127.0.0.1", PORT), Handler)
httpd.daemon_threads = True
threading.Thread(target=httpd.serve_forever, daemon=True).start()

from playwright.sync_api import sync_playwright  # noqa: E402

PASS = 0
FAIL = 0
PROBLEMS: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        PROBLEMS.append(f"{name} {detail}")
        print(f"  ✗ {name} {detail}")


with sync_playwright() as p:
    browser = p.chromium.launch()
    errors: list[str] = []
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.on("console", lambda m: errors.append(f"console:{m.type}:{m.text}") if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(f"pageerror:{e}"))

    # 1) 홈
    page.goto(BASE + "/index.html", wait_until="networkidle")
    page.wait_for_selector("#jobList li", timeout=8000)
    check("홈 공고 렌더", page.locator("#jobList li").count() >= 10, str(page.locator("#jobList li").count()))
    check("홈 통계", "시·도" in page.inner_text(".stats-strip"))
    page.screenshot(path=os.path.join(SHOTS, "static-01-home-desktop.png"), full_page=True)

    # 2) 부산 검색
    page.goto(BASE + "/index.html?q=" + "부산", wait_until="networkidle")
    page.wait_for_selector("#jobList li", timeout=8000)
    busan = page.locator("#jobList li").all_inner_texts()
    check("부산 검색 결과", len(busan) > 0 and all("부산" in t for t in busan[:5]), str(busan[:1]))
    page.screenshot(path=os.path.join(SHOTS, "static-02-busan.png"), full_page=True)

    # 3) 강남역 10km
    page.goto(BASE + "/index.html?near=%EA%B0%95%EB%82%A8%EC%97%AD&radius=10", wait_until="networkidle")
    page.wait_for_selector("#jobList li", timeout=8000)
    gangnam = page.locator("#jobList li").all_inner_texts()
    check("강남역 반경 검색", len(gangnam) > 0 and ("같은" in gangnam[0] or "km" in gangnam[0]), str(gangnam[:1]))
    page.screenshot(path=os.path.join(SHOTS, "static-03-gangnam.png"), full_page=True)

    # 4) 하남
    page.goto(BASE + "/index.html?near=%ED%95%98%EB%82%A8&radius=20", wait_until="networkidle")
    page.wait_for_selector("#jobList li", timeout=8000)
    hanam = page.locator("#jobList li").all_inner_texts()
    check("하남 반경 검색", len(hanam) > 0 and "하남" in hanam[0], str(hanam[:1]))

    # 5) 일당 필터 + 세후 표시
    page.goto(BASE + "/index.html?q=" + "%EC%9D%BC%EB%8B%B9%2018%EB%A7%8C%20%EC%9D%B4%EC%83%81", wait_until="networkidle")
    page.wait_for_timeout(500)
    n = page.locator("#jobList li").count()
    check("일당 18만+ 결과", n > 0, str(n))

    # 6) 소장 툴
    page.goto(BASE + "/tool.html", wait_until="networkidle")
    page.wait_for_timeout(600)
    card = page.inner_text("#cardText")
    check("정적 툴 카드", "일당" in card and "문의" in card, card[:60])
    check("정적 툴 세후", "원" in page.inner_text("#taxNet") and page.is_visible("#taxBox"))
    page.click("#pngCard")
    page.wait_for_timeout(500)
    check("카드 캔버스 렌더", page.evaluate("() => { const c=document.getElementById('cardCanvas'); return c && c.width===1080 && c.style.display!=='none'; }"))
    page.click("button[data-tab=receipt]")
    check("지급 명세서", "일용 노임 지급 명세" in page.inner_text("#receiptText"))
    page.click("button[data-tab=pay]")
    check("노임표 세후", "세후" in page.inner_text("#payTable"))
    page.screenshot(path=os.path.join(SHOTS, "static-04-tool.png"), full_page=True)

    # 7) 법적 기준·개발자
    page.goto(BASE + "/legal.html", wait_until="networkidle")
    check("법적 기준 페이지", "고용24" in page.inner_text("body") and "BILLING_ENABLED" in page.inner_text("body"))
    page.goto(BASE + "/developers.html", wait_until="networkidle")
    check("개발자 페이지", "data/jobs.json" in page.inner_text("body"))

    # 8) 지역·공고 랜딩
    page.goto(BASE + "/jobs/" + "%EB%B6%80%EC%82%B0-%EC%82%AC%EC%83%81%EA%B5%AC.html", wait_until="networkidle")
    check("지역 페이지", "JobPosting" in page.content())

    # 9) 404
    resp = page.goto(BASE + "/nope.html")
    check("404 페이지", resp.status in (404,), str(resp.status if resp else None))

    # 10) 모바일
    mobile = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    merr: list[str] = []
    mobile.on("console", lambda m: merr.append(m.text) if m.type == "error" else None)
    mobile.on("pageerror", lambda e: merr.append(str(e)))
    mobile.goto(BASE + "/index.html", wait_until="networkidle")
    mobile.wait_for_selector("#jobList li", timeout=8000)
    overflow = mobile.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
    check("모바일 가로 넘침 없음", overflow <= 1, str(overflow))
    mobile.screenshot(path=os.path.join(SHOTS, "static-05-home-mobile.png"), full_page=True)
    mobile.goto(BASE + "/tool.html", wait_until="networkidle")
    mobile.wait_for_timeout(500)
    moverflow = mobile.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
    check("모바일 툴 넘침 없음", moverflow <= 1, str(moverflow))
    mobile.screenshot(path=os.path.join(SHOTS, "static-06-tool-mobile.png"), full_page=True)

    check("콘솔 오류 0", len(errors) == 0, "; ".join(errors[:3]))
    check("모바일 콘솔 오류 0", len(merr) == 0, "; ".join(merr[:3]))
    browser.close()

httpd.shutdown()
print(f"\n정적 검증: {PASS} 통과 / {FAIL} 실패")
if PROBLEMS:
    print("문제:", json.dumps(PROBLEMS, ensure_ascii=False, indent=1))
sys.exit(0 if FAIL == 0 else 1)
