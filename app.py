"""CrewPass — 하남·미사 건설 일용 인력 AI 연결 MVP.

실행:  python3 app.py   (기본 http://127.0.0.1:8840)
환경변수
  CREWPASS_OFFLINE=1   실수집을 건너뛰고 스냅샷만 사용
  CREWPASS_DB=...      sqlite 경로(기본 data/crewpass.db)
"""

from __future__ import annotations

import hashlib
import json
import urllib.parse
import os
import re
import secrets
import threading
from datetime import date, datetime

from flask import Flask, jsonify, render_template, request

import collector
import config
import geo
import matcher
import mcp_core
import taxonomy
import tool_engine

app = Flask(__name__)
app.config["JSON_AS_ASCII"] = False

STORE = collector.Store()

# ---------------------------------------------------------------------------
# Flask 모드 / GitHub Pages 정적 모드 공통 URL
# ---------------------------------------------------------------------------
BASE_PATH = os.environ.get("CREWPASS_BASE_PATH", "").rstrip("/")
STATIC_MODE = os.environ.get("CREWPASS_STATIC") == "1"
# 정적 배포에서 자산 캐시(약 10분)를 피하려고 빌드 시각을 붙인다.
ASSET_VERSION = os.environ.get("CREWPASS_ASSET_VERSION", str(int(__import__("time").time())))
STATIC_PAGES = {"/": "index.html", "/tool": "tool.html", "/legal": "legal.html",
                "/developers": "developers.html"}


def page_url(path: str) -> str:
    """같은 템플릿이 서버(Flask)와 정적(GitHub Pages) 양쪽에서 동작하도록 링크를 바꾼다."""
    if not STATIC_MODE:
        return BASE_PATH + path
    base, sep, qs = path.partition("?")
    mapped = STATIC_PAGES.get(base)
    if mapped is None:
        if base in ("/llms.txt", "/openapi.json", "/mcp.json", "/sitemap.xml", "/robots.txt"):
            mapped = base.lstrip("/")
        else:
            mapped = "index.html"
    return BASE_PATH + "/" + mapped + (sep + qs if sep else "")


def job_slug(job_id: str) -> str:
    """정적 페이지 파일명용 안전한 슬러그('eum:K18…' → 'eum_K18…')."""
    return re.sub(r"[^0-9A-Za-z가-힣_-]", "_", str(job_id))


def job_page_url(job_id: str) -> str:
    if STATIC_MODE:
        return f"{BASE_PATH}/job/{job_slug(job_id)}.html"
    return f"{BASE_PATH}/job/{job_id}"


def public_base() -> str:
    return os.environ.get("CREWPASS_PUBLIC_BASE") or request.host_url.rstrip("/")


@app.context_processor
def inject_globals():
    return {
        "base": BASE_PATH,
        "static_mode": STATIC_MODE,
        "u": page_url,
        "job_url": job_page_url,
        "asset": lambda name: f"{BASE_PATH}/static/{name}" + (f"?v={ASSET_VERSION}" if STATIC_MODE else ""),
    }


def _md(value: str) -> str:
    if not value:
        return ""
    try:
        return f"{int(value[5:7])}/{int(value[8:10])}"
    except (ValueError, IndexError):
        return value


def _dt(value: str) -> str:
    if not value:
        return ""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})", value)
    if m:
        return f"{m.group(2)}-{m.group(3)} {m.group(4)}:{m.group(5)}"
    return value


app.jinja_env.filters["md"] = _md
app.jinja_env.filters["dt"] = _dt
app.jinja_env.filters["trade_label"] = taxonomy.trade_label


def _short_money(text: str) -> str:
    def repl(m):
        n = int(m.group(1))
        if n >= 100000 and n % 10000 == 0:
            return f"{n // 10000}만원"
        if n >= 100000:
            return f"{n / 10000:.1f}만원".replace(".0", "")
        return f"{n:,}원"

    return re.sub(r"(\d{4,})원", repl, text or "")


def _payline(job: dict) -> str:
    text = _short_money(job.get("pay_text") or "")
    pay_type = job.get("pay_type") or ""
    unit = {"일급": "일당", "시급": "시급", "시급(표기)": "시급", "월급": "월급", "연봉": "연봉"}.get(pay_type, "")
    if unit and unit not in text and text and not text.startswith("급여"):
        return f"{unit} {text}"
    return text or "급여 협의"


def _src_short(job_or_name) -> str:
    name = str(job_or_name or "")
    if "건설e음" in name:
        return "건설e음"
    if "고용24" in name:
        return "고용24"
    if "인력소" in name:
        return "인력소"
    if "스냅샷" in name:
        return "건설e음 스냅샷"
    return name


app.jinja_env.filters["payline"] = _payline
app.jinja_env.filters["src_short"] = _src_short
COLLECT_STATE = {
    "mode": "seed",              # seed | live | snapshot
    "last_run": None,
    "last_error": None,
    "robots": None,
    "scope": "전국",
    "areas": collector.SIDO_LIST,
    "requests": 0,
}
_collect_lock = threading.Lock()

TOOL_SAMPLE = """12/14(월) 하남 미사 형틀 4명 구함
일당 19만원 / 06:30 미사역 3번 출구 집합
준비물: 안전화, 헬멧, 장갑
현장: 미사강변 3공구
연락 010-2481-7730"""


# ---------------------------------------------------------------------------
# 수집
# ---------------------------------------------------------------------------

