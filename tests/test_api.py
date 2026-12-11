"""CrewPass API·수집기 자동 점검.

실행: CREWPASS_OFFLINE=1 python3 tests/test_api.py
"""

from __future__ import annotations

import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="crewpass-test-")
os.environ["CREWPASS_OFFLINE"] = "1"
os.environ["CREWPASS_DB"] = os.path.join(TMP, "test.db")

import app as cp  # noqa: E402
import collector  # noqa: E402
import matcher  # noqa: E402
import taxonomy  # noqa: E402

PASS = FAIL = 0
FAILS: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        FAILS.append(f"{name} {detail}")
        print(f"FAIL {name} {detail}")


client = cp.app.test_client()

# --- 기본 ---
r = client.get("/api/v1/health")
check("health", r.status_code == 200 and r.get_json()["ok"])

jobs = client.get("/api/v1/jobs?limit=100").get_json()["jobs"]
check("공고 로드", len(jobs) > 50, str(len(jobs)))
check("출처 필드", all(j.get("source_name") and j.get("source_url") and j.get("collected_at") for j in jobs))
check("원문 링크 http", all(str(j["source_url"]).startswith("http") for j in jobs))

# --- 조건 검색 ---
r = client.get("/api/v1/jobs?region=부산&limit=50").get_json()
check("지역 필터", r["count"] > 0 and all(j["region"].startswith("부산") for j in r["jobs"]), str(r["count"]))

# 전국 확장: 여러 시·도가 검색된다
for region in ("부산", "대구", "창원", "인천 남동구"):
    rr = client.get("/api/v1/jobs", query_string={"region": region, "limit": 10}).get_json()
    check(f"{region} 필터", rr["count"] > 0 and all(region.split()[0] in j["region"] for j in rr["jobs"]), str(rr["count"]))

r = client.get("/api/v1/jobs?limit=30").get_json()
kinds = [j.get("work_kind") for j in r["jobs"]]
check("일용 우선 정렬", kinds[0] == "일용" and kinds.count("일용") >= 10, str(kinds[:6]))
check("작업 구분 필드", all(j.get("work_kind") in ("일용", "단기", "상용") for j in r["jobs"]))
r = client.get("/api/v1/jobs?kind=단기&limit=10").get_json()
check("단기 필터", all(j["work_kind"] == "단기" for j in r["jobs"]))

r = client.get("/api/v1/jobs?trade=철근&limit=50").get_json()
check("공종 필터", r["count"] > 0 and all(j["trade"] == "철근" or "철근" in j["title"] for j in r["jobs"]), str(r["count"]))

r = client.get("/api/v1/jobs?min_daily=180000&limit=50").get_json()
check("최저일당 필터", r["count"] > 0 and all((j.get("daily_amount") or 0) >= 180000 for j in r["jobs"]), str(r["count"]))

# --- 자연어 ---
r = client.post("/api/v1/match", json={"query": "내일 하남에 노가다 갈 데 없냐?"}).get_json()
check("자연어 매칭", r["ok"] and r["count"] > 0 and "건" in r["answer"])
check("자연어 지역 해석", r["query"]["region_city"] == "경기 하남시", str(r["query"]))
check("매칭 결과 출처", all(j.get("source_url") for j in r["jobs"]))

r = client.post("/api/v1/match", json={"query": "형틀 일당 30만 이상"}).get_json()
check("과한 조건은 0건", r["count"] == 0 or all((j.get("daily_amount") or 0) >= 300000 for j in r["jobs"]), str(r["count"]))

# --- 상세 ---
first = jobs[0]
r = client.get(f"/api/v1/jobs/{first['id']}").get_json()
check("상세 조회", r["ok"] and r["job"]["id"] == first["id"])
check("없는 공고 404", client.get("/api/v1/jobs/nope:1").status_code == 404)

