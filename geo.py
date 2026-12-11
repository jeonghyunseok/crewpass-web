"""전국 위치 해석·거리 계산.

- 시·군·구/시/역 이름을 좌표로 바꾸고(resolve), 두 점 사이 거리를 하버사인으로 계산한다.
- 좌표 출처: data/regions.json (통계청 SGIS 중심점 + OpenStreetMap Nominatim 역 좌표)
- 공고의 좌표는 시·군·구 중심점이다. 정확한 현장 주소가 아니므로 거리는 '약' 값으로만 쓴다.
"""

from __future__ import annotations

import json
import math
import os
import re

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(BASE_DIR, "data", "regions.json")
EARTH_RADIUS_KM = 6371.0088

_cache: dict | None = None

# 시·군·구 이름만으로 부족한 동네 이름 → 시·군·구
NEIGHBORHOODS = {
    "미사": "경기 하남시", "감일": "경기 하남시", "덕풍": "경기 하남시", "신장": "경기 하남시",
    "풍산": "경기 하남시", "망월": "경기 하남시", "초이": "경기 하남시",
    "위례": "경기 하남시", "판교": "경기 성남시 분당구", "정자": "경기 성남시 분당구",
    "서현": "경기 성남시 분당구", "야탑": "경기 성남시 분당구", "분당": "경기 성남시 분당구",
    "별내": "경기 남양주시", "다산": "경기 남양주시", "화도": "경기 남양주시",
    "잠실": "서울 송파구", "문정": "서울 송파구", "가락": "서울 송파구",
    "천호": "서울 강동구", "길동": "서울 강동구", "고덕": "서울 강동구",
}


def load() -> dict:
    global _cache
    if _cache is None:
        try:
            with open(PATH, encoding="utf-8") as f:
                _cache = json.load(f)
        except (OSError, json.JSONDecodeError):
            _cache = {"districts": [], "cities": [], "stations": []}
    return _cache


