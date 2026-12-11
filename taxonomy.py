"""CrewPass 공통 기준값.

- 2026년 최저임금: 시간급 10,320원 (고용노동부 고시 제2025-47호, 2026.1.1~12.31)
  월 환산 2,156,880원 = 주 40시간, 월 209시간 기준
- 2026년 상반기 건설업 시중노임단가: 대한건설협회 「2026년 상반기 적용 건설업 임금실태조사 보고서」
  (통계법 제17조 지정통계, 승인번호 제365004호, 2026.1.1 적용, 1일 8시간 기준)
  data/wage_rows.json 에 원표를 그대로 보관한다.
"""

from __future__ import annotations

import json
import os
import re

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")

MIN_WAGE_2026 = 10320
MONTHLY_HOURS = 209
MIN_DAILY_8H = MIN_WAGE_2026 * 8  # 82,560원

WAGE_SOURCE = {
    "name": "대한건설협회 2026년 상반기 건설업 임금실태조사",
    "applied_from": "2026-01-01",
    "basis": "1일 8시간",
    "url": "https://www.cak.or.kr/",
}


def load_wage_table() -> dict[str, int]:
    """시중노임단가 표(직종명 → 일당). data/wage_rows.json 파싱."""
    path = os.path.join(DATA_DIR, "wage_rows.json")
    table: dict[str, int] = {}
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)
    except (OSError, json.JSONDecodeError):
        return table
    for row in rows:
        if len(row) >= 3 and re.fullmatch(r"\d{3,4}", row[0] or ""):
            name = row[1].strip()
            amount = re.sub(r"[^\d]", "", row[2])
            if name and amount:
                table[name] = int(amount)
    return table


WAGE_TABLE = load_wage_table()

# 공종 분류: (키, 화면 표기, 제목에서 찾을 키워드, 대표 시중노임 직종명)
TRADES = [
    ("철근", "철근", ["철근", "배근"], "철근공"),
    ("형틀", "형틀·목공", ["형틀", "유로폼", "거푸집", "목공", "경량목"], "형틀목공"),
    ("콘크리트", "콘크리트", ["콘크리트", "타설", "레미콘", "다짐"], "콘크리트공"),
    ("방수", "방수", ["방수", "우레탄", "에폭시", "도막"], "방수공"),
    ("타일", "타일", ["타일", "줄눈"], "타일공"),
    ("조적", "조적", ["조적", "벽돌", "블록", "쌓기"], "조적공"),
    ("미장", "미장", ["미장", "견출"], "미장공"),
    ("도장", "도장·도배", ["도장", "페인트", "도배", "락카"], "도장공"),
    ("설비", "설비·배관", ["설비", "배관", "공조", "냉동", "보일러", "위생"], "배관공"),
    ("전기", "전기", ["전기", "배선", "조명", "분전", "수변전"], "내선전공"),
    ("용접", "용접", ["용접", "알곤", "판금", "티그"], "용접공"),
    ("비계", "비계", ["비계", "동바리", "강관"], "비계공"),
    ("신호수", "신호수", ["신호수", "유도원", "교통정리"], "보통인부"),
    ("안전", "안전관리", ["안전관리", "안전감시", "안전순찰", "관제"], "보통인부"),
    ("장비", "장비기사", ["지게차", "굴삭기", "포크레인", "크레인", "호이스트", "운전원"], "보통인부"),
    ("보통인부", "보통인부", ["보통인부", "잡부", "인부", "보조", "노무", "단순노무"], "보통인부"),
    ("미화", "미화·청소", ["미화", "청소", "환경미화"], "보통인부"),
    ("물류", "상하차·물류", ["상하차", "물류", "택배", "창고"], "보통인부"),
]

TRADE_KEYWORDS: list[tuple[str, str]] = []
for key, _label, kws, _wage_name in TRADES:
    for kw in kws:
        TRADE_KEYWORDS.append((kw, key))

TRADE_LABEL = {key: label for key, label, _k, _w in TRADES}
TRADE_WAGE_NAME = {key: wage for key, _l, _k, wage in TRADES}
TRADE_KEYS = [key for key, *_ in TRADES]

# 건설 일용으로 볼 만한 신호. 이 단어가 제목에 없고 상용직이면 '인근 일반 공고'로 낮춘다.
CONSTRUCTION_HINTS = [
    "건설", "현장", "공사", "공구", "타설", "골조", "신축", "증축", "철거",
    "토목", "조경", "도급", "하도급", "공무", "감리", "안전",
]

# 지역: 전국 17개 시·도 → 전국 단위 표기
SIDO_LIST = ["서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종",
             "경기", "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주"]
CAPITAL_SIDO = {"서울", "경기", "인천"}
METRO_SIDO = {"부산", "대구", "광주", "대전", "울산", "세종"}

# 시·도 약어·별칭 (질의 해석용)
CITY_ALIASES = {
    "서울": "서울", "부산": "부산", "대구": "대구", "인천": "인천", "광주": "광주",
    "대전": "대전", "울산": "울산", "세종": "세종", "경기": "경기", "강원": "강원",
    "충북": "충북", "충남": "충남", "전북": "전북", "전남": "전남", "경북": "경북",
    "경남": "경남", "제주": "제주", "수도권": "경기",
    # 주요 생활권 별칭
    "하남": "경기 하남시", "미사": "경기 하남시", "덕풍": "경기 하남시", "신장": "경기 하남시",
    "풍산": "경기 하남시", "감일": "경기 하남시",
    "성남": "경기 성남시", "분당": "경기 성남시 분당구", "판교": "경기 성남시 분당구",
    "수원": "경기 수원시", "창원": "경남 창원시", "송파": "서울 송파구",
    "잠실": "서울 송파구", "강동": "서울 강동구", "강남": "서울 강남구",
    "남양주": "경기 남양주시", "별내": "경기 남양주시", "구리": "경기 구리시",
}