# --- 출처/문서 ---
src = client.get("/api/v1/sources").get_json()
check("출처 문서", src["ok"] and any(s["id"] == "eum" for s in src["sources"]))
check("최저임금 상수", src["min_wage_2026"] == 10320)
check("llms.txt", "CrewPass" in client.get("/llms.txt").get_data(as_text=True))
check("openapi", client.get("/openapi.json").get_json()["openapi"].startswith("3."))
check("mcp 스키마", len(client.get("/mcp.json").get_json()["tools"]) == 4)

# --- 툴 ---
text = "12/14(월) 하남 미사 형틀 4명 구함\n일당 19만원 / 06:30 미사역 3번 출구 집합\n준비물: 안전화, 헬멧\n연락 010-2481-7730"
r = client.post("/api/v1/tool/preview", json={"text": text}).get_json()
p = r["parsed"]
check("툴 파싱", p["headcount"] == 4 and p["pay"] == 190000 and p["trade"] == "형틀", str(p))
check("툴 지역", p["region"] == "경기 하남시" and p["region_detail"] == "미사")
check("툴 집합", "미사역" in p["meeting"], p["meeting"])
check("툴 카드", "형틀" in r["card"] and "190,000" in r["card"])
check("툴 출역표", len(r["checklist"]) == 4)
check("툴 노임표", r["payroll"]["total_pay"] == 760000, str(r["payroll"]["total_pay"]))
check("툴 시중노임 비교", r["payroll"]["market_pct"] == 69, str(r["payroll"]["market_pct"]))

# --- 일용근로소득 세후 ---
check("세후 19만", r["payroll"]["tax"]["net"] == 188900 and r["payroll"]["tax"]["income_tax"] == 1000, str(r["payroll"]["tax"]))
check("세후 15만 이하 면세", __import__("tool_engine").daily_tax(150000)["total_tax"] == 0)
check("명세서 텍스트", "지급 명세" in r["receipt"] and "188,900" in r["receipt"])

# --- 게시 ---
r = client.post("/api/v1/inbound", json={"text": text})
check("동의 없으면 거부", r.status_code == 400 and r.get_json()["error"] == "consent_required")

r = client.post("/api/v1/inbound", json={"text": "하남 미사 보통인부 2명 일당 5만원 010-1111-2222", "consent": True})
check("최저임금 미달 게시 차단", r.status_code == 400 and r.get_json()["error"] == "below_minimum_wage", str(r.get_json()))

r = client.post("/api/v1/inbound", json={"text": text, "consent": True, "company": "미사 대성인력"})
data = r.get_json()
check("게시 성공", r.status_code == 200 and data["ok"] and data["token"])
row_id = data["id"]

found = client.get("/api/v1/jobs?q=하남 형틀").get_json()["jobs"]
check("검색 노출", any(j["id"] == f"inbound:{row_id}" for j in found), str(len(found)))
mine = next(j for j in found if j["id"] == f"inbound:{row_id}")
check("게시 공고 연락처", mine.get("contact") == "010-2481-7730")

r = client.post(f"/api/v1/inbound/{row_id}/withdraw", json={"token": data["token"]})
check("내리기", r.status_code == 200 and r.get_json()["ok"])
after = client.get("/api/v1/jobs?q=하남 형틀").get_json()["jobs"]
check("내린 뒤 미노출", all(j["id"] != f"inbound:{row_id}" for j in after))

r = client.post(f"/api/v1/inbound/{row_id}/withdraw", json={"token": "wrong"})
check("잘못된 코드 거부", r.status_code == 403)

# --- 최저임금 미달 공고는 노출 금지 ---
low = dict(first, id="test:low", pay_min=50000, pay_max=50000, pay_text="50000원", pay_type="일급",
           hourly_equiv=6250, minwage_ok=0, employment_type="일용직", title="테스트 저임금")
parsed = matcher.parse_query("")
check("미달 공고 필터", all(j["id"] != "test:low" for j in matcher.search([low], parsed)))

# --- 수집기 정규화 ---
snap_jobs, meta = collector.load_snapshot()
check("스냅샷 로드", len(snap_jobs) > 100, str(len(snap_jobs)))
check("스냅샷 수집시각", all(j["collected_at"] for j in snap_jobs))
check("정규화 급여", all("pay_type" in j and "minwage_ok" in j for j in snap_jobs))

