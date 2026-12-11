#!/usr/bin/env python3
"""실제 Cloudflare 런타임(workerd) + 로컬 D1 로 전 경로를 확인한다.

    npx wrangler dev --port 8791 --var ADMIN_TOKEN:test-admin &
    python3 tests/wrangler_check.py http://127.0.0.1:8791

wrangler 없이 도는 테스트는 node test/run.mjs (node:sqlite D1 대역).
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8791").rstrip("/")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CANDIDATES = [
    os.environ.get("CREWPASS_WEB"),
    os.path.join(ROOT, ".."),
    os.path.join(ROOT, "..", ".."),
    os.path.join(ROOT, "..", "crewpass-web"),
]
WEB = next((p for p in _CANDIDATES if p and os.path.exists(os.path.join(p, "dist", "data", "jobs.json"))),
           os.path.join(ROOT, "..", "crewpass-web"))
JOBS_JSON = os.path.join(WEB, "dist", "data", "jobs.json")
ADMIN = os.environ.get("CREWPASS_ADMIN_TOKEN", "test-admin")

PASS = 0
FAIL = 0


def check(name: str, cond, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        print(f"  ✗ {name} {detail}")


def req(path: str, method: str = "GET", body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, method=method)
    if data:
        request.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read().decode()
            if not raw.strip():
                return response.status, None
            try:
                return response.status, json.loads(raw)
            except json.JSONDecodeError:
                return response.status, raw
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        return exc.code, (json.loads(raw) if raw.strip() else None)


def wait_ready(timeout: float = 60.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            status, _ = req("/api/v1/health")
            if status == 200:
                return True
        except Exception:  # noqa: BLE001 - 서버가 아직 안 떴다
            pass
        time.sleep(1)
    return False


def main() -> int:
    if not wait_ready():
        print("서버가 뜨지 않았어요:", BASE)
        return 1

    status, body = req("/api/v1/health")
    check("health 200", status == 200)
    check("D1 연결", body["db"]["ok"] is True, json.dumps(body.get("db"))[:200])

    if os.path.exists(JOBS_JSON):
        jobs = json.load(open(JOBS_JSON, encoding="utf-8"))[:60]
        status, body = req("/api/v1/admin/jobs/bulk", "POST", {"jobs": jobs}, {"X-Admin-Token": ADMIN})
        check("공공 공고 적재", status == 200 and body.get("upserted") == len(jobs), json.dumps(body)[:200])

    status, body = req("/api/v1/jobs?limit=5")
    check("검색 limit", status == 200 and len(body["jobs"]) <= 5, json.dumps(body)[:150])
    if body and body["jobs"]:
        check("출처·수집시각·원문", all(body["jobs"][0].get(k) for k in ("source_name", "collected_at", "source_url")))

    status, body = req("/api/v1/jobs?near=" + urllib.parse.quote("부산역") + "&radius_km=30&limit=5")
    check("near·반경 검색", status == 200 and body["radius_km"] == 30, json.dumps(body)[:150])

    sample = """12/14(월) 하남 미사 형틀 4명 구함
일당 19만원 / 06:30 미사역 3번 출구 집합
준비물: 안전화, 헬멧, 장갑
현장: 미사강변 3공구
연락 010-2481-7730"""
    status, body = req("/api/v1/jobs", "POST", {"text": sample, "consent": True})
    check("소장 공고 등록 201", status == 201, json.dumps(body, ensure_ascii=False)[:300])
    job = body.get("job") or {}
    code = body.get("manage_code") or ""
    check("세후 실수령 188,900", job.get("net_daily") == 188900, str(job.get("net_daily")))
    check("내리기 코드", len(code) == 8, code)

    status, body = req("/api/v1/jobs/" + urllib.parse.quote(job["id"]))
    check("공고 상세", status == 200 and body["job"]["id"] == job["id"])

    status, body = req("/api/v1/apply", "POST",
                       {"job_id": job["id"], "name": "김현수", "phone": "010-9876-5432", "trade": "형틀", "memo": "차량 있음"})
    check("실시간 지원 접수", status == 201 and body.get("status_label") == "접수 완료", json.dumps(body, ensure_ascii=False)[:300])
    check("연결 안내", (body.get("connect") or {}).get("type") == "phone", json.dumps(body.get("connect"), ensure_ascii=False))

    status, body = req("/mcp", "POST", {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    check("MCP initialize", body["result"]["serverInfo"]["name"] == "crewpass")

    status, body = req("/mcp", "POST", {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                       "params": {"name": "apply_job", "arguments": {"job_id": job["id"], "name": "박철근",
                                                                                    "phone": "010-1111-2222", "trade": "철근"}}})
    check("MCP apply_job", body["result"]["structuredContent"].get("status_label") == "접수 완료", json.dumps(body)[:300])

    status, body = req("/api/v1/dashboard")
    check("대시보드 집계", body["jobs"]["inbound"] >= 1 and body["applications"]["total"] >= 2, json.dumps(body)[:300])
    check("과금 스위치 OFF", body["billing"]["enabled"] is False)

    status, body = req("/api/v1/jobs/" + urllib.parse.quote(job["id"]) + "/applications?manage_code=" + code)
    check("소장 지원자 명단", status == 200 and body["count"] >= 2, json.dumps(body, ensure_ascii=False)[:200])

    status, body = req("/api/v1/jobs/" + urllib.parse.quote(job["id"]), "DELETE", {"manage_code": code})
    check("내리기", status == 200 and body.get("status") == "closed", json.dumps(body)[:200])

    status, body = req("/api/v1/jobs?q=" + urllib.parse.quote("하남") + "&limit=20")
    check("내린 공고 검색 제외", all(j["id"] != job["id"] for j in body["jobs"]))

    status, body = req("/openapi.json")
    check("openapi", status == 200 and "/api/v1/apply" in body["paths"])
    status, body = req("/llms.txt")
    check("llms.txt", status == 200)

    print(f"\n=== workerd + D1 통과 {PASS} / 실패 {FAIL} ===")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
