"""전국 행정구역·역 중심좌표 데이터 생성 (한 번만 실행).

- 시·군·구 중심점: 통계청 SGIS 행정구역 경계 기반 중심점
  (cubensys/Korea_District, 2017 기초자치단체 중심점 CSV, WGS84)
- 역 좌표: OpenStreetMap Nominatim (© OpenStreetMap contributors, ODbL 1.0)
  Nominatim 이용 정책에 따라 1.1초 간격, 결과는 캐시에 저장해 다시 부르지 않는다.

실행: python3 scripts/build_regions.py
결과: data/regions.json
"""

from __future__ import annotations

import csv
import io
import json
import os
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
CACHE = os.path.join(DATA, "stations_cache.json")
DISTRICTS_URL = (
    "https://raw.githubusercontent.com/cubensys/Korea_District/master/"
    "2_%EB%8C%80%ED%95%9C%EB%AF%BC%EA%B5%AD_%EA%B8%B0%EC%B4%88%EC%9E%90%EC%B9%98%EB%8B%A8%EC%B2%B4/"
    "%EB%8C%80%ED%95%9C%EB%AF%BC%EA%B5%AD_%EA%B8%B0%EC%B4%88%EC%9E%90%EC%B9%98%EB%8B%A8%EC%B2%B4_%EC%A4%91%EC%8B%AC%EC%A0%90_2017.csv"
)
UA = "CrewPassMVP/0.1 (local prototype; contact jhs92043@gmail.com)"

SIDO = {
    "11": "서울", "26": "부산", "27": "대구", "28": "인천", "29": "광주", "30": "대전",
    "31": "울산", "36": "세종", "41": "경기", "42": "강원", "43": "충북", "44": "충남",
    "45": "전북", "46": "전남", "47": "경북", "48": "경남", "50": "제주",
}

STATIONS = [
    "서울역", "강남역", "잠실역", "사당역", "신도림역", "영등포역", "왕십리역", "청량리역",
    "노원역", "홍대입구역", "여의도역", "김포공항역", "구로디지털단지역", "건대입구역",
    "미사역", "하남시청역", "판교역", "성남역", "수원역", "안양역", "부천역", "일산역",
    "의정부역", "평택역", "광명역", "구리역", "남양주역", "이매역", "정자역", "기흥역",
    "동탄역", "송내역", "분당선 죽전역", "인천역", "부평역", "부산역", "서면역", "센텀시티역",
    "사상역", "동대구역", "대구역", "대전역", "광주송정역", "울산역", "전주역", "청주역",
    "원주역", "강릉역", "천안역", "세종시청",
]

# 지오코딩이 비거나 잘못 잡힌 역은 직접 좌표를 넣는다(검증: 인접 시·구 중심 3km 이내).
MANUAL_STATIONS = {
    "대구역": (35.8761, 128.5960),
    "사당역": (37.4766, 126.9816),
    "영등포역": (37.5155, 126.9075),
    "홍대입구역": (37.5573, 126.9245),
    "여의도역": (37.5219, 126.9245),
    "송내역": (37.4876, 126.7534),
}

# 한글 검색이 비는 역은 영문/정식 명칭으로 한 번 더 (2초 간격)
ALT_QUERIES = {
    "부산역": "Busan Station",
    "대구역": "Daegu Station",
    "인천역": "Incheon Station",
    "광주송정역": "Gwangju Songjeong Station",
    "송내역": "Songnae Station",
    "남양주역": "Donong Station",
    "분당선 죽전역": "Jukjeon Station",
}


def load_districts() -> list[dict]:
    req = urllib.request.Request(DISTRICTS_URL, headers={"User-Agent": UA})
    raw = urllib.request.urlopen(req, timeout=30).read().decode("euc-kr")
    rows = list(csv.DictReader(io.StringIO(raw)))
    out = []
    for r in rows:
        code = r["SIG_CD"]
        sido = SIDO.get(code[:2], "")
        kor = r["SIG_KOR_NM"].strip()
        if not kor:
            continue
        out.append({
            "code": code,
            "sido": sido,
            "name": f"{sido} {kor}".strip(),   # 경기 성남시 분당구
            "short": kor,                       # 성남시 분당구
            "lat": round(float(r["Y"]), 5),
            "lng": round(float(r["X"]), 5),
        })
    return out