def seed_if_empty() -> None:
    if STORE.counts()["total"] > 0:
        return
    jobs, meta = collector.load_snapshot()
    if jobs:
        STORE.upsert_jobs(jobs)
        STORE.backfill_geo()
        STORE.log_collect("sample", True, len(jobs), meta)
        COLLECT_STATE.update({"mode": "snapshot", "last_run": meta.get("collected_at"),
                              "robots": "robots.txt 없음(404) — 제한 없음"})


def refresh_live() -> dict:
    with _collect_lock:
        meta: dict = {}
        jobs: list[dict] = []
        try:
            source = collector.CrewEumSource()
            jobs, meta = source.fetch()
        except Exception as exc:  # noqa: BLE001 - 수집 실패는 화면을 죽이지 않는다
            meta = {"ok": False, "reason": f"{exc.__class__.__name__}: {exc}"}
        if jobs:
            STORE.upsert_jobs(jobs)
            STORE.delete_source("sample")
            STORE.backfill_geo()
            STORE.dedupe()
            STORE.prune()
            collector.write_cache(jobs, meta)
            COLLECT_STATE.update({"mode": "live", "last_run": meta.get("collected_at"),
                                  "last_error": None, "robots": meta.get("robots"),
                                  "requests": meta.get("requests", 0)})
        else:
            COLLECT_STATE["last_error"] = meta.get("reason") or (meta.get("errors") or ["수집 결과 없음"])[0]
        STORE.log_collect("eum", bool(jobs), len(jobs), meta)
        return {"ok": bool(jobs), "count": len(jobs), "meta": meta}


def _refresh_in_background() -> None:
    if os.environ.get("CREWPASS_OFFLINE") == "1":
        return
    threading.Thread(target=refresh_live, daemon=True).start()


# ---------------------------------------------------------------------------
# 공고 모으기
# ---------------------------------------------------------------------------

def all_jobs() -> list[dict]:
    jobs = STORE.all_jobs()
    jobs.extend(collector.inbound_to_job(row) for row in STORE.inbound_jobs())
    return jobs


def district_of(label: str) -> str:
    """'경기 하남시 미사' / '부산 사상구' / '강남역' → 같은 지역권으로 볼 기준 이름."""
    hit = geo.match_region(label)
    if not hit:
        return ""
    return hit["name"]


def make_anchor(lat: float | None = None, lng: float | None = None, near: str = "") -> dict | None:
    """좌표 또는 지역·역 이름으로 검색 기준점을 만든다(전국 어디든)."""
    if lat is not None and lng is not None:
        near_hit = geo.nearest_place(lat, lng)
        return {"lat": lat, "lng": lng, "label": f"내 위치({near_hit['label']} 인근)",
                "kind": "gps", "district": near_hit.get("district") or near_hit.get("label", "")}
    if near:
        hit = geo.resolve(near)
        if hit:
            hit["district"] = district_of(hit["label"])
            if hit.get("kind") == "sido":
                hit["precision"] = "시·도 중심"
            return hit
    return None


def _float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def find_jobs(query: str = "", filters: dict | None = None, limit: int = 20,
              anchor: dict | None = None, radius_km: float | None = None) -> tuple[list[dict], dict, list[dict]]:
    filters = filters or {}
    parsed = matcher.parse_query(query) if query else {
        "query": "", "region_key": "", "region_city": "", "trade": "", "min_daily": None,
        "when": "", "work_date": "", "daily_only": False, "safety_free": False, "wants_near": False,
        "radius_km": None,
    }
    # 명시 필터가 있으면 질의보다 우선
    if filters.get("region"):
        wanted = str(filters["region"]).strip()
        hit = geo.match_region(wanted)
        parsed["region_key"] = wanted
        parsed["region_city"] = (hit or {}).get("name") or taxonomy.CITY_ALIASES.get(wanted, wanted)
    if filters.get("kind"):
        parsed["kind"] = str(filters["kind"])
    if filters.get("trade"):
        parsed["trade"] = filters["trade"]
    if filters.get("min_daily"):
        try:
            parsed["min_daily"] = int(filters["min_daily"])
        except (TypeError, ValueError):
            pass
    if filters.get("daily_only"):
        parsed["daily_only"] = True

    results = matcher.search(all_jobs(), parsed, limit=limit, anchor=anchor, radius_km=radius_km)
    relaxed = []
    if not results and parsed.get("trade"):
        loose = dict(parsed, trade="")
        results = matcher.search(all_jobs(), loose, limit=limit, anchor=anchor, radius_km=radius_km)
        if results:
            relaxed.append("공종 조건을 빼고 가까운 곳부터 보여드려요")
    if not results and parsed.get("region_city") and not anchor:
        sido = geo.sido_of(parsed["region_city"]) or parsed["region_city"].split()[0]
        if geo.match_region(sido) and sido != parsed["region_city"]:
            loose = dict(parsed, region_city=sido, region_key=sido)
            results = matcher.search(all_jobs(), loose, limit=limit, anchor=anchor, radius_km=radius_km)
            if results:
                relaxed.append(f"{parsed['region_key']} 안에는 지금 공고가 없어 {sido} 전체를 보여드려요")
    return results, parsed, relaxed


# ---------------------------------------------------------------------------
# 화면
# ---------------------------------------------------------------------------

