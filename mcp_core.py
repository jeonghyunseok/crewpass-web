"""MCP(JSON-RPC 2.0) 공통 구현.

- stdio 서버(mcp_server.py)와 HTTP 엔드포인트(/mcp)가 같은 코드를 쓴다.
- 프로토콜: 2024-11-05 (initialize / notifications/initialized / tools/list / tools/call)
- 툴: search_jobs, get_job, list_sources, connect_job
"""

from __future__ import annotations

import json

import collector
import config
import geo
import matcher
import taxonomy

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "crewpass", "version": "0.2.0"}

TOOLS = [
    {
        "name": "search_jobs",
        "description": "전국 건설 일용 공고를 위치·반경·공종·최저일당으로 찾는다. 각 공고에 출처와 원문 링크가 붙는다.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "예: 내일 하남 철근 일당 18만"},
                "lat": {"type": "number", "description": "위도 (있으면 거리순)"},
                "lng": {"type": "number", "description": "경도"},
                "near": {"type": "string", "description": "지역·역 이름 (예: 미사역, 강남역, 하남)"},
                "radius_km": {"type": "number", "description": "반경 km (5/10/20/30)"},
                "region": {"type": "string"},
                "trade": {"type": "string"},
                "min_daily": {"type": "integer"},
                "limit": {"type": "integer", "default": 5},
            },
            "required": [],
        },
    },
    {
        "name": "get_job",
        "description": "공고 하나의 상세(출처·수집시각·원문 링크 포함).",
        "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
    },
    {
        "name": "list_sources",
        "description": "수집 출처와 라이선스, 마지막 수집 시각, 최저임금 기준.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "connect_job",
        "description": "공고에 지원·전화 연결한다. 연결 URL을 돌려주고 리드 이벤트를 기록한다.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "kind": {"type": "string", "enum": ["call", "link", "apply"]}},
            "required": ["id"],
        },
    },
]


def _store() -> collector.Store:
    return collector.Store()


def _all_jobs() -> list[dict]:
    store = _store()
    jobs = store.all_jobs()
    jobs.extend(collector.inbound_to_job(row) for row in store.inbound_jobs())
    return jobs


def _find_job(job_id: str) -> dict | None:
    store = _store()
    job = store.get_job(job_id)
    if job:
        return job
    for row in store.inbound_jobs():
        if f"inbound:{row['id']}" == job_id:
            return collector.inbound_to_job(row)
    return None


def _public(job: dict) -> dict:
    keep = ["id", "source", "source_name", "source_url", "title", "company", "region", "trade",
            "employment_type", "pay_type", "pay_text", "deadline", "posted_at", "collected_at",
            "contact", "distance_km", "distance_label", "same_area", "why", "sponsored"]
    out = {k: job.get(k) for k in keep if k in job}
    out["trade_label"] = taxonomy.trade_label(job.get("trade", ""))
    return out


def _anchor(args: dict) -> tuple[dict | None, float | None]:
    lat, lng = args.get("lat"), args.get("lng")
    try:
        lat = float(lat) if lat is not None else None
        lng = float(lng) if lng is not None else None
    except (TypeError, ValueError):
        lat = lng = None
    near = (args.get("near") or "").strip()
    radius = args.get("radius_km")
    try:
        radius = float(radius) if radius is not None else None
    except (TypeError, ValueError):
        radius = None
    if lat is not None and lng is not None:
        hit = geo.nearest_place(lat, lng)
        anchor = {"lat": lat, "lng": lng, "label": f"내 위치({hit['label']} 인근)", "kind": "gps",
                  "district": hit.get("district") or hit.get("label", "")}
    elif near:
        anchor = geo.resolve(near)
        if anchor:
            tokens = anchor["label"].split()
            if len(tokens) >= 2 and tokens[1].endswith(("시", "군", "구")):
                anchor["district"] = " ".join(tokens[:2])
            else:
                place = geo.nearest_place(anchor["lat"], anchor["lng"])
                anchor["district"] = place.get("district") or ""
    else:
        anchor = None
    if anchor and radius is None:
        radius = 20.0
    return anchor, radius