def haversine(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """두 좌표 사이 직선거리(km)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def resolve(text: str) -> dict | None:
    """'하남', '경기 성남시 분당구', '강남역', '미사' → {lat, lng, label, kind, precision}."""
    if not text:
        return None
    q = _norm(text)
    data = load()

    # 1) 역
    for st in data.get("stations", []):
        name = _norm(st["name"])
        if name and (name in q or name.replace("역", "") in q and q.endswith("역")):
            return {"lat": st["lat"], "lng": st["lng"], "label": st["name"], "kind": "station",
                    "precision": "역 위치"}
    # 2) 시·군·구 전체 이름 (full name 먼저 — '중구'처럼 겹치는 이름 때문에)
    for d in data.get("districts", []):
        if _norm(d["name"]) in q:
            return {"lat": d["lat"], "lng": d["lng"], "label": d["name"], "kind": "district",
                    "precision": "시·군·구 중심"}
    for d in data.get("districts", []):
        short = _norm(d["short"])
        if len(short) >= 3 and short in q:
            return {"lat": d["lat"], "lng": d["lng"], "label": d["name"], "kind": "district",
                    "precision": "시·군·구 중심"}
    # 2.2) 띄어쓰기 무시한 시+구 조합 (안산 단원구 → 경기 안산시단원구)
    qc = _norm(text)
    for d in data.get("districts", []):
        short = _norm(d["short"])
        m = re.match(r"^(.*?[시군])(.+[구군])$", short)
        variants = set()
        if m:
            variants.add(m.group(1).rstrip("시군") + m.group(2))
            variants.add(m.group(2))
        for v in variants:
            if len(v) >= 3 and v in qc:
                return {"lat": d["lat"], "lng": d["lng"], "label": d["name"], "kind": "district",
                        "precision": "시·군·구 중심"}

    # 2.5) 시·군·구의 구/시 이름 조각 (성남 분당 → 성남시 분당구)
    for d in data.get("districts", []):
        parts = d["short"].split()
        if len(parts) < 2:
            continue
        for part in parts[:-1]:
            bare = _norm(part).rstrip("시군")
            if len(bare) >= 2 and bare in q and _norm(parts[-1]).replace("구", "") in q:
                return {"lat": d["lat"], "lng": d["lng"], "label": d["name"], "kind": "district",
                        "precision": "시·군·구 중심"}

    # 3) 시 단위
    for c in sorted(data.get("cities", []), key=lambda x: -len(x["short"])):
        short = _norm(c["short"])
        bare = short.rstrip("시군")
        if short and (short in q or (len(bare) >= 2 and bare in q)):
            return {"lat": c["lat"], "lng": c["lng"], "label": c["name"], "kind": "city",
                    "precision": "시 중심"}
    # 3.5) 붙어 있는 시+구 이름 (경기 안산시상록구 등)
    for d in data.get("districts", []):
        short = _norm(d["short"])
        if len(short) >= 4 and short in q:
            return {"lat": d["lat"], "lng": d["lng"], "label": d["name"], "kind": "district",
                    "precision": "시·군·구 중심"}

    # 4) 구 이름만 (강남, 종로 …)
    for d in data.get("districts", []):
        parts = d["short"].split()
        if len(parts) >= 2:
            gu = _norm(parts[-1])
            bare = gu.rstrip("구")
            if (len(gu) >= 3 and gu in q) or (len(bare) >= 2 and bare in q):
                return {"lat": d["lat"], "lng": d["lng"], "label": d["name"], "kind": "district",
                        "precision": "시·군·구 중심"}
    # 4.5) 단일 이름 구 (강남구 → 강남), 중복 없는 경우만
    singles: dict[str, list[dict]] = {}
    for d in data.get("districts", []):
        parts = d["short"].split()
        if len(parts) == 1 and parts[0].endswith("구") and len(parts[0]) >= 3:
            singles.setdefault(parts[0][:-1], []).append(d)
    for bare, items in singles.items():
        if bare in q and len(items) == 1:
            d = items[0]
            return {"lat": d["lat"], "lng": d["lng"], "label": d["name"], "kind": "district",
                    "precision": "시·군·구 중심"}

    # 5) 동네 이름 (같은 이름의 역이 있으면 역 좌표를 쓴다)
    for hood, region in NEIGHBORHOODS.items():
        if hood in q:
            for st in data.get("stations", []):
                if _norm(st["name"]).replace("역", "") == hood:
                    return {"lat": st["lat"], "lng": st["lng"], "label": f"{region} {hood}",
                            "kind": "neighborhood", "precision": f"{st['name']} 인근"}
            hit = resolve(region)
            if hit:
                hit["label"] = f"{region} {hood}".strip()
                hit["kind"] = "neighborhood"
                hit["precision"] = "시·군·구 중심"
                return hit
    # 6) 시·도
    for sido in ["서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종",
                 "경기", "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주"]:
        if q.startswith(sido) or f"{sido}." in q:
            points = [d for d in data.get("districts", []) if d["sido"] == sido]
            if points:
                lat = sum(p["lat"] for p in points) / len(points)
                lng = sum(p["lng"] for p in points) / len(points)
                return {"lat": round(lat, 5), "lng": round(lng, 5), "label": sido, "kind": "sido",
                        "precision": "시·도 중심"}
    return None


SIDO_LIST = ["서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종",
             "경기", "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주"]

SIDO_FULL = {
    "서울": "서울특별시", "부산": "부산광역시", "대구": "대구광역시", "인천": "인천광역시",
    "광주": "광주광역시", "대전": "대전광역시", "울산": "울산광역시", "세종": "세종특별자치시",
    "경기": "경기도", "강원": "강원특별자치도", "충북": "충청북도", "충남": "충청남도",
    "전북": "전북특별자치도", "전남": "전라남도", "경북": "경상북도", "경남": "경상남도",
    "제주": "제주특별자치도",
}


def match_region(text: str) -> dict | None:
    """전국 아무 지역 표현에서 기준 지역을 찾는다.

    '내일 부산 사상구 노가다' → {'name': '부산 사상구', 'alias': '사상구', 'kind': 'district'}
    '수원 형틀'            → {'name': '경기 수원시', 'alias': '수원', 'kind': 'city'}
    '미사역'                → {'name': '경기 하남시', 'alias': '미사', 'kind': 'neighborhood'}
    가장 길게 일치하는 이름을 쓴다(성남시 분당구 > 성남시 > 성남).
    """
    if not text:
        return None
    q = _norm(text)
    data = load()
    # 같은 이름이 광역시/경기 시에 겹치는 경우: '경기'가 없으면 광역시로 본다.
    if "광주" in q and "경기" not in q and "광주시" not in q:
        return {"name": "광주", "alias": "광주", "kind": "sido"}
    best: tuple[int, dict] | None = None

    def offer(alias: str, name: str, kind: str, detail: str = "") -> None:
        nonlocal best
        a = _norm(alias)
        if len(a) < 2 or a not in q:
            return
        cand = (len(a), {"name": name, "alias": detail or alias, "kind": kind})
        if best is None or cand[0] > best[0]:
            best = cand

    # 동네 이름 (미사·감일·별내 …)
    for hood, region in NEIGHBORHOODS.items():
        offer(hood, region, "neighborhood", hood)
    # 역 이름 (부산역·강남역 …) — '역'까지 써야 역으로 본다('부산'은 시·도)
    for st in data.get("stations", []):
        base = st["name"].replace("역", "")
        mapped = NEIGHBORHOODS.get(base)
        name = mapped or nearest_place(st["lat"], st["lng"]).get("district") or nearest(st["lat"], st["lng"]).get("label")
        offer(st["name"], name or st["name"], "station", base)
    # 시·군·구 (구 이름만 써도 잡히게)
    for d in data.get("districts", []):
        short = d["short"]
        offer(short, d["name"], "district", short.split()[-1])
        parts = short.split()
        if len(parts) >= 2:
            offer(parts[-1], d["name"], "district", parts[-1])
        else:
            # '안산시상록구'처럼 띄어쓰기 없이 붙은 이름도 시/구로 나눠 본다
            m = re.match(r"^(.*?[시군])(.+[구군])$", short)
            if m:
                city, gu = m.group(1), m.group(2)
                offer(city, d["name"], "district", gu)
                offer(gu, d["name"], "district", gu)
                bare = city.rstrip("시군")
                if len(bare) >= 2:
                    offer(bare, d["name"], "district", gu)
    # 시 단위 (수원·성남·창원 …) — '수원시'와 '수원' 둘 다
    for c in data.get("cities", []):
        offer(c["short"], c["name"], "city", c["short"].replace("시", ""))
        if c["short"].endswith("시"):
            offer(c["short"][:-1], c["name"], "city", c["short"][:-1])
    # 시·도
    for sido in SIDO_LIST:
        offer(sido, sido, "sido", sido)
        offer(SIDO_FULL[sido], sido, "sido", sido)
    return best[1] if best else None


def region_matches(job_region: str, wanted: str) -> bool:
    """공고의 근무지 문자열이 찾는 지역에 속하는지.

    '경기 성남시 분당구' ⊂ '경기 성남시', '부산 사상구' ⊂ '부산' 처럼
    한쪽이 다른 쪽으로 시작하면 같은 지역권으로 본다.
    """
    a, b = _norm(job_region), _norm(wanted)
    if not b:
        return True
    if not a:
        return False
    if a.startswith(b) or b.startswith(a):
        return True
    # 2026 통합 표기('전남광주')처럼 지역명이 중간에 붙은 경우도 같은 권역으로 본다.
    return len(b) >= 2 and b in a


def sido_of(region: str) -> str:
    """'경기 안산시 단원구' → '경기'. 매칭 실패 시 빈 문자열."""
    head = (region or "").split()[0] if (region or "").split() else ""
    for sido in SIDO_LIST:
        if head.startswith(sido):
            return sido
    return ""


def nearest(lat: float, lng: float) -> dict:
    """좌표 → 가장 가까운 시·군·구."""
    data = load()
    best, best_d = None, 1e9
    for d in data.get("districts", []):
        dist = haversine(lat, lng, d["lat"], d["lng"])
        if dist < best_d:
            best, best_d = d, dist
    if not best:
        return {"label": "알 수 없음", "distance_km": None}
    return {"label": best["name"], "distance_km": round(best_d, 1)}


def nearest_place(lat: float, lng: float) -> dict:
    """좌표 → 사람이 이해하는 위치. 가까운 역(3km 이내)이 있으면 그 동네 이름을 쓴다."""
    data = load()
    best_st, best_d = None, 3.0
    for st in data.get("stations", []):
        d = haversine(lat, lng, st["lat"], st["lng"])
        if d < best_d:
            best_st, best_d = st, d
    if best_st:
        hood = best_st["name"].replace("역", "")
        mapped = NEIGHBORHOODS.get(hood)
        district = mapped or nearest(lat, lng).get("label", "")
        label = f"{mapped} {hood}" if mapped else best_st["name"]
        return {"label": label or best_st["name"], "district": district, "distance_km": round(best_d, 2),
                "basis": "station"}
    near = nearest(lat, lng)
    return {"label": near["label"], "district": near["label"], "distance_km": near["distance_km"],
            "basis": "district"}


def job_coords(work_area: str) -> dict | None:
    """공고 근무지 문자열 → 좌표. '경기 하남시 미사동' 같은 상세 주소도 시·군·구로 해석."""
    hit = resolve(work_area)
    if hit:
        return hit
    # 시·구까지 잘라서 재시도
    tokens = (work_area or "").split()
    for n in (3, 2, 1):
        if len(tokens) >= n:
            hit = resolve(" ".join(tokens[:n]))
            if hit:
                return hit
    return None


def distance_label(km: float | None) -> str:
    if km is None:
        return ""
    if km < 1:
        return f"{km * 1000:.0f}m"
    if km < 10:
        return f"{km:.1f}km"
    return f"{km:.0f}km"


def bounding_box(lat: float, lng: float, radius_km: float) -> tuple[float, float, float, float]:
    """SQL 1차 필터용 경계 상자."""
    dlat = radius_km / 111.0
    dlng = radius_km / (111.0 * max(0.2, math.cos(math.radians(lat))))
    return lat - dlat, lat + dlat, lng - dlng, lng + dlng