def region_group(work_area: str) -> tuple[int, str]:
    """근무지 문자열 → (우선순위, 표시). 0=수도권, 1=광역시, 2=도 지역, 3=미상.

    전국 서비스라 특정 동네를 우선하지 않는다. 순서는 거리·일용직·최근 등록이 정한다.
    """
    area = (work_area or "").strip()
    head = area.split()[0] if area.split() else ""
    for sido in SIDO_LIST:
        if not head.startswith(sido):
            continue
        if sido in CAPITAL_SIDO:
            return 0, sido
        if sido in METRO_SIDO:
            return 1, sido
        return 2, sido
    return 3, "전국"


SHORT_TERM_RE = re.compile(r"단기|단기직|일수|기간제|계약직|아르바이트|알바|파트타임|한달|1개월|3개월|6개월")
DAILY_RE = re.compile(r"일용|일당|매일|출역|당일|일급")


def work_kind(title: str, employment_type: str = "", pay_type: str = "") -> str:
    """공고를 일용/단기/상용으로 구분한다(화면 필터·배지용)."""
    if employment_type == "일용직" or pay_type == "일급":
        return "일용"
    t = title or ""
    if SHORT_TERM_RE.search(t):
        return "단기"
    if DAILY_RE.search(t):
        return "일용"
    return "상용"

def detect_trade(text: str) -> str:
    """제목·본문에서 공종 추정. 가장 먼저 걸린 키워드를 쓴다."""
    t = text or ""
    best = None
    for kw, key in TRADE_KEYWORDS:
        idx = t.find(kw)
        if idx >= 0 and (best is None or idx < best[0]):
            best = (idx, key)
    return best[1] if best else "기타"


def trade_label(key: str) -> str:
    return TRADE_LABEL.get(key, key or "기타")


def normalize_pay(se_cd: str, se_nm: str, amount_text: str) -> dict:
    """급여 표기 → {type, min, max, text, hourly_equiv}.

    se_cd: 건설e음 코드(2=일급, 3=월급, 4=연봉 추정, 1=시급 추정)
    """
    text = (amount_text or "").strip()
    se_nm = (se_nm or "").strip()
    numbers = [int(n.replace(",", "")) for n in re.findall(r"([\d,]{4,})", text)]
    if not numbers:
        return {"type": se_nm or "미표기", "min": None, "max": None, "text": text or "급여 미표기", "hourly_equiv": None}

    low, high = min(numbers), max(numbers)
    pay_type = se_nm
    if not pay_type:
        if "만원" in text:
            pay_type = "월급"
        elif low >= 1_000_000:
            pay_type = "월급/연봉"
        else:
            pay_type = "일급"

    hourly = None
    if pay_type == "일급":
        # 일급으로 표기됐지만 8시간 최저임금보다 작으면 시급 표기로 본다.
        if low < MIN_DAILY_8H:
            hourly = low
            pay_type = "시급(표기)"
        else:
            hourly = low / 8
    elif pay_type == "시급":
        hourly = low
    elif pay_type == "월급":
        hourly = low / MONTHLY_HOURS

    return {
        "type": pay_type,
        "min": low,
        "max": high,
        "text": text,
        "hourly_equiv": round(hourly) if hourly else None,
    }


def minwage_ok(hourly: int | None) -> bool:
    """최저임금 미달 여부. 직업안정법 제25조는 미달 구인정보 제공을 금지한다."""
    if hourly is None:
        return True
    return hourly >= MIN_WAGE_2026


def today_kst():
    """서버 시간대와 무관하게 한국 날짜."""
    import datetime as _dt

    return (_dt.datetime.now(_dt.timezone(_dt.timedelta(hours=9)))).date()


def format_won(v: int | None) -> str:
    if not v:
        return "-"
    if v >= 10_000_000:
        return f"{v/10_000:.0f}만원"
    if v >= 100_000:
        return f"{v:,}원"
    return f"{v:,}원"


def kakao_date(text: str, today=None) -> str:
    """툴 입력에서 날짜 표현을 찾아 YYYY-MM-DD로. 못 찾으면 빈 문자열."""
    import datetime

    today = today or datetime.date.today()
    t = text or ""
    m = re.search(r"(\d{1,2})\s*[/월.]\s*(\d{1,2})", t)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        year = today.year if month >= today.month - 1 else today.year + 1
        try:
            return datetime.date(year, month, day).isoformat()
        except ValueError:
            return ""
    rel = {"오늘": 0, "내일": 1, "모레": 2}
    for word, delta in rel.items():
        if word in t:
            return (today + datetime.timedelta(days=delta)).isoformat()
    weekday = {"월": 0, "화": 1, "수": 2, "목": 3, "금": 4, "토": 5, "일": 6}
    m = re.search(r"([월화수목금토일])\s*요일", t)
    if m:
        target = weekday[m.group(1)]
        ahead = (target - today.weekday()) % 7
        return (today + datetime.timedelta(days=ahead or 7)).isoformat()
    return ""