def load_station_cache() -> dict:
    if os.path.exists(CACHE):
        with open(CACHE, encoding="utf-8") as f:
            return json.load(f)
    return {}


def geocode_station(name: str) -> dict | None:
    q = urllib.parse.urlencode({"q": name + " 대한민국", "format": "json", "limit": 3, "countrycodes": "kr"})
    req = urllib.request.Request(f"https://nominatim.openstreetmap.org/search?{q}",
                                 headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            items = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        print("  fail", name, exc)
        return None
    if not items:
        return None
    items.sort(key=lambda it: 0 if it.get("class") in ("railway", "public_transport", "amenity") else 1)
    best = items[0]
    return {
        "name": name,
        "lat": round(float(best["lat"]), 5),
        "lng": round(float(best["lon"]), 5),
        "display": best.get("display_name", "")[:80],
        "source": "OpenStreetMap Nominatim (ODbL 1.0)",
    }


def main() -> None:
    os.makedirs(DATA, exist_ok=True)
    print("1) 시·군·구 중심점 내려받기")
    districts = load_districts()
    print("   ", len(districts), "개")

    # 시 단위(구 합산) 중심점
    cities: dict[str, dict] = {}
    for d in districts:
        short = d["short"]
        city_name = short.split(" ")[0]          # 성남시 / 하남시 / 종로구
        if not (city_name.endswith("시") or city_name.endswith("군")):
            continue
        key = f"{d['sido']} {city_name}"
        agg = cities.setdefault(key, {"sido": d["sido"], "name": key, "short": city_name,
                                      "lat_sum": 0.0, "lng_sum": 0.0, "n": 0})
        agg["lat_sum"] += d["lat"]
        agg["lng_sum"] += d["lng"]
        agg["n"] += 1
    city_list = [{"sido": c["sido"], "name": c["name"], "short": c["short"],
                  "lat": round(c["lat_sum"] / c["n"], 5), "lng": round(c["lng_sum"] / c["n"], 5)}
                 for c in cities.values()]

    print("2) 역 좌표 (캐시 우선, 없으면 Nominatim 1.1초 간격)")
    cache = load_station_cache()
    stations = []
    for i, name in enumerate(STATIONS, 1):
        if name in cache:
            stations.append(cache[name])
            continue
        item = geocode_station(name)
        if not item and name in ALT_QUERIES:
            time.sleep(1.0)
            item = geocode_station(ALT_QUERIES[name])
            if item:
                item["name"] = name
        if item:
            cache[name] = item
            stations.append(item)
            print(f"   ok  {name} {item['lat']},{item['lng']}")
        else:
            print(f"   skip {name}")
        time.sleep(2.0)
    have = {s["name"] for s in stations}
    for name, (lat, lng) in MANUAL_STATIONS.items():
        if name not in have:
            stations.append({"name": name, "lat": lat, "lng": lng,
                             "display": "수동 확인 좌표", "source": "manual"})
    # 잘못 잡힌 좌표는 수동값으로 교체
    for s_item in stations:
        if s_item["name"] in MANUAL_STATIONS:
            lat, lng = MANUAL_STATIONS[s_item["name"]]
            s_item.update({"lat": lat, "lng": lng, "source": "manual"})
    stations.sort(key=lambda x: x["name"])

    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=1)

    regions = {
        "source": {
            "districts": "통계청 SGIS 기초자치단체 중심점(2017) — cubensys/Korea_District CSV",
            "stations": "OpenStreetMap Nominatim, © OpenStreetMap contributors, ODbL 1.0",
            "note": "좌표는 시·군·구/역 중심점이다. 공고의 정확한 현장 주소가 아니므로 거리는 '약' 값으로 표시한다.",
        },
        "districts": districts,
        "cities": city_list,
        "stations": stations,
    }
    with open(os.path.join(DATA, "regions.json"), "w", encoding="utf-8") as f:
        json.dump(regions, f, ensure_ascii=False, indent=1)
    print("saved data/regions.json:", len(districts), "districts,", len(city_list), "cities,", len(stations), "stations")


if __name__ == "__main__":
    main()