@app.get("/")
def home():
    q = request.args.get("q", "").strip()
    near = request.args.get("near", "").strip()
    lat, lng = _float(request.args.get("lat")), _float(request.args.get("lng"))
    radius = _float(request.args.get("radius"))
    anchor = make_anchor(lat, lng, near)
    if not anchor and q:
        anchor = make_anchor(near=q)

    if anchor and radius is None:
        radius = 20.0  # 위치를 줬으면 기본 20km
    if not q:
        q = "" if anchor else "전국 일용"

    jobs, parsed, relaxed = find_jobs(q, limit=30, anchor=anchor, radius_km=radius)
    public = [j for j in all_jobs() if j.get("minwage_ok", 1)]
    sidos = {geo.sido_of(j.get("region") or "") for j in public}
    sidos.discard("")
    stats = {
        "total": len(public),
        "daily": len([j for j in public if j.get("employment_type") == "일용직"]),
        "short": len([j for j in public if (j.get("work_kind") or "") == "단기"]),
        "sido": len(sidos),
        "inbound": len([j for j in public if j.get("source") == "inbound"]),
        "collected": COLLECT_STATE.get("last_run"),
        "mode": COLLECT_STATE.get("mode"),
    }
    if anchor and not jobs:
        relaxed.append(f"반경 {radius:g}km 안에 맞는 공고가 없어요. 반경을 넓혀 보세요.")
    return render_template("index.html", q=q, jobs=jobs, parsed=parsed, relaxed=relaxed,
                           stats=stats, state=COLLECT_STATE, summary=matcher.summary_line(parsed),
                           sources=collector.SOURCES, min_wage=taxonomy.MIN_WAGE_2026,
                           min_day=taxonomy.MIN_DAILY_8H, trades=taxonomy.TRADES,
                           anchor=anchor, radius=radius, near=near,
                           billing=config.BILLING_ENABLED, price=config.PRICE)


WAGE_PREVIEW_ORDER = ["보통인부", "형틀목공", "철근공", "콘크리트공", "방수공", "타일공",
                      "미장공", "조적공", "도장공", "배관공", "전기공", "용접공", "비계공", "특별인부"]


@app.get("/tool")
def tool_page():
    table = [(n, taxonomy.WAGE_TABLE[n]) for n in WAGE_PREVIEW_ORDER if n in taxonomy.WAGE_TABLE]
    return render_template("tool.html", sample=TOOL_SAMPLE, min_wage=taxonomy.MIN_WAGE_2026,
                           min_day=taxonomy.MIN_DAILY_8H, trades=taxonomy.TRADES,
                           wage_table=table, wage_source=taxonomy.WAGE_SOURCE,
                           wage_table_dict=taxonomy.WAGE_TABLE)


@app.get("/developers")
def developers():
    return render_template("developers.html", sources=collector.SOURCES, state=COLLECT_STATE)


@app.get("/legal")
def legal():
    return render_template("legal.html", sources=collector.SOURCES, state=COLLECT_STATE,
                           logs=STORE.last_log(), min_wage=taxonomy.MIN_WAGE_2026,
                           wage_source=taxonomy.WAGE_SOURCE)


# ---------------------------------------------------------------------------
# 공개 API (외부 AI 비서가 직접 호출)
# ---------------------------------------------------------------------------

def _net_info(job: dict) -> dict:
    """일당 기준 예상 세후 실수령액(일용근로소득)."""
    daily = matcher._daily_amount(job)
    if not daily:
        return {}
    tax = tool_engine.daily_tax(daily)
    return {"net_daily": tax["net"], "tax_daily": tax["total_tax"], "daily_amount": daily}


def job_public(job: dict) -> dict:
    keep = ["id", "source", "source_name", "source_url", "title", "company", "region", "region_group", "region_label",
            "trade", "employment_type", "work_kind", "sido", "pay_type", "pay_min", "pay_max", "pay_text", "hourly_equiv",
            "posted_at", "deadline", "collected_at", "contact", "tags", "score", "daily_amount", "why",
            "supplies", "meeting", "description",
            "headcount", "filled", "distance_km", "distance_label", "same_area",
            "lat", "lng", "geo_label", "geo_precision", "sponsored", "sponsored_until"]
    out = {k: job.get(k) for k in keep if k in job}
    out["trade_label"] = taxonomy.trade_label(job.get("trade", ""))
    out["minwage_ok"] = bool(job.get("minwage_ok", 1))
    if out.get("net_daily") is None:
        out.update(_net_info(job))
    return out


@app.get("/api/v1/health")
def api_health():
    return jsonify({"ok": True, "service": "crewpass", "time": collector.iso(collector.now_kst()),
                    "mode": COLLECT_STATE["mode"], "jobs": STORE.counts()})


def _anchor_from_request(args, body: dict | None = None) -> tuple[dict | None, float | None]:
    body = body or {}
    lat = _float(args.get("lat")) if args else None
    lng = _float(args.get("lng")) if args else None
    if lat is None and body:
        lat, lng = _float(body.get("lat")), _float(body.get("lng"))
    near = ((args.get("near") if args else "") or body.get("near") or "").strip()
    radius = _float(args.get("radius") or args.get("radius_km")) if args else None
    if radius is None and body:
        radius = _float(body.get("radius_km") or body.get("radius"))
    anchor = make_anchor(lat, lng, near)
    if anchor and radius is None:
        radius = 20.0
    return anchor, radius