def call_tool(name: str, args: dict) -> dict:
    """툴 실행 → MCP content 배열."""
    if name == "search_jobs":
        query = (args.get("query") or "").strip()
        parsed = matcher.parse_query(query)
        anchor, radius = _anchor(args)
        if args.get("region"):
            parsed["region_city"] = taxonomy.CITY_ALIASES.get(args["region"], args["region"])
        if args.get("trade"):
            parsed["trade"] = args["trade"]
        if args.get("min_daily"):
            try:
                parsed["min_daily"] = int(args["min_daily"])
            except (TypeError, ValueError):
                pass
        limit = min(int(args.get("limit") or 5), 20)
        jobs = matcher.search(_all_jobs(), parsed, limit=limit, anchor=anchor, radius_km=radius)
        payload = {
            "count": len(jobs),
            "anchor": anchor,
            "radius_km": radius,
            "summary": matcher.summary_line(parsed),
            "jobs": [_public(j) for j in jobs],
        }
        return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                "structuredContent": payload}

    if name == "get_job":
        job = _find_job(str(args.get("id") or ""))
        if not job:
            return {"isError": True, "content": [{"type": "text", "text": "공고를 찾지 못했어요."}]}
        payload = _public(job)
        return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                "structuredContent": payload}

    if name == "list_sources":
        store = _store()
        payload = {
            "sources": list(collector.SOURCES.values()),
            "counts": store.counts(),
            "logs": store.last_log()[:3],
            "min_wage_2026": taxonomy.MIN_WAGE_2026,
            "billing_enabled": config.BILLING_ENABLED,
        }
        return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                "structuredContent": payload}

    if name == "connect_job":
        job = _find_job(str(args.get("id") or ""))
        if not job:
            return {"isError": True, "content": [{"type": "text", "text": "공고를 찾지 못했어요."}]}
        kind = args.get("kind") or ("call" if job.get("contact") else "link")
        if kind not in config.LEAD_KINDS:
            kind = "link"
        url = job.get("source_url") or ""
        if job.get("contact"):
            url = "tel:" + str(job["contact"]).replace("-", "")
        sponsored = int(job.get("sponsored") or 0)
        billed = bool(config.BILLING_ENABLED and sponsored)
        amount = config.PRICE.get("lead_call" if kind == "call" else "lead_apply", 0) if billed else 0
        _store().add_lead(job["id"], kind, surface="mcp", sponsored=sponsored, billed=billed,
                          amount_krw=amount, ua="mcp")
        payload = {"ok": True, "url": url, "kind": kind, "job_id": job["id"],
                   "billing_enabled": config.BILLING_ENABLED, "billed_krw": amount,
                   "note": "실업급여 수급 중에는 과금하지 않습니다." if not config.BILLING_ENABLED else ""}
        return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                "structuredContent": payload}

    return {"isError": True, "content": [{"type": "text", "text": f"알 수 없는 툴: {name}"}]}


def handle(msg: dict) -> dict | None:
    """JSON-RPC 한 건 처리. notification이면 None."""
    method = msg.get("method")
    msg_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "initialize":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
            "instructions": ("크루패스는 전국 건설 일용 공고를 위치·반경으로 찾아준다. "
                             "결과를 보여줄 때 공고의 source_name, collected_at, source_url 을 함께 표시하고, "
                             "원문을 복제하지 말고 링크로 연결한다. 최저임금 미달 공고는 이미 제외되어 있다."),
        }}
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        result = call_tool(name, args)
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}
    if method == "resources/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"resources": []}}
    if method == "prompts/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"prompts": []}}

    return {"jsonrpc": "2.0", "id": msg_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"}}