# --- robots / 라이선스 표기 ---
check("robots 함수 존재", callable(collector.robots_allows))
check("고용24 어댑터 제거", not hasattr(collector, "Work24Source") and "work24" not in collector.SOURCES)
check("work24 XML 파서 제거", not hasattr(collector, "parse_work24_xml"))
check("eum 상업 이용 표기", "가능" in collector.SOURCES["eum"]["commercial"])

# --- 전국 수집 범위 ---
check("전국 시·도 목록", len(collector.SIDO_LIST) == 17)
check("전국 수집 모드", collector.CrewEumSource().areas == [])

# --- 위치·반경 검색 ---
import geo  # noqa: E402

r = client.get("/api/v1/jobs?lat=37.5636&lng=127.1926&radius_km=10&limit=50").get_json()
check("GPS 반경 검색", r["ok"] and r["count"] > 0 and r["anchor"]["kind"] == "gps", str(r.get("count")))
check("반경 필터", all((j.get("distance_km") or 0) <= 10 for j in r["jobs"]),
      str([j.get("distance_km") for j in r["jobs"]][:5]))
check("거리순 정렬", all((r["jobs"][i].get("distance_km") or 0) <= (r["jobs"][i + 1].get("distance_km") or 0)
                     for i in range(len(r["jobs"]) - 1)))
check("거리 라벨 표시", all(j.get("distance_label") for j in r["jobs"]),
      str([j.get("distance_label") for j in r["jobs"][:3]]))

r = client.get("/api/v1/jobs?near=강남역&radius_km=5&limit=20").get_json()
check("역 기준 검색", r["ok"] and r["anchor"]["label"] == "강남역", str(r.get("anchor")))
check("역→시·군·구 해석", bool(r["anchor"].get("district")), str(r["anchor"].get("district")))
r = client.get("/api/v1/jobs?near=부산역&radius_km=10&limit=20").get_json()
check("부산역 반경 검색", r["anchor"]["label"] == "부산역" and all((j.get("distance_km") or 0) <= 10 for j in r["jobs"]),
      str([(j["region"], j.get("distance_km")) for j in r["jobs"][:3]]))
r = client.get("/api/v1/jobs?near=대전역&radius_km=10&limit=20").get_json()
check("대전역 반경 검색", all((j.get("distance_km") or 0) <= 10 for j in r["jobs"]), str(r["count"]))

n = geo.nearest_place(37.5636, 127.1926)
check("내 위치 해석", n["district"] == "경기 하남시", str(n))
check("하버사인", abs(geo.haversine(37.5636, 127.1926, 37.3944, 127.1111) - 20.1) < 1.0)
check("전국 구역 수", len(geo.load()["districts"]) > 200 and len(geo.load()["stations"]) > 30)

# --- 자연어 + 위치 ---
r = client.post("/api/v1/match", json={"query": "내일 하남에 노가다 갈 데 없냐?",
                                       "lat": 37.5636, "lng": 127.1926, "radius_km": 20}).get_json()
check("자연어+GPS", r["ok"] and r["radius_km"] == 20 and all(j.get("distance_km") is not None for j in r["jobs"]))

# --- 리드/지원 연결 ---
any_id = r["jobs"][0]["id"] if r["jobs"] else first["id"]
r = client.post("/api/v1/leads", json={"job_id": any_id, "kind": "link", "surface": "test"})
data = r.get_json()
check("리드 기록", r.status_code == 200 and data["ok"] and data["url"], str(data)[:120])
check("과금 꺼짐", data["billing_enabled"] is False and data["billed_krw"] == 0)
r = client.post("/api/v1/leads", json={"job_id": "nope:1", "kind": "link"})
check("없는 공고 리드 404", r.status_code == 404)
r = client.get(f"/api/v1/jobs/{any_id}/connect")
check("지원 연결", r.status_code == 200 and r.get_json()["url"])