@app.get("/api/v1/jobs")
def api_jobs():
    q = request.args.get("q", "").strip()
    filters = {
        "region": request.args.get("region", ""),
        "trade": request.args.get("trade", ""),
        "min_daily": request.args.get("min_daily", ""),
        "daily_only": request.args.get("daily_only") in ("1", "true", "yes"),
        "kind": request.args.get("kind", ""),
    }
    limit = min(int(request.args.get("limit", 20) or 20), 100)
    anchor, radius = _anchor_from_request(request.args)
    jobs, parsed, relaxed = find_jobs(q, filters, limit=limit, anchor=anchor, radius_km=radius)
    return jsonify({
        "ok": True,
        "query": parsed,
        "anchor": ({k: v for k, v in anchor.items() if k in ("label", "lat", "lng", "kind", "precision", "district")}
                   if anchor else None),
        "radius_km": radius,
        "summary": matcher.summary_line(parsed),
        "count": len(jobs),
        "relaxed": relaxed,
        "jobs": [job_public(j) for j in jobs],
        "attribution": "공고 원문과 출처는 각 항목의 source_url 에 있습니다. 최저임금 미달 공고는 제외됩니다.",
    })


@app.post("/api/v1/match")
def api_match():
    body = request.get_json(silent=True) or {}
    query = (body.get("query") or "").strip()
    filters = {
        "region": body.get("region", ""),
        "trade": body.get("trade", ""),
        "min_daily": body.get("min_daily", ""),
        "daily_only": body.get("daily_only", False),
        "kind": body.get("kind", ""),
    }
    limit = min(int(body.get("limit", 10) or 10), 50)
    anchor, radius = _anchor_from_request(request.args, body)
    jobs, parsed, relaxed = find_jobs(query, filters, limit=limit, anchor=anchor, radius_km=radius)
    answer = _answer_text(parsed, jobs)
    return jsonify({
        "ok": True, "answer": answer, "query": parsed, "count": len(jobs),
        "anchor": ({k: v for k, v in anchor.items() if k in ("label", "lat", "lng", "kind", "precision", "district")}
                   if anchor else None),
        "radius_km": radius,
        "relaxed": relaxed, "jobs": [job_public(j) for j in jobs],
    })


def _answer_text(parsed: dict, jobs: list[dict]) -> str:
    if not jobs:
        return ("지금 조건에 맞는 공고가 없어요. 지역을 넓히거나 일당 조건을 낮춰서 다시 물어봐 주세요. "
                "새 공고는 인력소 등록과 30분 주기 수집으로 계속 들어옵니다.")
    first = jobs[0]
    bits = [f"{len(jobs)}건 찾았어요."]
    bits.append(f"가장 먼저 볼 곳은 {first['title']} ({first['region']}, {first['pay_text']}).")
    if first.get("source") == "inbound":
        bits.append(f"인력소가 직접 올린 공고라 문의처가 있습니다: {first.get('contact') or '툴에서 확인'}.")
    src = "인력소 등록" if first.get("source") == "inbound" else "건설e음 공개 공고"
    bits.append(f"출처는 {src}이고, 원문 링크는 source_url 에 있습니다.")
    return " ".join(bits)


@app.get("/api/v1/jobs/<job_id>")
def api_job(job_id: str):
    job = STORE.get_job(job_id)
    if not job:
        for row in STORE.inbound_jobs():
            if f"inbound:{row['id']}" == job_id:
                return jsonify({"ok": True, "job": job_public(collector.inbound_to_job(row))})
        return jsonify({"ok": False, "error": "not_found"}), 404
    return jsonify({"ok": True, "job": job_public(job)})


@app.get("/api/v1/sources")
def api_sources():
    return jsonify({
        "ok": True,
        "sources": list(collector.SOURCES.values()),
        "collector": COLLECT_STATE,
        "logs": STORE.last_log(),
        "min_wage_2026": taxonomy.MIN_WAGE_2026,
        "wage_table_source": taxonomy.WAGE_SOURCE,
    })


@app.get("/api/v1/stats")
def api_stats():
    jobs = all_jobs()
    by_trade: dict[str, int] = {}
    for j in jobs:
        if j.get("minwage_ok", 1):
            by_trade[j.get("trade", "기타")] = by_trade.get(j.get("trade", "기타"), 0) + 1
    return jsonify({"ok": True, "counts": STORE.counts(),
                    "public": len([j for j in jobs if j.get("minwage_ok", 1)]),
                    "by_trade": by_trade, "collector": COLLECT_STATE})


@app.post("/api/v1/inbound")
def api_inbound():
    body = request.get_json(silent=True) or {}
    text = body.get("text") or ""
    parsed = tool_engine.parse_recruit_text(text)
    record = tool_engine.to_inbound(parsed, body)
    consent = bool(body.get("consent"))
    if not consent:
        return jsonify({"ok": False, "error": "consent_required",
                        "message": "공개 게시에 동의해야 보드에 올릴 수 있어요."}), 400
    if not record.get("title"):
        return jsonify({"ok": False, "error": "empty", "message": "구인글을 먼저 붙여넣어 주세요."}), 400
    if record.get("pay") and not record.get("contact"):
        return jsonify({"ok": False, "error": "contact_required",
                        "message": "공개 게시에는 연락처가 필요해요. (근로자가 바로 문의할 수 있게)"}), 400

    pay = record.get("pay")
    if pay and record.get("pay_type") == "일급" and round(pay / 8) < taxonomy.MIN_WAGE_2026:
        return jsonify({"ok": False, "error": "below_minimum_wage",
                        "message": f"일당 {pay:,}원은 8시간 기준 최저임금({taxonomy.MIN_DAILY_8H:,}원)보다 낮아 게시할 수 없어요. "
                                   "(직업안정법 제25조)"}), 400

    token = secrets.token_urlsafe(8)
    record.update({"created_at": collector.iso(collector.now_kst()), "token": token})
    row_id = STORE.add_inbound(record)
    return jsonify({"ok": True, "id": row_id, "token": token,
                    "manage_url": f"/api/v1/inbound/{row_id}/withdraw",
                    "search_url": f"/?q={record.get('region', '')} {record.get('trade', '')}".strip(),
                    "record": record})


