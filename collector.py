"""CrewPass 수집기.

원칙 (PLAN.md 「합법 수집 기준」과 같은 내용)
1. 로그인·유료·비공개 영역은 건드리지 않는다. 공개된 목록 페이지만 읽는다.
2. robots.txt 를 먼저 확인한다. 금지 경로면 수집하지 않는다. (건설e음: robots.txt 404 → 전체 공개)
3. 원문 전문을 복제하지 않는다. 제목·회사·지역·급여·마감일 같은 사실 정보만 요약하고
   항상 원문 링크와 출처, 수집 시각을 함께 보여준다.
4. 요청은 1.5초 간격, 목록은 30분 캐시. 같은 자료를 반복해서 긁지 않는다.
5. 사람이 확인할 수 있게 수집 로그를 남긴다.

소스
- eum   : 건설근로자공제회 건설e음 '일자리정보' (공개 목록, 로그인 불필요) — 전국 17개 시·도
- inbound: 인력소 소장·반장이 /tool 에서 직접 등록하고 '공개 게시'에 동의한 공고 (자체 데이터)
- sample: 최초 수집 실패 시 쓰는 실제 수집 스냅샷(건설e음)

고용24(워크넷) 오픈API 어댑터는 상업적 이용금지(공공저작물 제4유형)라서 2026-12-12 제거했다.
수집 코드·키·캐시를 두지 않으므로 약관·저작권 리스크가 없다.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
import urllib.robotparser
from datetime import datetime, timedelta, timezone

import requests

import geo
import taxonomy

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
CACHE_DIR = os.path.join(DATA_DIR, "cache")
DB_PATH = os.environ.get("CREWPASS_DB", os.path.join(DATA_DIR, "crewpass.db"))
KST = timezone(timedelta(hours=9))

USER_AGENT = "CrewPassBot/0.1 (job-info summary; +https://crewpass.local/about)"
EUM_LIST_URL = "https://eum.cw.or.kr/web/job/WEBJOB100M00"
EUM_API_URL = "https://eum.cw.or.kr/api/selectLhldyInfoUntySrch"
EUM_ROBOTS = "https://eum.cw.or.kr/robots.txt"
SIDO_LIST = ["서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종",
             "경기", "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주"]
DEFAULT_AREAS: list[str] = []          # 빈 목록 = 전국 수집
CACHE_TTL_SECONDS = 30 * 60
REQUEST_DELAY = 1.5                    # 요청 간격(초). 사이트 부하를 주지 않는다.
PAGE_SIZE = 100                        # 목록 1페이지 최대 건수
DAILY_PAGES = 6                        # 전국 일용직 페이지 수(최대 600건)
GENERAL_PAGES = 2                      # 전국 최신 일반(상용·단기) 페이지 수
EUM_DAILY_CODE = "D"                   # 고용형태 코드: D=일용직, C=상용직
# 운영자가 지정한 관심 생활권 — 트랙1·2에서 빠져도 매번 1페이지씩 확인한다.
SEED_AREAS = [a.strip() for a in os.environ.get("CREWPASS_SEED_AREAS", "경기 하남시").split(",") if a.strip()]

SOURCES = {
    "eum": {
        "id": "eum",
        "name": "건설e음 · 건설근로자공제회",
        "short": "건설e음",
        "url": EUM_LIST_URL,
        "kind": "공개 일자리정보(요약)",
        "license": "공공기관 공개 목록 · 제목/지역/급여 사실정보 요약 + 원문 링크",
        "legal": "robots.txt 없음(404). 로그인 없이 공개된 목록만 전국 일용직 우선 + 최신 일반공고 일부를 30분 캐시·1.5초 간격으로 수집. 전문 복제 없음.",
        "commercial": "가능(사실정보 요약·출처 표시 기준). 정식 출시 전 공제회 협의 권장",
        "scope": "전국 17개 시·도",
    },
    "inbound": {
        "id": "inbound",
        "name": "크루패스 인력소 등록",
        "short": "인력소",
        "url": "/tool",
        "kind": "자체 등록(동의 기반)",
        "license": "등록자가 공개 게시에 동의한 정보",
        "legal": "등록 시 공개 동의 체크. 등록자가 언제든 내릴 수 있음.",
        "commercial": "가능(자체 데이터)",
    },
    "sample": {
        "id": "sample",
        "name": "건설e음 수집 스냅샷(2026-12-12)",
        "short": "스냅샷",
        "url": EUM_LIST_URL,
        "kind": "실제 수집 스냅샷",
        "license": "건설e음 공개 목록 요약",
        "legal": "네트워크가 막혔을 때 쓰는 실제 수집본. 화면에 스냅샷임을 표시.",
        "commercial": "가능",
    },
}


def now_kst() -> datetime:
    return datetime.now(KST)


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S+09:00")


# ---------------------------------------------------------------------------
# robots.txt
# ---------------------------------------------------------------------------

def robots_allows(url: str, user_agent: str = USER_AGENT) -> tuple[bool, str]:
    """robots.txt 를 확인한다. 파일이 없으면(404) 제한 없음으로 본다."""
    parts = url.split("/")
    root = "/".join(parts[:3])
    rp = urllib.robotparser.RobotFileParser()
    try:
        resp = requests.get(root + "/robots.txt", timeout=8, headers={"User-Agent": user_agent})
        if resp.status_code in (404, 410):
            return True, "robots.txt 없음(404) — 제한 없음"
        if resp.status_code != 200:
            return True, f"robots.txt 확인 불가({resp.status_code}) — 기본 허용"
        rp.parse(resp.text.splitlines())
        allowed = rp.can_fetch(user_agent, url)
        return allowed, "robots.txt 허용" if allowed else "robots.txt 금지 경로"
    except requests.RequestException as exc:  # 네트워크 문제는 '허용'으로 단정하지 않는다
        return False, f"robots.txt 조회 실패({exc.__class__.__name__}) — 수집 보류"


# ---------------------------------------------------------------------------
# 정규화
# ---------------------------------------------------------------------------

def _deadline_iso(yyyymmdd: str) -> str:
    if not yyyymmdd or len(str(yyyymmdd)) != 8:
        return ""
    s = str(yyyymmdd)
    return f"{s[:4]}-{s[4:6]}-{s[6:]}"


def normalize_eum(item: dict, collected_at: str, source_id: str = "eum") -> dict:
    """건설e음 목록 1건 → 공통 공고 구조."""
    title = (item.get("rcrutTtl") or "").strip()
    company = (item.get("coNm") or "").strip()
    area = (item.get("workArea") or "").strip()
    group_rank, group_label = taxonomy.region_group(area)
    trade = taxonomy.detect_trade(f"{title} {company}")
    pay = taxonomy.normalize_pay(
        item.get("wagesAmtSeCd", ""), item.get("wagesAmtSeCdNm", ""), item.get("wagesAmtCn", "")
    )
    emp_type = item.get("rcrutCtrtSeCdNm") or ""
    job_id = f"{source_id}:{item.get('joCertNo')}"
    spot = geo.job_coords(area)
    if not spot:
        spot = geo.job_coords(f"{item.get('workArea1', '')} {item.get('workArea2', '')}")
    tags = []
    if "기초안전" in title or "안전교육" in title:
        tags.append("기초안전교육")
    if re.search(r"경력\s*무관|신입", title):
        tags.append("경력무관")
    if "급구" in title or "구인" in title:
        tags.append("모집중")
    return {
        "id": job_id,
        "source": source_id,
        "source_name": SOURCES[source_id]["name"],
        "source_url": item.get("rcrutInfoUrlAddr") or SOURCES[source_id]["url"],
        "title": title or "제목 없음",
        "company": company or "-",
        "region": area or "지역 미표기",
        "region_group": group_rank,
        "region_label": group_label,
        "trade": trade,
        "employment_type": emp_type or "미표기",
        "work_kind": taxonomy.work_kind(title, emp_type, pay["type"]),
        "sido": geo.sido_of(area),
        "pay_type": pay["type"],
        "pay_min": pay["min"],
        "pay_max": pay["max"],
        "pay_text": pay["text"],
        "hourly_equiv": pay["hourly_equiv"],
        "minwage_ok": 1 if taxonomy.minwage_ok(pay["hourly_equiv"]) else 0,
        "posted_at": _deadline_iso(item.get("frstRegYmd", "")),
        "deadline": _deadline_iso(item.get("rcptDdlnYmd", "")),
        "collected_at": collected_at,
        "description": "",
        "contact": "",
        "tags": tags,
        "raw_ref": item.get("joCertNo", ""),
        "lat": spot["lat"] if spot else None,
        "lng": spot["lng"] if spot else None,
        "geo_label": spot["label"] if spot else "",
        "geo_precision": spot["precision"] if spot else "",
    }


# ---------------------------------------------------------------------------
# 수집원
# ---------------------------------------------------------------------------

class CrewEumSource:
    """건설e음 공개 일자리 목록 — 전국 17개 시·도.

    브라우저가 페이지를 열 때 쓰는 공개 JSON 엔드포인트를 같은 방식(세션 쿠키 + Referer)으로 호출한다.
    로그인·권한 우회는 하지 않는다.

    두 트랙으로 긁는다.
      1) 일용직 전국  : 고용형태=일용직(D) 필터로 전국 일용 공고를 끝까지(최대 DAILY_PAGES)
      2) 최신 일반공고: 필터 없이 최신 등록순 전국 GENERAL_PAGES 페이지(단기·현장직 맥락)
    합계 요청은 최대 8회(DAILY 6 + GENERAL 2)라 사이트 부하가 작다.

    areas를 직접 주면(예: 테스트) 그 지역만 검색하는 예전 방식으로 동작한다.
    """

    def __init__(self, areas: list[str] | None = None, per_area: int = 50,
                 daily_pages: int = DAILY_PAGES, general_pages: int = GENERAL_PAGES):
        self.areas = areas or []
        self.per_area = per_area
        self.daily_pages = max(1, daily_pages)
        self.general_pages = max(0, general_pages)
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT.replace("+https://crewpass.local/about", "+contact:jhs92043@gmail.com"),
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json;charset=UTF-8",
            "Referer": EUM_LIST_URL,
            "Origin": "https://eum.cw.or.kr",
        })

    def _payload(self, page: int, days: int = 30, area: str = "", daily_only: bool = False,
                 record_count: int = PAGE_SIZE) -> dict:
        today = now_kst().date()
        payload = {
            "workAreaList": area,
            "orderBy": "FRST_REG_YMD",
            "searchWord": area,
            "searchObj": {},
            "periodFrom": (today - timedelta(days=days)).strftime("%Y%m%d"),
            "periodTo": today.strftime("%Y%m%d"),
            "dateFlag": "1month" if days <= 31 else "custom",
            "pageNo": page,
            "recordCount": record_count,
            "isCondition": "N",
        }
        if daily_only:
            payload["rcrutCtrtSeCd"] = EUM_DAILY_CODE
        return payload

    def _page(self, payload: dict) -> tuple[list[dict], int]:
        resp = self.session.post(EUM_API_URL, json=payload, timeout=30)
        resp.raise_for_status()
        data = resp.json().get("_data_", {}) or {}
        items = data.get("csUxJoJbhntJobInfoUntyInqOutBVOList", []) or []
        total = int(data.get("totalRecordCount") or 0)
        return items, total

    def fetch(self) -> tuple[list[dict], dict]:
        allowed, why = robots_allows(EUM_LIST_URL)
        if not allowed:
            return [], {"ok": False, "reason": why}

        self.session.get(EUM_LIST_URL, timeout=25)
        collected_at = iso(now_kst())
        jobs: list[dict] = []
        seen: set[str] = set()
        errors: list[str] = []
        requests_made = 0
        tracks: dict[str, dict] = {}

        def take(items: list[dict]) -> int:
            added = 0
            for item in items:
                key = item.get("joCertNo")
                if not key or key in seen:
                    continue
                seen.add(key)
                jobs.append(normalize_eum(item, collected_at))
                added += 1
            return added

        if self.areas:  # 지정 지역 모드(수동·테스트)
            for area in self.areas:
                try:
                    items, total = self._page(self._payload(1, area=area, record_count=self.per_area))
                    take(items)
                    tracks[area] = {"total": total, "got": len(items)}
                except (requests.RequestException, ValueError) as exc:
                    errors.append(f"{area}: {exc.__class__.__name__}")
                requests_made += 1
                time.sleep(REQUEST_DELAY)
            meta_areas = self.areas
        else:
            # 트랙 1 — 전국 일용직
            daily_got, daily_total = 0, 0
            for page in range(1, self.daily_pages + 1):
                try:
                    items, total = self._page(self._payload(page, daily_only=True))
                    daily_total = total
                    daily_got += take(items)
                    requests_made += 1
                    if len(items) < PAGE_SIZE:
                        break
                except (requests.RequestException, ValueError) as exc:
                    errors.append(f"daily p{page}: {exc.__class__.__name__}")
                    requests_made += 1
                    break
                time.sleep(REQUEST_DELAY)
            tracks["daily"] = {"available": daily_total, "collected": daily_got,
                              "pages": min(self.daily_pages, max(1, (daily_total + PAGE_SIZE - 1) // PAGE_SIZE))}

            # 트랙 2 — 최신 일반공고(상용·단기 맥락)
            general_got, general_total = 0, 0
            for page in range(1, self.general_pages + 1):
                try:
                    items, total = self._page(self._payload(page))
                    general_total = total
                    general_got += take(items)
                    requests_made += 1
                except (requests.RequestException, ValueError) as exc:
                    errors.append(f"general p{page}: {exc.__class__.__name__}")
                    requests_made += 1
                    break
                time.sleep(REQUEST_DELAY)
            tracks["general"] = {"available": general_total, "collected": general_got,
                                "pages": self.general_pages}

            # 트랙 2.5 — 관심 생활권(기본: 경기 하남시)은 매번 1페이지 확인
            seed_got: dict[str, int] = {}
            for area in SEED_AREAS:
                try:
                    items, _total = self._page(self._payload(1, area=area, record_count=self.per_area))
                    seed_got[area] = take(items)
                    requests_made += 1
                except (requests.RequestException, ValueError) as exc:
                    errors.append(f"seed {area}: {exc.__class__.__name__}")
                    requests_made += 1
                time.sleep(REQUEST_DELAY)
            if seed_got:
                tracks["seed"] = seed_got

            # 트랙 3 — 위 두 트랙에 한 건도 없는 시·도는 그 지역만 1페이지 보강(전국 17곳 노출 보장)
            seen_sido = {j.get("sido") for j in jobs}
            topup: dict[str, int] = {}
            for sido in SIDO_LIST:
                if sido in seen_sido:
                    continue
                try:
                    items, _total = self._page(self._payload(1, area=sido, daily_only=True,
                                                             record_count=self.per_area))
                    if not items:  # 그 지역에 일용 공고가 없으면 일반 현장직으로 보강
                        items, _total = self._page(self._payload(1, area=sido,
                                                                 record_count=self.per_area))
                        requests_made += 1
                        time.sleep(REQUEST_DELAY)
                    topup[sido] = take(items)
                    requests_made += 1
                except (requests.RequestException, ValueError) as exc:
                    errors.append(f"topup {sido}: {exc.__class__.__name__}")
                    requests_made += 1
                time.sleep(REQUEST_DELAY)
            if topup:
                tracks["topup"] = topup
            meta_areas = SIDO_LIST

        sido_counts: dict[str, int] = {}
        daily_count = 0
        for job in jobs:
            sido_counts[job.get("sido") or "미상"] = sido_counts.get(job.get("sido") or "미상", 0) + 1
            if job.get("employment_type") == "일용직":
                daily_count += 1

        meta = {
            "ok": bool(jobs),
            "source": "eum",
            "scope": "전국" if not self.areas else "지정 지역",
            "collected_at": collected_at,
            "areas": meta_areas,
            "requests": requests_made,
            "robots": why,
            "tracks": tracks,
            "daily": daily_count,
            "sido_counts": sido_counts,
            "errors": errors,
        }
        return jobs, meta


# ---------------------------------------------------------------------------
# 스냅샷 / 캐시
# ---------------------------------------------------------------------------

def load_snapshot(path: str | None = None) -> tuple[list[dict], dict]:
    """네트워크가 막혔을 때 쓰는 실제 수집 스냅샷."""
    if not path:
        candidates = sorted(f for f in os.listdir(DATA_DIR) if f.startswith("snapshot_") and f.endswith(".json"))
        path = os.path.join(DATA_DIR, candidates[-1]) if candidates else ""
    if not path or not os.path.exists(path):
        return [], {"ok": False, "reason": "스냅샷 없음"}
    with open(path, encoding="utf-8") as f:
        snap = json.load(f)
    collected_at = snap.get("collected_at", "")
    jobs = []
    for item in snap.get("items", []):
        if item.get("joCertNo"):
            jobs.append(normalize_eum(item, collected_at, source_id="sample"))
        elif item.get("title"):
            job = dict(item)
            job["id"] = f"sample:{job.get('raw_ref') or abs(hash(job.get('title', ''))) % 10 ** 12}"
            job["source"] = "sample"
            job["source_name"] = SOURCES["sample"]["name"]
            job["collected_at"] = job.get("collected_at") or collected_at
            jobs.append(job)
    return jobs, {
        "ok": bool(jobs),
        "source": "sample",
        "collected_at": snap.get("collected_at"),
        "snapshot": os.path.basename(path),
        "note": "실제 수집 스냅샷(건설e음 공개 목록)",
    }


def cache_path(day: str | None = None) -> str:
    os.makedirs(CACHE_DIR, exist_ok=True)
    return os.path.join(CACHE_DIR, f"eum_{day or now_kst().strftime('%Y%m%d')}.json")


def read_cache(max_age_seconds: int = CACHE_TTL_SECONDS) -> dict | None:
    path = cache_path()
    if not os.path.exists(path):
        return None
    if time.time() - os.path.getmtime(path) > max_age_seconds:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def write_cache(jobs: list[dict], meta: dict) -> None:
    try:
        with open(cache_path(), "w", encoding="utf-8") as f:
            json.dump({"meta": meta, "jobs": jobs}, f, ensure_ascii=False)
    except OSError:
        pass


def write_snapshot(jobs: list[dict], meta: dict) -> str | None:
    """전국 수집본을 스냅샷으로 남긴다(네트워크가 막힌 환경·정적 빌드의 폴백)."""
    if not jobs:
        return None
    path = os.path.join(DATA_DIR, f"snapshot_{now_kst().strftime('%Y%m%d')}.json")
    slim = []
    for job in jobs:
        item = dict(job)
        item.pop("score", None)
        slim.append(item)
    payload = {
        "source": "건설e음 공개 일자리정보(요약)",
        "source_url": EUM_LIST_URL,
        "collected_at": meta.get("collected_at") or iso(now_kst()),
        "scope": meta.get("scope", "전국"),
        "total": len(slim),
        "daily": meta.get("daily"),
        "tracks": meta.get("tracks"),
        "items": slim,
    }
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        return path
    except OSError:
        return None


# ---------------------------------------------------------------------------
# 저장소
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    source TEXT, source_name TEXT, source_url TEXT,
    title TEXT, company TEXT, region TEXT, region_group INTEGER, region_label TEXT,
    trade TEXT, employment_type TEXT, work_kind TEXT, sido TEXT,
    pay_type TEXT, pay_min INTEGER, pay_max INTEGER, pay_text TEXT, hourly_equiv INTEGER,
    minwage_ok INTEGER, posted_at TEXT, deadline TEXT, collected_at TEXT,
    description TEXT, contact TEXT, tags TEXT, raw_ref TEXT,
    lat REAL, lng REAL, geo_label TEXT, geo_precision TEXT,
    sponsored INTEGER DEFAULT 0, sponsored_until TEXT
);
CREATE INDEX IF NOT EXISTS idx_jobs_source ON jobs(source);
CREATE INDEX IF NOT EXISTS idx_jobs_region ON jobs(region);
CREATE TABLE IF NOT EXISTS inbound (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    token TEXT NOT NULL,
    title TEXT, region TEXT, trade TEXT, work_date TEXT, headcount INTEGER,
    pay INTEGER, pay_type TEXT, contact TEXT, payload TEXT,
    published INTEGER DEFAULT 1,
    withdrawn INTEGER DEFAULT 0,
    sponsored INTEGER DEFAULT 0,
    sponsored_until TEXT
);
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    job_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    surface TEXT,
    sponsored INTEGER DEFAULT 0,
    billed INTEGER DEFAULT 0,
    amount_krw INTEGER DEFAULT 0,
    ua TEXT,
    ip_hash TEXT
);
CREATE INDEX IF NOT EXISTS idx_leads_job ON leads(job_id);
CREATE TABLE IF NOT EXISTS collect_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ran_at TEXT, source TEXT, ok INTEGER, count INTEGER, detail TEXT
);
"""


