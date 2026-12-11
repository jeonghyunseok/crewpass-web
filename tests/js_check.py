"""정적 모드 JS 엔진 검증 (quickjs) — 브라우저 없이 app.js / tool.js 핵심 로직을 실제 실행한다.

이 작업 환경의 Playwright 는 시스템 라이브러리가 없어 돌지 않으므로,
정적 검색·정렬·세후·카드/명세서 생성 로직을 JS 엔진에서 직접 돌려 확인한다.

사용: python3 tests/js_check.py
"""

from __future__ import annotations

import json
import os
import sys

import quickjs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")

PASS = FAIL = 0
FAILS: list[str] = []


def check(name: str, cond, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        FAILS.append(f"{name} {detail}")
        print(f"  ✗ {name} {detail}")


PRELUDE = r"""
var window = {};
var localStorage = {
  _d: {},
  getItem(k) { return Object.prototype.hasOwnProperty.call(this._d, k) ? this._d[k] : null; },
  setItem(k, v) { this._d[k] = String(v); },
  removeItem(k) { delete this._d[k]; }
};
function makeEl(id) {
  const el = {
    id: id, value: "", textContent: "", innerHTML: "", hidden: false, checked: false,
    style: {}, dataset: {}, width: 0, height: 0,
    classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
    addEventListener() {}, removeEventListener() {}, appendChild() {}, remove() {},
    setAttribute() {}, getAttribute() { return null; }, click() {}, focus() {},
    closest() { return null; }, querySelector() { return null; }, querySelectorAll() { return []; },
    getContext() { return CTX2D; },
    toBlob(cb) { cb(null); }, toDataURL() { return "data:image/png;base64,"; }
  };
  return el;
}
var CTX2D = {
  fillStyle: "", strokeStyle: "", lineWidth: 1, font: "", textBaseline: "",
  fillRect() {}, fillText() {}, beginPath() {}, moveTo() {}, lineTo() {},
  quadraticCurveTo() {}, closePath() {}, fill() {}, stroke() {}, save() {}, restore() {},
  createLinearGradient() { return { addColorStop() {} }; },
  measureText(t) { return { width: String(t).length * 20 }; }
};
var __els = {};
var document = {
  readyState: "complete",
  getElementById(id) { if (!__els[id]) __els[id] = makeEl(id); return __els[id]; },
  querySelector() { return null; },
  querySelectorAll() { return []; },
  createElement(tag) { return makeEl(tag); },
  addEventListener() {},
  body: makeEl("body"),
  documentElement: makeEl("html")
};
var navigator = { geolocation: null, clipboard: null };
var location = { search: "", href: "" };
var console = { log() {}, error() {}, warn() {} };
function fetch() { return Promise.reject(new Error("no net")); }
var URLSearchParams = function (s) { this._p = {}; this.get = function () { return null; }; };
var URL = { createObjectURL() { return "blob:"; }, revokeObjectURL() {} };
var Blob = function () {};
"""


def load_script(name: str) -> str:
    with open(os.path.join(ROOT, "static", name), encoding="utf-8") as f:
        return f.read()


def main() -> int:
    jobs = json.load(open(os.path.join(DIST, "data", "jobs.json"), encoding="utf-8"))
    regions = json.load(open(os.path.join(DIST, "data", "regions.json"), encoding="utf-8"))

    ctx = quickjs.Context()
    ctx.eval(PRELUDE)
    ctx.eval("window.CREWPASS_STATIC = true; window.CREWPASS_BASE = '';")
    ctx.eval(load_script("app.js"))
    ctx.eval("window.CrewPassCore.setData(%s);" % json.dumps({"jobs": jobs, "regions": regions, "meta": {}}, ensure_ascii=False))

    def run(expr: str):
        return ctx.eval(expr)

    print("== 정적 검색 엔진 (app.js) ==")
    n = len(jobs)
    check("공고 데이터 로드", n > 600, str(n))

    r = run('JSON.stringify(window.CrewPassCore.parseQuery("내일 부산 사상구 철근 일당 18만"))')
    parsed = json.loads(r)
    check("지역 해석(부산 사상구)", parsed["region_city"] == "부산 사상구", parsed["region_city"])
    check("공종 해석(철근)", parsed["trade"] == "철근", parsed["trade"])
    check("일당 해석(18만)", parsed["min_daily"] == 180000, str(parsed["min_daily"]))

    r = run('JSON.stringify(window.CrewPassCore.parseQuery("강남역 근처 방수"))')
    parsed = json.loads(r)
    check("역 이름 해석(강남역)", parsed["region_city"] in ("서울 강남구", "서울 서초구"), parsed["region_city"])

    res = json.loads(run('''JSON.stringify((function(){
      const p = window.CrewPassCore.parseQuery("부산");
      return window.CrewPassCore.scoreJobs(%s, p, null, null).slice(0,5).map(j => j.region);
    })())''' % json.dumps(jobs, ensure_ascii=False)))
    check("부산 검색", len(res) > 0 and all("부산" in x for x in res), str(res))

    res = json.loads(run('''JSON.stringify((function(){
      const p = window.CrewPassCore.parseQuery("");
      return window.CrewPassCore.scoreJobs(%s, p, null, null).slice(0,10).map(j => j.work_kind || "상용");
    })())''' % json.dumps(jobs, ensure_ascii=False)))
    check("일용 우선 정렬", res[0] == "일용" and res.count("일용") >= 5, str(res))

    res = json.loads(run('''JSON.stringify((function(){
      const p = window.CrewPassCore.parseQuery("일용");
      const anchor = { lat: 35.11555, lng: 129.04259, district: "부산 중구" };
      const got = window.CrewPassCore.scoreJobs(%s, p, anchor, 10);
      return got.slice(0,5).map(j => Math.round(j._distance * 10) / 10);
    })())''' % json.dumps(jobs, ensure_ascii=False)))
    check("부산역 10km 반경", len(res) > 0 and all(d <= 10 for d in res), str(res))

    res = json.loads(run('''JSON.stringify((function(){
      const p = window.CrewPassCore.parseQuery("일용");
      const anchor = { lat: 37.5636, lng: 127.1926, district: "경기 하남시" };
      const got = window.CrewPassCore.scoreJobs(%s, p, anchor, 20);
      return { n: got.length, first: got.slice(0,3).map(j => [j.region, j._same]) };
    })())''' % json.dumps(jobs, ensure_ascii=False)))
    check("하남 20km 반경", res["n"] > 0, str(res))

    # 세후 계산 (Python 과 동일해야 함)
    tax = json.loads(run('JSON.stringify(window.CrewPassCore.dailyTax(190000))'))
    check("세후 19만 JS", tax["net"] == 188900 and tax["income_tax"] == 1000, str(tax))
    tax = json.loads(run('JSON.stringify(window.CrewPassCore.dailyTax(150000))'))
    check("15만 이하 면세 JS", tax["total_tax"] == 0, str(tax))

    card = run('''window.CrewPassCore.jobCard(%s)''' % json.dumps(jobs[0], ensure_ascii=False))
    check("카드 렌더", "<li class=\"job\"" in card and "원문에서 지원" in card or "전화하기" in card)

    # ---- tool.js ----
    print("== 소장 툴 엔진 (tool.js) ==")
    ctx2 = quickjs.Context()
    ctx2.eval(PRELUDE)
    ctx2.eval("window.CREWPASS_STATIC = true; window.CREWPASS_BASE = '';")
    ctx2.eval("window.CREWPASS_TOOL_SAMPLE = ''; window.CREWPASS_MIN_WAGE = 10320; window.CREWPASS_WAGES = %s;" %
              json.dumps({"보통인부": 165000, "형틀목공": 275000, "철근공": 260000}))
    ctx2.eval(load_script("tool.js"))
    ctx2.eval("window.CrewPassTool.setRegions(%s); window.CREWPASS_MIN_WAGE = 10320;" % json.dumps(regions, ensure_ascii=False))

    parsed = json.loads(ctx2.eval('''JSON.stringify(window.CrewPassTool.localParse(
      "12/14(월) 하남 미사 형틀 4명 구함\\n일당 19만원 / 06:30 미사역 3번 출구 집합\\n준비물: 안전화, 헬멧, 장갑\\n현장: 미사강변 3공구\\n연락 010-2481-7730"))'''))
    check("툴 파싱(지역)", parsed["region"] == "경기 하남시" and parsed["region_detail"] == "미사",
          f'{parsed["region"]}/{parsed["region_detail"]}')
    check("툴 파싱(인원·일당)", parsed["headcount"] == 4 and parsed["pay"] == 190000, f'{parsed["headcount"]}/{parsed["pay"]}')
    check("툴 파싱(공종)", parsed["trade"] == "형틀", parsed["trade"])
    check("툴 파싱(현장명)", parsed["company"] == "미사강변 3공구", parsed["company"])
    check("툴 파싱(집합·준비물)", "미사역" in parsed["meeting"] and "안전화" in parsed["supplies"],
          f'{parsed["meeting"]}/{parsed["supplies"]}')

    card = ctx2.eval('window.CrewPassTool.buildCardLocal(%s, "미사 대성인력")' % json.dumps(parsed, ensure_ascii=False))
    flat = card.replace(",", "")
    check("툴 카드 텍스트", "일당 190000원" in flat and "세후 188900원" in flat and "12/14" in card, card[:140])

    pr = json.loads(ctx2.eval('JSON.stringify(window.CrewPassTool.payrollLocal(%s))' % json.dumps(parsed, ensure_ascii=False)))
    check("툴 노임표 합계", pr["total_pay"] == 760000 and pr["total_net"] == 755600, f'{pr["total_pay"]}/{pr["total_net"]}')

    rc = ctx2.eval('window.CrewPassTool.receiptLocal(%s)' % json.dumps(parsed, ensure_ascii=False))
    check("툴 지급명세서", "지급 명세" in rc and "188900" in rc.replace(",", ""), rc[:80])

    parsed2 = json.loads(ctx2.eval('''JSON.stringify(window.CrewPassTool.localParse("부산 사상구 철근 3명 일당 21만 010-1234-5678"))'''))
    check("툴 전국 파싱(부산)", parsed2["region"] == "부산 사상구" and parsed2["trade"] == "철근" and parsed2["pay"] == 210000,
          f'{parsed2["region"]}/{parsed2["trade"]}/{parsed2["pay"]}')

    print(f"\nJS 엔진 검증: {PASS} 통과 / {FAIL} 실패")
    for f in FAILS:
        print(" -", f)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