@app.post("/api/v1/inbound/<int:row_id>/withdraw")
def api_inbound_withdraw(row_id: int):
    body = request.get_json(silent=True) or {}
    token = body.get("token") or request.args.get("token", "")
    if not token:
        return jsonify({"ok": False, "error": "token_required"}), 400
    ok = STORE.set_inbound_published(row_id, False, token)
    return jsonify({"ok": ok, "id": row_id}), (200 if ok else 403)


@app.post("/api/v1/collect")
def api_collect():
    result = refresh_live()
    return jsonify({"ok": result["ok"], "count": result["count"], "meta": result["meta"],
                    "collector": COLLECT_STATE})


@app.post("/api/v1/tool/parse")
def api_tool_parse():
    return _tool_preview()


@app.post("/api/v1/tool/preview")
def api_tool_preview():
    return _tool_preview()


def _tool_preview():
    body = request.get_json(silent=True) or {}
    text = body.get("text", "")
    parsed = tool_engine.parse_recruit_text(text)
    parsed = tool_engine.apply_overrides(parsed, body.get("overrides") or {})
    payroll = tool_engine.payroll(parsed)
    return jsonify({"ok": True, "parsed": parsed, "card": tool_engine.build_card(parsed, body.get("poster", "")),
                    "checklist": tool_engine.checklist_rows(parsed), "payroll": payroll,
                    "receipt": tool_engine.receipt_text(parsed),
                    "min_wage": {"hourly": taxonomy.MIN_WAGE_2026, "daily_8h": taxonomy.MIN_DAILY_8H}})




# ---------------------------------------------------------------------------
# MCP (HTTP) · 리드 · 스폰서 · GEO 페이지
# ---------------------------------------------------------------------------

def _find_any_job(job_id: str) -> dict | None:
    job = STORE.get_job(job_id)
    if job:
        return job
    for row in STORE.inbound_jobs():
        if f"inbound:{row['id']}" == job_id:
            return collector.inbound_to_job(row)
    return None


@app.get("/mcp")
def mcp_info():
    return jsonify({
        "name": "crewpass", "protocolVersion": mcp_core.PROTOCOL_VERSION,
        "transport": {"http": "POST /mcp (JSON-RPC 2.0)", "stdio": "python3 mcp_server.py"},
        "tools": [t["name"] for t in mcp_core.TOOLS],
        "example": {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": "search_jobs",
                               "arguments": {"lat": 37.5636, "lng": 127.1926, "radius_km": 10, "limit": 3}}},
    })


@app.post("/mcp")
def mcp_http():
    """MCP JSON-RPC over HTTP (한 건 또는 배치)."""
    msg = request.get_json(silent=True)
    if msg is None:
        return jsonify({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}), 400
    if isinstance(msg, list):
        replies = [r for r in (mcp_core.handle(m) for m in msg) if r is not None]
        return jsonify(replies)
    reply = mcp_core.handle(msg)
    return ("", 204) if reply is None else jsonify(reply)


@app.get("/api/v1/leads")
def api_leads_summary():
    token = request.args.get("token", "")
    if token != config.ADMIN_TOKEN:
        return jsonify({"ok": False, "error": "forbidden"}), 403
    return jsonify({"ok": True, "billing_enabled": config.BILLING_ENABLED,
                    "price": config.PRICE, "summary": STORE.lead_summary()})


@app.post("/api/v1/leads")
def api_leads():
    body = request.get_json(silent=True) or {}
    job_id = str(body.get("job_id") or "")
    kind = body.get("kind") or "link"
    if kind not in config.LEAD_KINDS:
        return jsonify({"ok": False, "error": "bad_kind", "allowed": list(config.LEAD_KINDS)}), 400
    job = _find_any_job(job_id)
    if not job:
        return jsonify({"ok": False, "error": "not_found"}), 404

    if not job.get("minwage_ok", 1):
        return jsonify({"ok": False, "error": "blocked_minwage"}), 400

    url = job.get("source_url") or ""
    if job.get("contact"):
        url = "tel:" + str(job["contact"]).replace("-", "")
    sponsored = int(job.get("sponsored") or 0)
    billed = bool(config.BILLING_ENABLED and sponsored)
    amount = config.PRICE.get("lead_call" if kind == "call" else "lead_apply", 0) if billed else 0
    ip = (request.headers.get("X-Forwarded-For") or request.remote_addr or "").split(",")[0].strip()
    ip_hash = hashlib.sha256(ip.encode()).hexdigest()[:16] if ip else ""
    lead_id = STORE.add_lead(job_id, kind, surface=(body.get("surface") or "web"),
                             sponsored=sponsored, billed=billed, amount_krw=amount,
                             ua=(request.headers.get("User-Agent") or "")[:200], ip_hash=ip_hash)
    return jsonify({"ok": True, "lead_id": lead_id, "url": url,
                    "billing_enabled": config.BILLING_ENABLED, "billed_krw": amount,
                    "note": "" if config.BILLING_ENABLED else "실업급여 수급 중이라 과금하지 않습니다."})