class Store:
    def __init__(self, path: str = DB_PATH):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.path = path
        self.lock = threading.Lock()
        with self._conn() as c:
            c.executescript(SCHEMA)
            self._migrate(c)

    @staticmethod
    def _migrate(conn) -> None:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(jobs)")}
        icols = {row[1] for row in conn.execute("PRAGMA table_info(inbound)")}
        for name, ddl in {
            "sponsored": "ALTER TABLE inbound ADD COLUMN sponsored INTEGER DEFAULT 0",
            "sponsored_until": "ALTER TABLE inbound ADD COLUMN sponsored_until TEXT",
        }.items():
            if name not in icols:
                conn.execute(ddl)
        for name, ddl in {
            "lat": "ALTER TABLE jobs ADD COLUMN lat REAL",
            "lng": "ALTER TABLE jobs ADD COLUMN lng REAL",
            "geo_label": "ALTER TABLE jobs ADD COLUMN geo_label TEXT",
            "geo_precision": "ALTER TABLE jobs ADD COLUMN geo_precision TEXT",
            "sponsored": "ALTER TABLE jobs ADD COLUMN sponsored INTEGER DEFAULT 0",
            "sponsored_until": "ALTER TABLE jobs ADD COLUMN sponsored_until TEXT",
            "work_kind": "ALTER TABLE jobs ADD COLUMN work_kind TEXT",
            "sido": "ALTER TABLE jobs ADD COLUMN sido TEXT",
        }.items():
            if name not in cols:
                conn.execute(ddl)

    def _conn(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def upsert_jobs(self, jobs: list[dict]) -> int:
        if not jobs:
            return 0
        cols = ["id", "source", "source_name", "source_url", "title", "company", "region", "region_group",
                "region_label", "trade", "employment_type", "work_kind", "sido", "pay_type", "pay_min", "pay_max", "pay_text",
                "hourly_equiv", "minwage_ok", "posted_at", "deadline", "collected_at", "description",
                "contact", "tags", "raw_ref", "lat", "lng", "geo_label", "geo_precision"]
        rows = []
        for j in jobs:
            values = []
            for c in cols:
                v = j.get(c)
                values.append(json.dumps(v, ensure_ascii=False) if c == "tags" else v)
            rows.append(values)
        placeholders = ",".join("?" for _ in cols)
        sql = f"INSERT OR REPLACE INTO jobs ({','.join(cols)}) VALUES ({placeholders})"
        with self.lock, self._conn() as c:
            c.executemany(sql, rows)
        return len(rows)

    def all_jobs(self) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM jobs").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["tags"] = json.loads(d.get("tags") or "[]")
            except json.JSONDecodeError:
                d["tags"] = []
            out.append(d)
        return out

    def dedupe(self) -> int:
        """같은 공고가 여러 소스/수집에서 중복될 때 최신 1건만 남긴다."""
        with self.lock, self._conn() as c:
            cur = c.execute(
                """DELETE FROM jobs WHERE rowid NOT IN (
                       SELECT MAX(rowid) FROM jobs
                       GROUP BY title, company, region, IFNULL(deadline, '')
                   )"""
            )
            return cur.rowcount

    def prune(self, days_keep: int = 10) -> int:
        """마감이 지난 공고와 오래된 수집본을 정리한다(인력소 등록은 보존)."""
        today = now_kst().date().isoformat()
        cutoff = (now_kst() - timedelta(days=days_keep)).isoformat()
        with self.lock, self._conn() as c:
            cur = c.execute(
                "DELETE FROM jobs WHERE source != 'inbound' AND "
                "(IFNULL(deadline, '') != '' AND deadline < ? OR IFNULL(collected_at, '') < ?)",
                (today, cutoff),
            )
            return cur.rowcount

    def backfill_geo(self) -> int:
        """좌표가 없는 기존 행에 위치를 채운다."""
        rows = []
        with self._conn() as c:
            for row in c.execute("SELECT id, region FROM jobs WHERE lat IS NULL OR lng IS NULL"):
                spot = geo.job_coords(row["region"] or "")
                if spot:
                    rows.append((spot["lat"], spot["lng"], spot["label"], spot["precision"], row["id"]))
        if not rows:
            return 0
        with self.lock, self._conn() as c:
            c.executemany("UPDATE jobs SET lat=?, lng=?, geo_label=?, geo_precision=? WHERE id=?", rows)
        return len(rows)

    def regeo(self) -> int:
        """모든 행의 좌표·라벨을 지금 기준으로 다시 계산한다(지역 해석 규칙이 바뀌었을 때)."""
        rows = []
        with self._conn() as c:
            for row in c.execute("SELECT id, region FROM jobs"):
                spot = geo.job_coords(row["region"] or "")
                if spot:
                    rows.append((spot["lat"], spot["lng"], spot["label"], spot["precision"], row["id"]))
        if not rows:
            return 0
        with self.lock, self._conn() as c:
            c.executemany("UPDATE jobs SET lat=?, lng=?, geo_label=?, geo_precision=? WHERE id=?", rows)
        return len(rows)

    def backfill_meta(self) -> int:
        """예전에 저장된 행의 시·도·일용구분이 비어 있으면 채운다."""
        rows = []
        with self._conn() as c:
            for row in c.execute("SELECT id, region, title, employment_type, pay_type FROM jobs "
                                 "WHERE sido IS NULL OR work_kind IS NULL"):
                rows.append((geo.sido_of(row["region"] or ""),
                             taxonomy.work_kind(row["title"] or "", row["employment_type"] or "", row["pay_type"] or ""),
                             row["id"]))
        if not rows:
            return 0
        with self.lock, self._conn() as c:
            c.executemany("UPDATE jobs SET sido=?, work_kind=? WHERE id=?", rows)
        return len(rows)

    def delete_source(self, source: str) -> int:
        with self.lock, self._conn() as c:
            cur = c.execute("DELETE FROM jobs WHERE source = ?", (source,))
            return cur.rowcount

    def get_job(self, job_id: str) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        try:
            d["tags"] = json.loads(d.get("tags") or "[]")
        except json.JSONDecodeError:
            d["tags"] = []
        return d

    def counts(self) -> dict:
        with self._conn() as c:
            total = c.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            blocked = c.execute("SELECT COUNT(*) FROM jobs WHERE minwage_ok = 0").fetchone()[0]
            by_source = dict(c.execute("SELECT source, COUNT(*) FROM jobs GROUP BY source").fetchall())
        return {"total": total, "blocked_minwage": blocked, "by_source": by_source}

    def add_inbound(self, record: dict) -> int:
        with self.lock, self._conn() as c:
            cur = c.execute(
                """INSERT INTO inbound (created_at, token, title, region, trade, work_date, headcount,
                                        pay, pay_type, contact, payload, published)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,1)""",
                (record["created_at"], record["token"], record.get("title"), record.get("region"),
                 record.get("trade"), record.get("work_date"), record.get("headcount"),
                 record.get("pay"), record.get("pay_type"), record.get("contact"),
                 json.dumps(record, ensure_ascii=False)),
            )
            return int(cur.lastrowid)

    def set_inbound_published(self, row_id: int, published: bool, token: str) -> bool:
        with self.lock, self._conn() as c:
            cur = c.execute("UPDATE inbound SET published = ? WHERE id = ? AND token = ?",
                            (1 if published else 0, row_id, token))
            return cur.rowcount > 0

    def inbound_jobs(self) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM inbound WHERE published = 1 AND withdrawn = 0 ORDER BY id DESC").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["payload"] = json.loads(d.get("payload") or "{}")
            except json.JSONDecodeError:
                d["payload"] = {}
            out.append(d)
        return out

    def add_lead(self, job_id: str, kind: str, surface: str = "", sponsored: int = 0,
                 billed: bool = False, amount_krw: int = 0, ua: str = "", ip_hash: str = "") -> int:
        with self.lock, self._conn() as c:
            cur = c.execute(
                """INSERT INTO leads (created_at, job_id, kind, surface, sponsored, billed, amount_krw, ua, ip_hash)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (iso(now_kst()), job_id, kind, surface, sponsored, 1 if billed else 0, amount_krw, ua, ip_hash),
            )
            return int(cur.lastrowid)

    def lead_summary(self) -> dict:
        with self._conn() as c:
            total = c.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
            by_kind = dict(c.execute("SELECT kind, COUNT(*) FROM leads GROUP BY kind").fetchall())
            by_day = [dict(row) for row in c.execute(
                "SELECT substr(created_at,1,10) d, COUNT(*) n FROM leads GROUP BY d ORDER BY d DESC LIMIT 14")]
            sponsored = c.execute("SELECT COUNT(*) FROM leads WHERE sponsored = 1").fetchone()[0]
            billed = c.execute("SELECT COALESCE(SUM(amount_krw),0) FROM leads WHERE billed = 1").fetchone()[0]
            top_jobs = [dict(row) for row in c.execute(
                """SELECT job_id, COUNT(*) n FROM leads GROUP BY job_id ORDER BY n DESC LIMIT 10""")]
        return {"total": total, "by_kind": by_kind, "by_day": by_day,
                "sponsored_leads": sponsored, "billed_krw": billed, "top_jobs": top_jobs}

    def set_inbound_sponsored(self, row_id: int, token: str, days: int = 7) -> bool:
        until = (now_kst() + timedelta(days=days)).strftime("%Y-%m-%d")
        with self.lock, self._conn() as c:
            cur = c.execute("UPDATE inbound SET sponsored = 1, sponsored_until = ? WHERE id = ? AND token = ?",
                            (until, row_id, token))
            return cur.rowcount > 0

    def log_collect(self, source: str, ok: bool, count: int, detail: dict) -> None:
        with self.lock, self._conn() as c:
            c.execute("INSERT INTO collect_log (ran_at, source, ok, count, detail) VALUES (?,?,?,?,?)",
                      (iso(now_kst()), source, 1 if ok else 0, count, json.dumps(detail, ensure_ascii=False)))

    def last_log(self) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM collect_log ORDER BY id DESC LIMIT 10").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["detail"] = json.loads(d.get("detail") or "{}")
            except json.JSONDecodeError:
                d["detail"] = {}
            out.append(d)
        return out


def inbound_to_job(row: dict) -> dict:
    """툴에서 등록한 공고 → 검색에 섞이는 공고 구조."""
    p = row.get("payload") or {}
    region = row.get("region") or p.get("region") or "지역 미표기"
    group_rank, group_label = taxonomy.region_group(region)
    pay = int(row.get("pay") or 0)
    hourly = round(pay / 8) if (row.get("pay_type") or "") == "일급" and pay else None
    headcount = row.get("headcount") or p.get("headcount") or 1
    missing = max(0, int(headcount or 1) - int(p.get("filled") or 0))
    spot = geo.job_coords(region)
    return {
        "id": f"inbound:{row['id']}",
        "source": "inbound",
        "source_name": SOURCES["inbound"]["name"],
        "source_url": f"/tool#published-{row['id']}",
        "title": row.get("title") or p.get("title") or "인력소 등록 공고",
        "company": p.get("company") or "인력소 등록",
        "region": region,
        "region_group": group_rank,
        "region_label": group_label,
        "trade": row.get("trade") or p.get("trade") or "기타",
        "employment_type": "일용직",
        "work_kind": "일용",
        "sido": geo.sido_of(region),
        "pay_type": row.get("pay_type") or "일급",
        "pay_min": pay or None,
        "pay_max": pay or None,
        "pay_text": f"{pay:,}원" if pay else "급여 협의",
        "hourly_equiv": hourly,
        "minwage_ok": 1 if taxonomy.minwage_ok(hourly) else 0,
        "posted_at": row.get("created_at", "")[:10],
        "deadline": row.get("work_date") or "",
        "collected_at": row.get("created_at") or "",
        "description": p.get("note") or "",
        "supplies": p.get("supplies") or "",
        "meeting": p.get("meeting") or "",
        "contact": row.get("contact") or "",
        "tags": ["인력소 등록", f"{missing}명 모집"],
        "raw_ref": str(row["id"]),
        "inbound_id": row["id"],
        "publish_token": row.get("token"),
        "filled": int(p.get("filled") or 0),
        "headcount": int(headcount or 1),
        "lat": spot["lat"] if spot else None,
        "lng": spot["lng"] if spot else None,
        "geo_label": spot["label"] if spot else "",
        "geo_precision": spot["precision"] if spot else "",
        "sponsored": int(row.get("sponsored") or 0) if "sponsored" in row.keys() else 0,
        "sponsored_until": (row.get("sponsored_until") if "sponsored_until" in row.keys() else None),
    }


# ---------------------------------------------------------------------------
# 자동 수집 CLI
# ---------------------------------------------------------------------------

def collect_once(areas: list[str] | None = None, per_area: int = 50,
                 store: Store | None = None, daily_pages: int = DAILY_PAGES,
                 general_pages: int = GENERAL_PAGES) -> dict:
    """한 번 수집하고 DB에 적재·중복 제거·좌표 채우기·정리까지 수행한다."""
    store = store or Store()
    started = iso(now_kst())
    source = CrewEumSource(areas=areas, per_area=per_area,
                           daily_pages=daily_pages, general_pages=general_pages)
    jobs, meta = source.fetch()

    inserted = 0
    if jobs:
        inserted = store.upsert_jobs(jobs)
        store.delete_source("sample")
        write_cache(jobs, meta)
        if not areas:
            write_snapshot(jobs, meta)
        store.log_collect("eum", True, len(jobs), meta)

    geofilled = store.backfill_geo()
    meta_filled = store.backfill_meta()
    deduped = store.dedupe()
    pruned = store.prune()
    counts = store.counts()
    result = {
        "ok": bool(jobs),
        "started": started,
        "inserted": inserted,
        "geofilled": geofilled,
        "meta_filled": meta_filled,
        "deduped": deduped,
        "pruned": pruned,
        "counts": counts,
        "meta": meta,
    }
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(os.path.join(DATA_DIR, "last_collect.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
    except OSError:
        pass
    return result


def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="크루패스 합법 수집기")
    parser.add_argument("--once", action="store_true", help="한 번 수집하고 종료")
    parser.add_argument("--loop", action="store_true", help="주기 수집(cron 대신 상주)")
    parser.add_argument("--interval", type=int, default=1800, help="주기(초). 기본 1800 = 30분")
    parser.add_argument("--areas", default="", help="쉼표로 구분한 근무지역(비우면 전국 수집)")
    parser.add_argument("--daily-pages", type=int, default=DAILY_PAGES, help="전국 일용직 수집 페이지 수")
    parser.add_argument("--general-pages", type=int, default=GENERAL_PAGES, help="최신 일반공고 수집 페이지 수")
    parser.add_argument("--per-area", type=int, default=50, help="지역당 최대 건수")
    parser.add_argument("--prune", action="store_true", help="마감·오래된 공고 정리만")
    parser.add_argument("--regeo", action="store_true", help="저장된 공고 좌표를 다시 계산")
    parser.add_argument("--stats", action="store_true", help="현재 DB 요약")
    parser.add_argument("--cron", action="store_true", help="cron 등록 예시 출력")
    args = parser.parse_args(argv)

    store = Store()

    if args.cron:
        line = f"*/30 * * * * cd {BASE_DIR} && /usr/bin/env python3 collector.py --once >> data/collector.log 2>&1"
        print("# 크루패스 자동 수집 (30분마다)")
        print(line)
        print("# macOS launchd를 쓰려면 위 명령을 StartInterval 1800 의 plist로 감싸면 됩니다.")
        return 0

    if args.stats:
        import json as _json
        print(_json.dumps({"counts": store.counts(), "inbound": len(store.inbound_jobs()),
                           "leads": store.lead_summary()["total"], "logs": store.last_log()},
                          ensure_ascii=False, indent=1))
        return 0

    if args.regeo:
        print("regeo:", store.regeo(), "meta:", store.backfill_meta())
        return 0

    if args.prune:
        print("pruned:", store.prune(), "deduped:", store.dedupe(), "geo:", store.backfill_geo())
        return 0

    areas = [a.strip() for a in args.areas.split(",") if a.strip()]
    if args.loop:
        print(f"[crewpass] {args.interval}초마다 수집 시작. scope={'전국' if not areas else areas}")
        while True:
            result = collect_once(areas, args.per_area, store, args.daily_pages, args.general_pages)
            print(f"[{iso(now_kst())}] ok={result['ok']} inserted={result['inserted']} "
                  f"geo={result['geofilled']} dedupe={result['deduped']} prune={result['pruned']} "
                  f"total={result['counts']['total']}")
            time.sleep(args.interval)
    if args.once:
        result = collect_once(areas, args.per_area, store, args.daily_pages, args.general_pages)
        print(f"[{iso(now_kst())}] ok={result['ok']} inserted={result['inserted']} "
              f"geo={result['geofilled']} dedupe={result['deduped']} prune={result['pruned']} "
              f"total={result['counts']['total']}")
        if result["meta"].get("errors"):
            print("errors:", result["meta"]["errors"])
        return 0 if result["ok"] else 1

    parser.print_help()
    return 2


if __name__ == "__main__":
    import sys

    sys.exit(main())
