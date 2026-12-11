"""크루패스 설정 — 수익화 스위치.

실업급여 수급 중에는 매출이 발생하면 부정수급이 될 수 있어
BILLING_ENABLED 를 False 로 고정한다. 코드는 과금 구조를 다 갖추되 스위치만 꺼 둔다.
"""

from __future__ import annotations

import os

# --- 수익화 스위치 ---------------------------------------------------------
# False: 모든 기능 무료, 결제·청구 없음(현재 단계)
# True : 스폰서 슬롯 과금, 지원 리드 과금 시작 (실업급여 종료 후 사용자 확인 뒤에만)
BILLING_ENABLED = os.environ.get("CREWPASS_BILLING", "false").lower() in ("1", "true", "yes")

# --- 가격표(원) ------------------------------------------------------------
PRICE = {
    "sponsored_slot_7d": 19_000,   # 인력소 공고 상단 추천 7일
    "sponsored_slot_30d": 59_000,  # 30일
    "lead_call": 500,              # 전화 연결 1건
    "lead_apply": 1_000,           # 지원(원문/폼) 연결 1건
    "api_month": 99_000,           # B2B API 월 정액(예정)
}

# --- 운영 ------------------------------------------------------------------
ADMIN_TOKEN = os.environ.get("CREWPASS_ADMIN_TOKEN", "local-admin")
SITE_NAME = "크루패스"
SITE_TAGLINE = "하남·미사 건설 일용 AI 연결"
CONTACT_EMAIL = "jhs92043@gmail.com"

# 지원 연결 종류
LEAD_KINDS = ("call", "link", "apply", "mcp")