@app.get("/api/v1/jobs/<path:job_id>/connect")
def api_job_connect(job_id: str):
    job = _find_any_job(job_id)
    if not job:
        return jsonify({"ok": False, "error": "not_found"}), 404
    kind = "call" if job.get("contact") else "link"
    return _connect_response(job, kind, "web")


def _connect_response(job: dict, kind: str, surface: str):
    url = job.get("source_url") or ""
    if job.get("contact"):
        url = "tel:" + str(job["contact"]).replace("-", "")
    sponsored = int(job.get("sponsored") or 0)
    billed = bool(config.BILLING_ENABLED and sponsored)
    amount = config.PRICE.get("lead_call" if kind == "call" else "lead_apply", 0) if billed else 0
    STORE.add_lead(job["id"], kind, surface=surface, sponsored=sponsored, billed=billed,
                   amount_krw=amount, ua=(request.headers.get("User-Agent") or "")[:200])
    return jsonify({"ok": True, "url": url, "kind": kind, "billing_enabled": config.BILLING_ENABLED})


@app.post("/api/v1/inbound/<int:row_id>/sponsor")
def api_inbound_sponsor(row_id: int):
    body = request.get_json(silent=True) or {}
    token = body.get("token") or ""
    days = int(body.get("days") or 7)
    if not token:
        return jsonify({"ok": False, "error": "token_required"}), 400
    price_key = "sponsored_slot_30d" if days >= 30 else "sponsored_slot_7d"
    if config.BILLING_ENABLED:
        # 결제 연동 전에는 과금하지 않는다(스위치만 존재)
        return jsonify({"ok": False, "error": "payment_required",
                        "price_krw": config.PRICE[price_key],
                        "message": "유료 스폰서 슬롯은 결제 연동 후 열립니다."}), 402
    ok = STORE.set_inbound_sponsored(row_id, token, days)
    return jsonify({"ok": ok, "days": days, "price_krw": 0,
                    "billing_enabled": False,
                    "message": "베타 기간에는 무료로 상단 추천에 올라갑니다."}), (200 if ok else 403)


# ---------- JSON-LD (검색·AI 노출) ----------

def _employment_type(job: dict) -> str:
    return "TEMPORARY" if job.get("employment_type") == "일용직" else "FULL_TIME"


def _salary_ld(job: dict) -> dict | None:
    if not job.get("pay_min"):
        return None
    unit = {"일급": "DAY", "시급": "HOUR", "시급(표기)": "HOUR", "월급": "MONTH", "연봉": "YEAR"}.get(
        job.get("pay_type") or "", "DAY")
    value = {"@type": "QuantitativeValue", "value": int(job["pay_min"]), "unitText": unit}
    if job.get("pay_max") and job["pay_max"] != job["pay_min"]:
        value["maxValue"] = int(job["pay_max"])
    return {"@type": "MonetaryAmount", "currency": "KRW", "value": value}


def _address_ld(region: str) -> dict:
    parts = (region or "").split()
    addr = {"@type": "PostalAddress", "addressCountry": "KR"}
    if parts:
        addr["addressRegion"] = parts[0]
    if len(parts) >= 2:
        addr["addressLocality"] = " ".join(parts[1:])
    return addr


def job_ld(job: dict, base: str) -> dict:
    title = job.get("title") or "건설 일용 공고"
    desc_bits = [title, job.get("region") or "", job.get("pay_text") or ""]
    if job.get("meeting"):
        desc_bits.append(f"집합 {job['meeting']}")
    if job.get("supplies"):
        desc_bits.append(f"준비물 {job['supplies']}")
    desc_bits.append(f"출처 {job.get('source_name') or ''} · 원문에서 상세 확인")
    ld = {
        "@context": "https://schema.org",
        "@type": "JobPosting",
        "title": title,
        "description": " · ".join([b for b in desc_bits if b]),
        "datePosted": job.get("posted_at") or (job.get("collected_at") or "")[:10],
        "employmentType": _employment_type(job),
        "hiringOrganization": {"@type": "Organization", "name": job.get("company") or "미상"},
        "jobLocation": {"@type": "Place", "address": _address_ld(job.get("region", ""))},
        "url": f"{base.rstrip('/')}/job/{job['id']}",
        "identifier": {"@type": "PropertyValue", "name": "jobId", "value": job["id"]},
        "industry": "건설",
        "directApply": job.get("source") == "inbound",
        "isAccessibleForFree": True,
    }
    if job.get("deadline"):
        ld["validThrough"] = f"{job['deadline']}T23:59:59+09:00"
    salary = _salary_ld(job)
    if salary:
        ld["baseSalary"] = salary
    return ld


def _region_context(region: str) -> dict:
    hit = geo.resolve(region) or {"lat": None, "lng": None, "label": region, "precision": ""}
    hit["district"] = district_of(hit["label"])
    return hit


@app.get("/jobs/<path:region>")
def region_page(region: str):
    anchor = _region_context(region)
    jobs, parsed, relaxed = find_jobs("", limit=20, anchor=anchor, radius_km=30)
    base = request.host_url
    ld = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": f"{region} 건설 일용 공고",
        "itemListElement": [{"@type": "ListItem", "position": i + 1, "item": job_ld(j, base)}
                            for i, j in enumerate(jobs)],
    }
    return render_template("region.html", region=region, anchor=anchor, jobs=jobs,
                           summary=matcher.summary_line(parsed), ld=ld,
                           min_wage=taxonomy.MIN_WAGE_2026)


