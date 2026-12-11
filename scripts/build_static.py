#!/usr/bin/env python3
"""크루패스 정적 배포 빌드 — GitHub Pages 에서 서버 없이 돌아가는 dist/ 를 만든다.

만드는 것
  dist/index.html, tool.html, legal.html, developers.html, 404.html
  dist/jobs/<지역>.html   (지역별 공고, 서버렌더 그대로)
  dist/job/<id>.html      (공고 상세, Schema.org JobPosting)
  dist/data/jobs.json     (AI 비서·정적 검색용 공고 전체)
  dist/data/regions.json  (전국 시·군·구·역 좌표)
  dist/data/meta.json     (생성 시각·건수·기준값)
  dist/llms.txt, openapi.json, mcp.json, sitemap.xml, robots.txt
  dist/static/*           (style.css, app.js, tool.js)

사용
  python3 scripts/build_static.py                       # base path 없이(로컬 확인)
  python3 scripts/build_static.py --base-path /crewpass-web --public-base https://jeonghyunseok.github.io/crewpass-web
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
KST = timezone(timedelta(hours=9))


def slug(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣_-]", "-", str(text)).strip("-") or "page"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-path", default="", help="GitHub Pages 하위 경로 (예: /crewpass-web)")
    parser.add_argument("--public-base", default="", help="공개 URL (sitemap·openapi 용)")
    parser.add_argument("--max-jobs", type=int, default=400, help="상세 페이지를 만들 공고 수")
    args = parser.parse_args()

    base = args.base_path.rstrip("/")
    public = (args.public_base or base).rstrip("/")

    os.environ["CREWPASS_OFFLINE"] = "1"
    os.environ["CREWPASS_STATIC"] = "1"
    os.environ["CREWPASS_BASE_PATH"] = base
    os.environ["CREWPASS_ASSET_VERSION"] = datetime.now(KST).strftime("%Y%m%d%H%M")
    os.environ.setdefault("CREWPASS_DB", os.path.join(ROOT, "data", "crewpass.db"))
    if public:
        os.environ["CREWPASS_PUBLIC_BASE"] = public
    sys.path.insert(0, ROOT)

    import app as crewpass  # noqa: E402
    import collector  # noqa: E402
    import matcher  # noqa: E402
    import taxonomy  # noqa: E402

    client = crewpass.app.test_client()

    if os.path.isdir(DIST):
        shutil.rmtree(DIST)
    os.makedirs(os.path.join(DIST, "data"), exist_ok=True)
    os.makedirs(os.path.join(DIST, "static"), exist_ok=True)

    now = datetime.now(KST)
    # ---- 공고 데이터 -------------------------------------------------------
    jobs = []
    for job in crewpass.all_jobs():
        if not job.get("minwage_ok", 1):
            continue
        if job.get("deadline"):
            try:
                if datetime.strptime(job["deadline"], "%Y-%m-%d").date() < now.date():
                    continue
            except ValueError:
                pass
        pub = crewpass.job_public(job)
        pub.setdefault("daily_amount", matcher._daily_amount(job))
        pub["slug"] = crewpass.job_slug(job["id"])
        jobs.append(pub)

    jobs.sort(key=lambda j: (0 if j.get("work_kind") == "일용" else 1,
                             -(int((j.get("collected_at") or "0")[:10].replace("-", "") or 0))))
    with open(os.path.join(DIST, "data", "jobs.json"), "w", encoding="utf-8") as f:
        json.dump(jobs, f, ensure_ascii=False, separators=(",", ":"))

    shutil.copyfile(os.path.join(ROOT, "data", "regions.json"), os.path.join(DIST, "data", "regions.json"))

    sido_counts: dict[str, int] = {}
    for job in jobs:
        sido = job.get("sido") or ""
        if sido:
            sido_counts[sido] = sido_counts.get(sido, 0) + 1
    meta = {
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%S+09:00"),
        "count": len(jobs),
        "daily": sum(1 for j in jobs if j.get("work_kind") == "일용"),
        "short": sum(1 for j in jobs if j.get("work_kind") == "단기"),
        "inbound": sum(1 for j in jobs if j.get("source") == "inbound"),
        "sido": sido_counts,
        "sido_count": len(sido_counts),
        "min_wage_2026": taxonomy.MIN_WAGE_2026,
        "min_daily_8h": taxonomy.MIN_DAILY_8H,
        "daily_deduction": 150000,
        "sources": list(collector.SOURCES.keys()),
        "base_path": base,
        "billing_enabled": False,
    }
    with open(os.path.join(DIST, "data", "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)

    # 정적 배포본의 /legal 상태 표시
    crewpass.COLLECT_STATE.update({"mode": "정적 배포(6시간 주기 자동 수집)",
                                   "last_run": meta["generated_at"], "last_error": None})

    # ---- 정적 자산 -------------------------------------------------------
    for name in ("style.css", "app.js", "api.js", "tool.js"):
        shutil.copyfile(os.path.join(ROOT, "static", name), os.path.join(DIST, "static", name))

    # ---- 페이지 ----------------------------------------------------------
    written = []

    def save(path: str, url: str, status_ok=(200,)) -> bool:
        resp = client.get(url)
        if resp.status_code not in status_ok:
            print(f"  ! {url} → {resp.status_code}")
            return False
        full = os.path.join(DIST, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(resp.data)
        written.append(path)
        return True

    for path, url in [("index.html", "/"), ("tool.html", "/tool"), ("legal.html", "/legal"),
                      ("developers.html", "/developers")]:
        save(path, url)
    save("404.html", "/job/__not_found__", status_ok=(404,))

    # 지역 페이지
    regions = sorted({(j.get("region") or "").strip() for j in jobs if (j.get("region") or "").strip()})
    region_files = 0
    for region in regions:
        if save(f"jobs/{slug(region)}.html", "/jobs/" + region):
            region_files += 1

    # 공고 상세 페이지
    job_files = 0
    for job in jobs[: args.max_jobs]:
        if save(f"job/{job['slug']}.html", "/job/" + job["id"]):
            job_files += 1

    # ---- AI·검색용 파일 --------------------------------------------------
    sitemap_urls = [f"{public}/{p}" for p in ("index.html", "tool.html", "legal.html", "developers.html")]
    sitemap_urls += [f"{public}/jobs/{slug(r)}.html" for r in regions]
    sitemap_urls += [f"{public}/job/{j['slug']}.html" for j in jobs[: args.max_jobs]]
    xml = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for url in sitemap_urls:
        xml.append(f"<url><loc>{url.replace('&', '&amp;')}</loc></url>")
    xml.append("</urlset>")
    with open(os.path.join(DIST, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write("\n".join(xml))

    robots = ["User-agent: *", "Allow: /", "", f"Sitemap: {public}/sitemap.xml",
              "# 공고 원문은 각 카드의 source_url 로 연결합니다. 전문 복제는 허용하지 않습니다."]
    with open(os.path.join(DIST, "robots.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(robots) + "\n")

    for name, url in [("llms.txt", "/llms.txt"), ("openapi.json", "/openapi.json"), ("mcp.json", "/mcp.json")]:
        resp = client.get(url)
        with open(os.path.join(DIST, name), "wb") as f:
            f.write(resp.data)

    # GitHub Pages 가 Jekyll 처리 없이 정적 파일을 그대로 서빙하도록
    with open(os.path.join(DIST, ".nojekyll"), "w", encoding="utf-8") as f:
        f.write("")

    summary = {
        "ok": True,
        "dist": DIST,
        "base_path": base,
        "public_base": public,
        "jobs": len(jobs),
        "daily": meta["daily"],
        "sido_count": meta["sido_count"],
        "region_pages": region_files,
        "job_pages": job_files,
        "pages": len(written),
        "files": sorted(os.listdir(DIST)),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
