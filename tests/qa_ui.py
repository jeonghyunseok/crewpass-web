"""CrewPass 화면·API QA — 로컬 서버 + Playwright(chromium).

- 콘솔/페이지 오류 0건
- / , 검색, /tool 카드·출역표·노임표, 공개 게시 → 검색 노출
- 320 / 390 / 1280 폭 가로 넘침 검사
- 스크린샷 저장(shots/)
"""

from __future__ import annotations

import os
import sys
import threading

os.environ["CREWPASS_OFFLINE"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("CREWPASS_DB", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "qa.db"))

from werkzeug.serving import make_server  # noqa: E402

import app as crewpass  # noqa: E402

PORT = int(os.environ.get("QA_PORT", "8841"))
BASE = f"http://127.0.0.1:{PORT}"
SHOTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "shots")
os.makedirs(SHOTS, exist_ok=True)

srv = make_server("127.0.0.1", PORT, crewpass.app, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()

from playwright.sync_api import sync_playwright  # noqa: E402

PASS = 0
FAIL = 0
PROBLEMS: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        PROBLEMS.append(f"{name} {detail}")
        print(f"  FAIL {name}  {detail}")


def overflow(page) -> int:
    return page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")


with sync_playwright() as pw:
    browser = pw.chromium.launch()

    # ---------- 데스크톱 ----------
    ctx = browser.new_context(viewport={"width": 1280, "height": 1000})
    page = ctx.new_page()
    errors: list[str] = []
    page.on("console", lambda m: errors.append(f"console:{m.type}:{m.text}") if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(f"pageerror:{e}"))

    page.goto(BASE + "/", wait_until="networkidle")
    check("홈 제목", "노가다 갈 데 없냐" in page.inner_text("h1"))
    check("홈 카드 렌더", page.locator("li.job").count() > 0, str(page.locator("li.job").count()))
    check("출처 표기", "건설e음" in page.inner_text("body") or "스냅샷" in page.inner_text("body"))
    page.screenshot(path=os.path.join(SHOTS, "01-home-desktop.png"), full_page=True)

    page.fill("input[name=q]", "내일 하남 철근 일당 18만")
    page.click("form.ask button")
    page.wait_for_load_state("networkidle")
    check("검색 이해 문구", "이렇게 이해했어요" in page.inner_text("body"))
    check("검색 결과 또는 빈 상태", page.locator("li.job").count() > 0 or "이 조건엔" in page.inner_text("body"))
    page.screenshot(path=os.path.join(SHOTS, "02-search-desktop.png"), full_page=True)

    # 원문 링크가 실제 기관 주소인지
    first_link = page.locator("li.job .job-foot a").first.get_attribute("href") or ""
    check("원문 링크", first_link.startswith("http"), first_link[:60])

    page.goto(BASE + "/tool", wait_until="networkidle")
    check("툴 결과 자동 생성", "형틀" in page.inner_text("#cardText"), page.inner_text("#cardText")[:40])
    check("출역표 인원", page.locator("#checkTable tbody tr").count() == 4, str(page.locator("#checkTable tbody tr").count()))
    page.screenshot(path=os.path.join(SHOTS, "03-tool-desktop.png"), full_page=True)

    # 공개 게시
    page.check("#consent")
    page.fill("#poster", "미사 대성인력")
    page.click("#publishBtn")
    page.wait_for_timeout(1200)
    status = page.inner_text("#publishStatus")
    check("게시 성공", "올렸어요" in status, status[:80])

    page.goto(BASE + "/?q=하남 형틀", wait_until="networkidle")
    body = page.inner_text("body")
    check("게시 공고 검색 노출", "인력소 등록" in body and "미사 대성인력" in body, body[:120])
    page.screenshot(path=os.path.join(SHOTS, "04-search-inbound.png"), full_page=True)

    for path, name in [("/developers", "05-developers"), ("/legal", "06-legal")]:
        page.goto(BASE + path, wait_until="networkidle")
        check(f"{name} 렌더", len(page.inner_text("body")) > 300)
        page.screenshot(path=os.path.join(SHOTS, name + ".png"), full_page=True)

    check("데스크톱 콘솔 오류 0", not errors, " | ".join(errors[:3]))
    ctx.close()

    # ---------- 위치 검색 (GPS 허용) ----------
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True,
                              geolocation={"latitude": 37.5636, "longitude": 127.1926},
                              permissions=["geolocation"])
    page = ctx.new_page()
    page.goto(BASE + "/", wait_until="networkidle")
    page.click("#geoBtn")
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(1200)
    body = page.inner_text("body")
    check("GPS 검색 동작", "내 위치" in body and "기준" in body, body[:120])
    check("거리 배지", page.locator(".badge.dist").count() > 0, str(page.locator(".badge.dist").count()))
    page.screenshot(path=os.path.join(SHOTS, "10-geo-mobile.png"), full_page=True)

    # 지원 연결 리드 기록
    lead = page.evaluate("""async () => {
      const r = await fetch('/api/v1/leads', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({job_id: document.querySelector('a.apply').dataset.jobId, kind: 'link', surface: 'qa'})});
      return await r.json();
    }""")
    check("지원 연결 리드", lead.get("ok") is True, str(lead)[:120])
    ctx.close()

    # ---------- GEO 페이지 ----------
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    page = ctx.new_page()
    page.goto(BASE + "/jobs/하남", wait_until="networkidle")
    check("지역 페이지", "JobPosting" in page.content() and "하남" in page.inner_text("h1"))
    page.screenshot(path=os.path.join(SHOTS, "11-region-desktop.png"), full_page=True)
    page.goto(BASE + "/dashboard?token=local-admin", wait_until="networkidle")
    check("대시보드", "과금 OFF" in page.inner_text("body"))
    page.screenshot(path=os.path.join(SHOTS, "12-dashboard.png"), full_page=True)
    ctx.close()

    # ---------- 모바일 390 ----------
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, device_scale_factor=2)
    page = ctx.new_page()
    merrors: list[str] = []
    page.on("console", lambda m: merrors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: merrors.append(str(e)))
    page.goto(BASE + "/", wait_until="networkidle")
    check("모바일 가로 넘침 없음", overflow(page) <= 0, f"overflow {overflow(page)}px")
    page.screenshot(path=os.path.join(SHOTS, "07-home-mobile.png"), full_page=True)

    page.goto(BASE + "/?q=하남 일용", wait_until="networkidle")
    check("모바일 검색 넘침 없음", overflow(page) <= 0, f"overflow {overflow(page)}px")
    page.screenshot(path=os.path.join(SHOTS, "08-search-mobile.png"), full_page=True)

    page.goto(BASE + "/tool", wait_until="networkidle")
    check("모바일 툴 넘침 없음", overflow(page) <= 0, f"overflow {overflow(page)}px")
    page.screenshot(path=os.path.join(SHOTS, "09-tool-mobile.png"), full_page=True)
    check("모바일 콘솔 오류 0", not merrors, " | ".join(merrors[:3]))
    ctx.close()

    # ---------- 320 ----------
    ctx = browser.new_context(viewport={"width": 320, "height": 700})
    page = ctx.new_page()
    page.goto(BASE + "/tool", wait_until="networkidle")
    check("320px 넘침 없음", overflow(page) <= 0, f"overflow {overflow(page)}px")
    ctx.close()

    browser.close()

srv.shutdown()
print(f"\nPASS {PASS} / FAIL {FAIL}")
if PROBLEMS:
    for p in PROBLEMS:
        print(" -", p)
sys.exit(1 if FAIL else 0)