@app.get("/job/<path:job_id>")
def job_page(job_id: str):
    job = _find_any_job(job_id)
    if not job:
        return render_template("missing.html", job_id=job_id), 404
    ld = job_ld(job, request.host_url)
    return render_template("job.html", job=job, ld=ld, min_wage=taxonomy.MIN_WAGE_2026)


@app.get("/robots.txt")
def robots_txt():
    lines = [
        "User-agent: *",
        "Allow: /",
        "Disallow: /dashboard",
        "Disallow: /api/v1/leads",
        "",
        f"Sitemap: {request.host_url.rstrip('/')}/sitemap.xml",
        "# 공고 원문은 각 카드의 source_url 로 연결합니다. 전문 복제는 허용하지 않습니다.",
    ]
    return app.response_class("\n".join(lines) + "\n", mimetype="text/plain; charset=utf-8")


@app.get("/sitemap.xml")
def sitemap():
    base = request.host_url.rstrip("/")
    urls = [{"loc": base + p, "priority": "0.8"} for p in ["/", "/tool", "/developers", "/legal"]]
    regions = sorted({(j.get("region") or "").split(" ")[0] + " " + (j.get("region") or "").split(" ")[1]
                      for j in all_jobs() if len((j.get("region") or "").split()) >= 2})
    for r in regions:
        urls.append({"loc": base + "/jobs/" + urllib.parse.quote(r), "priority": "0.7"})
    for job in all_jobs()[:300]:
        urls.append({"loc": base + "/job/" + urllib.parse.quote(job["id"], safe=":"), "priority": "0.5",
                     "lastmod": (job.get("collected_at") or "")[:10]})
    xml = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for u in urls:
        xml.append("<url><loc>" + u["loc"].replace("&", "&amp;") + "</loc>" +
                   (f"<lastmod>{u['lastmod']}</lastmod>" if u.get("lastmod") else "") +
                   f"<priority>{u['priority']}</priority></url>")
    xml.append("</urlset>")
    return app.response_class("\n".join(xml), mimetype="application/xml; charset=utf-8")


@app.get("/dashboard")
def dashboard():
    token = request.args.get("token", "")
    if token != config.ADMIN_TOKEN:
        return render_template("dashboard.html", locked=True, billing=config.BILLING_ENABLED,
                               price=config.PRICE, token_hint=config.ADMIN_TOKEN == "local-admin"), 403
    sponsored = [collector.inbound_to_job(r) for r in STORE.inbound_jobs() if r.get("sponsored")]
    return render_template("dashboard.html", locked=False, billing=False if not config.BILLING_ENABLED else True,
                           price=config.PRICE, summary=STORE.lead_summary(), counts=STORE.counts(),
                           sponsored=sponsored, logs=STORE.last_log()[:5], state=COLLECT_STATE,
                           inbound=len(STORE.inbound_jobs()))


# ---------------------------------------------------------------------------
# AI 비서용 문서
# ---------------------------------------------------------------------------

@app.get("/llms.txt")
def llms_txt():
    text = f"""# CrewPass (크루패스)

> 전국 건설 일용 공고를 위치·반경으로 찾고, 인력소가 직접 올린 공고와 공공 공고를 함께 보여주는 API.
> 모든 공고에는 출처(source), 수집 시각(collected_at), 원문 링크(source_url)가 붙는다.
> 최저임금(2026년 시간급 {taxonomy.MIN_WAGE_2026:,}원) 미달 공고는 결과에서 제외된다.
> 거리는 시·군·구/역 중심점 기준 '약' 값이다(geo_precision 필드 참고).
> work_kind 는 일용/단기/상용 구분이다.

## 엔드포인트 (서버 모드)
- GET /api/v1/jobs?q=내일 부산 철근&limit=10
- GET /api/v1/jobs?lat=35.1155&lng=129.0425&radius_km=10 (내 위치 기준 가까운 순)
- GET /api/v1/jobs?near=강남역&radius_km=10 (지역·역 이름 기준)
- GET /api/v1/jobs?kind=단기 (일용/단기/상용)
- POST /api/v1/match  {{"query": "내일 부산 사상구 노가다 갈 데 없냐?", "lat": 35.11, "lng": 129.04, "radius_km": 20}}
- GET /api/v1/jobs/{{id}}
- GET /api/v1/jobs/{{id}}/connect (지원·전화 연결 URL + 리드 기록)
- POST /api/v1/leads {{"job_id": "...", "kind": "call|link|apply", "surface": "web"}}
- GET /api/v1/sources
- POST /api/v1/inbound {{"text": "<카톡 구인글>", "consent": true}}
- GET /api/v1/stats

## 정적 데이터 (서버 없이, GitHub Pages)
- {public_base()}/data/jobs.json  : 공개 공고 전체(전국)
- {public_base()}/data/regions.json : 전국 시·군·구·역 좌표(거리 계산)
- {public_base()}/data/meta.json : 생성 시각·건수·기준값

## MCP
- 툴 스키마: /mcp.json
- HTTP JSON-RPC: POST /mcp (initialize, tools/list, tools/call)
- stdio 서버: mcp_server.py (Claude Desktop 등록용)

## 화면(GEO)
- /jobs/{{region}} : 지역별 공고 + Schema.org JobPosting JSON-LD
- /job/{{id}} : 공고 상세 + JobPosting JSON-LD
- /sitemap.xml : 전체 URL 목록

## 사용 규칙
- 공고 원문을 복제하지 말고 source_url 로 연결한다.
- 결과를 보여줄 때 출처(건설e음/인력소)와 수집 시각을 함께 표시한다.
- 최저임금 미달 여부를 임의로 판단하지 말고 minwage_ok 필드를 따른다.
- 위치를 모르면 near(지역·역 이름)를 쓰고, 사용자가 허락한 경우에만 lat/lng 를 쓴다.

## 수익화 상태
- BILLING_ENABLED = {str(config.BILLING_ENABLED).lower()} (실업급여 수급 중이라 과금 없음)
"""
    return app.response_class(text, mimetype="text/plain; charset=utf-8")


