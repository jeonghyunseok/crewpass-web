"""자연어 질의 → 조건 → 순위.

"내 근처 노가다 자리 없냐?", "부산 사상구 철근 일당 18만" 같은 한 줄을
지역·공종·일당·날짜 조건으로 바꾸고, 공고를 '왜 이걸 골랐는지'와 함께 정렬한다.
외부 AI 없이 규칙으로만 동작해서 인터넷이 느리거나 키가 없어도 같은 결과가 나온다.

전국 서비스이므로 특정 동네(하남)를 우선하지 않는다.
기준점(내 위치·지역·역)이 있으면 거리순, 없으면 일용직·최근 등록·일당 순이다.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

import geo
import taxonomy
import tool_engine

WEEKDAY_KO = ["월", "화", "수", "목", "금", "토", "일"]


def _today(today: date | None = None) -> date:
    return today or taxonomy.today_kst()


def parse_query(q: str, today: date | None = None) -> dict:
    today = _today(today)
    text = (q or "").strip()
    lowered = text.replace(" ", "")

    region_key = ""
    region_city = ""
    region_kind = ""
    hit = geo.match_region(text)
    if hit:
        region_city = hit["name"]
        region_key = hit.get("alias") or region_city
        region_kind = hit.get("kind", "")
    else:
        for alias in sorted(taxonomy.CITY_ALIASES, key=len, reverse=True):
            if alias in lowered:
                region_key = alias
                region_city = taxonomy.CITY_ALIASES[alias]
                region_kind = "alias"
                break

    trade = ""
    for kw, key in taxonomy.TRADE_KEYWORDS:
        if kw in lowered:
            trade = key
            break

    min_daily = None
    m = re.search(r"(\d{1,3}(?:\.\d)?)\s*만", lowered)
    if m:
        min_daily = int(float(m.group(1)) * 10_000)
    else:
        m = re.search(r"일당\s*(\d{5,7})", lowered)
        if m:
            min_daily = int(m.group(1))

    when = ""
    work_date = ""
    if "오늘" in lowered:
        when, work_date = "오늘", today.isoformat()
    elif "내일" in lowered:
        when, work_date = "내일", (today + timedelta(days=1)).isoformat()
    elif "모레" in lowered:
        when, work_date = "모레", (today + timedelta(days=2)).isoformat()
    elif "이번주" in lowered or "주말" in lowered:
        when = "이번 주"

    daily_only = any(w in lowered for w in ["노가다", "일당", "일용", "하루", "당일", "출역"])
    kind = ""
    if any(w in lowered for w in ["단기", "기간제", "한달", "몇일", "일수"]):
        kind = "단기"
    elif daily_only:
        kind = "일용"
    safety_free = any(w in lowered for w in ["교육없", "교육 없", "초보", "자격없", "무자격"])
    wants_near = any(w in lowered for w in ["가까", "근처", "집앞", "차로", "반경", "내주변"])

    radius_km = None
    rm = re.search(r"반경\s*(\d{1,3})\s*(?:km|킬로)", lowered)
    if rm:
        radius_km = float(rm.group(1))
    else:
        rm = re.search(r"(\d{1,3})\s*(?:km|킬로)\s*(?:이내|안|내)", lowered)
        if rm:
            radius_km = float(rm.group(1))

    return {
        "query": text,
        "region_key": region_key,
        "region_city": region_city,
        "region_kind": region_kind,
        "trade": trade,
        "min_daily": min_daily,
        "when": when,
        "work_date": work_date,
        "daily_only": daily_only,
        "kind": kind,
        "safety_free": safety_free,
        "wants_near": wants_near,
        "radius_km": radius_km,
    }


def _daily_amount(job: dict) -> int | None:
    """일당 환산. 일급은 그대로, 시급은 8시간, 월급은 209시간 환산 후 8시간."""
    pay_type = job.get("pay_type") or ""
    low = job.get("pay_min") or 0
    if not low:
        return None
    if pay_type == "일급":
        return int(low)
    if pay_type.startswith("시급"):
        return int(low) * 8
    if pay_type == "월급":
        return int(round(low / taxonomy.MONTHLY_HOURS * 8))
    return None


def _deadline_ok(job: dict, today: date) -> bool:
    d = job.get("deadline") or ""
    if not d:
        return True
    try:
        return datetime.strptime(d, "%Y-%m-%d").date() >= today
    except ValueError:
        return True


def _fresh(job: dict, today: date) -> bool:
    p = job.get("posted_at") or ""
    try:
        return (today - datetime.strptime(p, "%Y-%m-%d").date()).days <= 3
    except ValueError:
        return False


def search(jobs: list[dict], parsed: dict, limit: int = 20, today: date | None = None,
           anchor: dict | None = None, radius_km: float | None = None) -> list[dict]:
    """anchor({lat,lng,label})가 있으면 거리 계산·반경 필터 후 가까운 순으로 정렬한다."""
    today = _today(today)
    radius = radius_km or parsed.get("radius_km")
    wanted_kind = parsed.get("kind") or ""
    results = []
    for job in jobs:
        if not job.get("minwage_ok", 1):
            continue  # 직업안정법 제25조: 최저임금 미달 구인정보는 노출하지 않는다
        if not _deadline_ok(job, today):
            continue

        if parsed.get("region_city"):
            if not geo.region_matches(job.get("region") or "", parsed["region_city"]):
                continue

        if parsed.get("trade") and job.get("trade") != parsed["trade"]:
            if parsed["trade"] not in (job.get("title") or ""):
                continue

        daily = _daily_amount(job)
        if parsed.get("min_daily"):
            if daily is None or daily < parsed["min_daily"]:
                continue

        if parsed.get("daily_only") and job.get("employment_type") not in ("일용직", "미표기"):
            continue

        kind = job.get("work_kind") or taxonomy.work_kind(
            job.get("title", ""), job.get("employment_type", ""), job.get("pay_type", ""))
        if wanted_kind and kind != wanted_kind:
            continue

        distance = None
        same_area = False
        district = (anchor or {}).get("district") or ""
        if anchor:
            if district and (job.get("region") or "").startswith(district):
                same_area = True
                distance = 0.0  # 같은 시·군·구 안 — 중심점끼리 비교하지 않는다
            else:
                if job.get("lat") is None or job.get("lng") is None:
                    continue  # 반경 검색에서는 좌표 없는 공고를 뺀다(정확성)
                distance = geo.haversine(anchor["lat"], anchor["lng"], job["lat"], job["lng"])
                if radius and distance > radius:
                    continue

        score = 50.0
        why = []
        if parsed.get("trade") and job.get("trade") == parsed["trade"]:
            score += 22
            why.append(f"{taxonomy.trade_label(parsed['trade'])} 공종")
        if kind == "일용":
            score += 18
            if not parsed.get("daily_only"):
                why.append("일용직")
        elif kind == "단기":
            score += 6
        # 현장직 우선: '공장 생산·제조'보다 '공사·현장·공구'를 위로
        title = job.get("title") or ""
        if any(h in title for h in taxonomy.CONSTRUCTION_HINTS) or "현장" in title:
            score += 8
        elif any(w in title for w in ("생산", "제조", "공장", "포장", "조립")):
            score -= 6
        if job.get("source") == "inbound":
            score += 10
            why.append("인력소 직접 등록")
        if _fresh(job, today):
            score += 6
            why.append("최근 등록")
        if daily:
            score += min(8.0, daily / 30_000)
            why.append(f"일당 {daily:,}원")
        if job.get("contact"):
            score += 2
        if job.get("lat") is not None:
            score += 2
        until = job.get("sponsored_until") or ""
        if job.get("sponsored") and (not until or until >= today.isoformat()):
            score += 25
            why.insert(0, "추천 슬롯")
        if same_area:
            score += 40
        elif distance is not None:
            if distance <= 2:
                score += 34
            elif distance <= 5:
                score += 26
            elif distance <= 10:
                score += 18
            elif distance <= 20:
                score += 10
            else:
                score += 2

        enriched = dict(job)
        enriched["work_kind"] = kind
        enriched["score"] = round(score, 1)
        enriched["daily_amount"] = daily
        if daily:
            tax = tool_engine.daily_tax(daily)
            enriched["net_daily"] = tax["net"]
            enriched["tax_daily"] = tax["total_tax"]
        enriched["distance_km"] = round(distance, 1) if distance is not None else None
        enriched["distance_label"] = (f"같은 {district.split()[-1]}" if same_area
                                      else geo.distance_label(distance) if distance is not None else "")
        enriched["same_area"] = same_area
        # 화면에는 3개까지만 (배지·급여와 겹치는 설명은 뒤로)
        enriched["why"] = [w for w in why if not w.startswith("일당")][:3]
        results.append(enriched)

    if anchor:
        results.sort(key=lambda j: (j.get("distance_km") if j.get("distance_km") is not None else 9e9,
                                    -j["score"]))
    else:
        results.sort(key=lambda j: (-j["score"], j.get("region_group", 3), -(j.get("daily_amount") or 0)))
    return results[:limit]


def summary_line(parsed: dict) -> str:
    parts = []
    if parsed.get("region_key"):
        parts.append(f"지역 {parsed['region_key']}")
    if parsed.get("trade"):
        parts.append(f"공종 {taxonomy.trade_label(parsed['trade'])}")
    if parsed.get("min_daily"):
        parts.append(f"일당 {parsed['min_daily']:,}원 이상")
    if parsed.get("when"):
        parts.append(parsed["when"])
    if parsed.get("kind"):
        parts.append(f"{parsed['kind']}만")
    return " · ".join(parts) if parts else "조건 없이 가까운 공고"
