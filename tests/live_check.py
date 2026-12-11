"""실수집 점검 — 실제 네트워크로 건설e음 공개 목록을 받아온다.

실행: python3 tests/live_check.py
전제: 로컬 네트워크에서 eum.cw.or.kr 접근 가능. 실패해도 스냅샷으로 화면은 유지된다.
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.pop("CREWPASS_OFFLINE", None)

import collector  # noqa: E402

print("1) robots.txt 확인")
allowed, why = collector.robots_allows(collector.EUM_LIST_URL)
print("   ", allowed, why)

print("2) 공개 목록 수집 (1.5초 간격)")
src = collector.CrewEumSource()
jobs, meta = src.fetch()
print("   ok:", meta.get("ok"), "count:", len(jobs), "requests:", meta.get("requests"))
print("   areas:", meta.get("areas"))
if meta.get("errors"):
    print("   errors:", meta["errors"])

if jobs:
    from collections import Counter
    print("3) 표본")
    for job in jobs[:3]:
        print(f"   - [{job['employment_type']}] {job['title'][:36]} | {job['region']} | {job['pay_text']} | {job['source_url'][:60]}")
    print("   일용직:", Counter(j["employment_type"] for j in jobs).get("일용직", 0),
          "/ 전체:", len(jobs))
    print("4) 최저임금 미달로 제외되는 건수:", len([j for j in jobs if not j["minwage_ok"]]))
    ok = all(j["source_url"].startswith("http") and j["collected_at"] for j in jobs)
    print("5) 출처·수집시각·원문링크 누락 없음:", ok)
    sys.exit(0 if ok else 1)

print("수집 실패 — 스냅샷 폴백 확인")
snap_jobs, snap_meta = collector.load_snapshot()
print("   snapshot:", len(snap_jobs), snap_meta.get("snapshot"))
sys.exit(1)