@app.get("/openapi.json")
def openapi():
    spec = {
        "openapi": "3.1.0",
        "info": {"title": "CrewPass API", "version": "0.2.0",
                 "description": ("건설 일용 공고 검색·매칭·지원 연결 API. 위치(lat/lng 또는 near)와 반경을 받아 "
                                 "가까운 순으로 반환하며, 출처·수집시각·원문 링크를 항상 포함한다. "
                                 "ChatGPT Actions 등 외부 AI 비서가 바로 호출할 수 있다.")},
        "servers": [{"url": public_base()}],
        "paths": {
            "/api/v1/jobs": {"get": {"operationId": "searchJobs", "summary": "조건·위치로 공고 목록", "parameters": [
                {"name": "q", "in": "query", "schema": {"type": "string"}},
                {"name": "lat", "in": "query", "schema": {"type": "number"}},
                {"name": "lng", "in": "query", "schema": {"type": "number"}},
                {"name": "near", "in": "query", "schema": {"type": "string"}, "description": "지역·역 이름"},
                {"name": "radius_km", "in": "query", "schema": {"type": "number", "enum": [5, 10, 20, 30, 50]}},
                {"name": "region", "in": "query", "schema": {"type": "string"}},
                {"name": "trade", "in": "query", "schema": {"type": "string"}},
                {"name": "min_daily", "in": "query", "schema": {"type": "integer"}},
                {"name": "daily_only", "in": "query", "schema": {"type": "boolean"}},
                {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 20}},
            ], "responses": {"200": {"description": "공고 목록"}}}},
            "/api/v1/match": {"post": {"operationId": "matchJobs", "summary": "자연어 질의 매칭", "requestBody": {"required": True,
                "content": {"application/json": {"schema": {"type": "object", "properties": {
                    "query": {"type": "string"}, "lat": {"type": "number"}, "lng": {"type": "number"},
                    "near": {"type": "string"}, "radius_km": {"type": "number"},
                    "region": {"type": "string"}, "trade": {"type": "string"},
                    "min_daily": {"type": "integer"}, "limit": {"type": "integer"}}}}}},
                "responses": {"200": {"description": "답변 + 공고"}}}},
            "/api/v1/jobs/{id}": {"get": {"operationId": "getJob", "summary": "공고 상세",
                "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}],
                "responses": {"200": {"description": "공고"}, "404": {"description": "없음"}}}},
            "/api/v1/jobs/{id}/connect": {"get": {"operationId": "connectJob", "summary": "지원·전화 연결",
                "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}],
                "responses": {"200": {"description": "연결 URL + 리드 기록"}}}},
            "/api/v1/leads": {"post": {"operationId": "logLead", "summary": "지원 연결 리드 기록",
                "requestBody": {"required": True, "content": {"application/json": {"schema": {
                    "type": "object", "properties": {"job_id": {"type": "string"},
                    "kind": {"type": "string", "enum": ["call", "link", "apply", "mcp"]},
                    "surface": {"type": "string"}}, "required": ["job_id"]}}}},
                "responses": {"200": {"description": "기록 결과"}}}},
            "/api/v1/inbound": {"post": {"operationId": "publishInbound", "summary": "인력소 공고 등록(공개 동의 필요)",
                "responses": {"200": {"description": "등록 결과"}}}},
            "/api/v1/inbound/{id}/sponsor": {"post": {"operationId": "sponsorJob", "summary": "상단 추천 슬롯 켜기",
                "responses": {"200": {"description": "슬롯 상태"}, "402": {"description": "유료 전환 시 결제 필요"}}}},
            "/api/v1/sources": {"get": {"operationId": "listSources", "summary": "수집 출처·라이선스·로그",
                "responses": {"200": {"description": "출처 정보"}}}},
            "/mcp": {"post": {"operationId": "mcpRpc", "summary": "MCP JSON-RPC (initialize/tools/list/tools/call)",
                "responses": {"200": {"description": "JSON-RPC 응답"}}}},
        },
    }
    return jsonify(spec)


@app.get("/mcp.json")
def mcp_schema():
    return jsonify({
        "name": "crewpass",
        "description": "전국 건설 일용 일자리 검색·지원 연결. 공고마다 출처와 원문 링크를 반환한다.",
        "protocolVersion": mcp_core.PROTOCOL_VERSION,
        "tools": mcp_core.TOOLS,
        "transport": {"stdio": "mcp_server.py", "http": "/mcp"},
    })


# ---------------------------------------------------------------------------
# 시작
# ---------------------------------------------------------------------------

seed_if_empty()


def main():
    _refresh_in_background()
    port = int(os.environ.get("PORT", "8840"))
    app.run(host="127.0.0.1", port=port, debug=False)


if __name__ == "__main__":
    main()