# --- 스폰서 ---
r = client.post("/api/v1/inbound", json={"text": text, "consent": True, "company": "스폰서테스트"})
sp = r.get_json()
r = client.post(f"/api/v1/inbound/{sp['id']}/sponsor", json={"token": sp["token"], "days": 7})
check("스폰서 켜기(무료)", r.status_code == 200 and r.get_json()["ok"], str(r.get_json()))
jobs_after = client.get("/api/v1/jobs?q=하남 형틀&limit=20").get_json()["jobs"]
mine = next((j for j in jobs_after if j["id"] == f"inbound:{sp['id']}"), None)
check("스폰서 표시", mine is not None and mine.get("sponsored") == 1, str(mine and mine.get("sponsored")))
top = client.get("/api/v1/jobs?q=하남 형틀&limit=3").get_json()["jobs"]
check("스폰서 상단 노출", top and top[0]["id"] == f"inbound:{sp['id']}", str([j["id"] for j in top]))

# --- GEO: 사이트맵·JSON-LD·지역 페이지 ---
r = client.get("/sitemap.xml")
check("사이트맵", r.status_code == 200 and b"<urlset" in r.data and b"/jobs/" in r.data)
r = client.get("/jobs/하남")
html = r.data.decode()
check("지역 페이지", r.status_code == 200 and "JobPosting" in html)
import json as _json  # noqa: E402
import re as _re  # noqa: E402
blocks = _re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, _re.S)
ld = _json.loads(blocks[0])
check("ItemList 구조", ld["@type"] == "ItemList" and len(ld["itemListElement"]) > 0)
check("JobPosting 필수필드", all(k in ld["itemListElement"][0]["item"] for k in
                                 ["@type", "title", "description", "datePosted", "hiringOrganization", "jobLocation"]))
jid = ld["itemListElement"][0]["item"]["identifier"]["value"]
r = client.get(f"/job/{jid}")
html = r.data.decode()
b2 = _re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, _re.S)
check("공고 상세 JSON-LD", r.status_code == 200 and _json.loads(b2[0])["@type"] == "JobPosting")

# --- MCP (HTTP) ---
def rpc(m):
    resp = client.post("/mcp", json=m)
    return resp.get_json()

init = rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}})
check("MCP initialize", init["result"]["protocolVersion"] and init["result"]["serverInfo"]["name"] == "crewpass")
tools = rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
check("MCP tools", {t["name"] for t in tools} == {"search_jobs", "get_job", "list_sources", "connect_job"})
res = rpc({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
           "params": {"name": "search_jobs", "arguments": {"lat": 37.5636, "lng": 127.1926, "radius_km": 20, "limit": 3}}})
payload = res["result"]["structuredContent"]
check("MCP 위치 검색", payload["count"] > 0 and payload["anchor"]["kind"] == "gps")
check("MCP 결과 출처", all(j.get("source_url") for j in payload["jobs"]))
jid2 = payload["jobs"][0]["id"]
res = rpc({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
           "params": {"name": "connect_job", "arguments": {"id": jid2, "kind": "link"}}})
check("MCP 지원 연결", res["result"]["structuredContent"]["ok"] is True)
res = rpc({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "list_sources", "arguments": {}}})
check("MCP 출처", len(res["result"]["structuredContent"]["sources"]) == len(collector.SOURCES))
check("MCP 알 수 없는 툴", "isError" in rpc({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                                          "params": {"name": "nope", "arguments": {}}})["result"])

# --- 대시보드 ---
check("대시보드 잠금", client.get("/dashboard").status_code == 403)
dash = client.get("/dashboard?token=local-admin")
check("대시보드 열림", dash.status_code == 200 and "과금 OFF" in dash.data.decode())
check("리드 요약", client.get("/api/v1/leads?token=local-admin").get_json()["summary"]["total"] >= 1)

print(f"\nPASS {PASS} / FAIL {FAIL}")
for f in FAILS:
    print(" -", f)
sys.exit(1 if FAIL else 0)
