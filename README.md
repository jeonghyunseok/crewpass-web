# 크루패스 (CrewPass) — 전국 건설 일용 AI 연결 MVP

"내 근처 노가다 자리 없냐?" 한 줄 질문에, **출처·수집시각·원문 링크가 붙은** 전국 건설 일용 공고를 보여주는 웹 서비스.
공개 데이터는 합법적으로 요약 수집하고, 인력소는 무료 툴로 공고를 올리며, 외부 AI 비서는 API/MCP/정적 JSON으로 가져간다.

- 라이브(무료 정적 배포): **https://jeonghyunseok.github.io/crewpass-web/**
- 기획서: [`PLAN.md`](PLAN.md) · 수집·법적 기준 화면: `/legal`
- 외부 AI 연결 문서: `/developers`, `/llms.txt`, `/openapi.json`, `/mcp.json`
- 실시간 백엔드: [`../crewpass-worker/`](../crewpass-worker/README.md) (Cloudflare Workers + D1)

## 라이브 배포 상태

| 항목 | 상태 |
|---|---|
| 사이트 | https://jeonghyunseok.github.io/crewpass-web/ (GitHub Pages, `gh-pages` 브랜치) |
| 소스 | https://github.com/jeonghyunseok/crewpass-web (`main`) |
| 데이터 | `dist/data/jobs.json` — 688건(일용 381·단기 4·상용 303), 16개 시·도 |
| 자동 갱신 | `.github/workflows` 권한 때문에 워크플로 파일은 **`docs/github-actions-deploy.yml`** 에 있다. 6시간 자동 수집을 켜려면 GitHub 웹 편집기에서 이 파일을 `.github/workflows/deploy.yml` 로 복사해 커밋하면 된다(그때부터 6시간마다 수집→빌드→gh-pages 배포). |

수동 배포: `bash scripts/deploy_pages.sh`

## 실시간 백엔드 (Cloudflare Workers + D1, 0원)

`projects/crewpass-worker/` — 소장 공고를 실제 DB에 저장하고, 근로자가 **바로 출역 지원**을 접수하면 소장에게 전달하며, 외부 AI 비서가 MCP로 검색·지원까지 하는 서버. 배포는 [`../crewpass-worker/DEPLOY.md`](../crewpass-worker/DEPLOY.md).

| 연결 방법 | 예 |
|---|---|
| 주소로 한 번 연결(브라우저에 저장) | `https://jeonghyunseok.github.io/crewpass-web/?api=https://crewpass-api.<서브도메인>.workers.dev` |
| 연결 칸 열기 | `.../tool.html?connect=1` |
| 모든 사용자 기본값 | `templates/base.html` 에 `<script>window.CREWPASS_API_URL="https://..."</script>` 추가 후 재빌드 |

연결하지 않으면 지금처럼 정적 JSON만으로 동작한다(검색·카드·출역표·노임표 그대로, 게시와 실시간 지원만 꺼짐).

## 두 가지 실행 모드

| 모드 | 명령 | 특징 |
|---|---|---|
| 서버(Flask) | `python3 app.py` → http://127.0.0.1:8840 | 실시간 수집·게시·리드·MCP HTTP·지역/공고 JSON-LD |
| 정적(GitHub Pages) | `python3 scripts/build_static.py --base-path /crewpass-web` | 서버 없이 전국 검색·소장 툴·AI용 `jobs.json`/`llms.txt` |

정적 배포본은 GitHub Actions가 **6시간마다 자동 수집 → 빌드 → 배포**한다(`.github/workflows/deploy.yml`, 비용 0원).

## 실행

```bash
pip install -r requirements.txt
python3 app.py                 # http://127.0.0.1:8840
```

환경변수

| 변수 | 의미 |
|---|---|
| `CREWPASS_OFFLINE=1` | 실수집 건너뛰고 스냅샷만 사용 |
| `CREWPASS_DB=...` | sqlite 경로(기본 `data/crewpass.db`) |
| `CREWPASS_STATIC=1` | 정적 모드(내부 빌드용) |
| `CREWPASS_BASE_PATH=/crewpass-web` | GitHub Pages 하위 경로 |
| `PORT=...` | 포트(기본 8840) |

첫 실행 시 실제 수집 스냅샷(`data/snapshot_*.json`, 전국 658건)으로 즉시 채우고, 백그라운드에서 전국 실수집을 시도한다.

## 화면

| 경로 | 대상 | 내용 |
|---|---|---|
| `/` | 근로자 | 자연어·조건 검색 + **내 위치/GPS·지역·역 기준 반경(5~50km)**, 거리순, 일용/단기/상용 구분, 예상 세후, 관심 현장 저장, 최근 검색 |
| `/tool` | 인력소 소장 | 카톡 구인글 → 구인 카드(텍스트/**Canvas PNG**)·출역 체크표·공수노임표·**지급 명세서**, 세후 실수령액, 공개 게시 |
| `/jobs/<지역>` | 검색·AI | 지역별 공고 + JobPosting JSON-LD |
| `/job/<id>` | 검색·AI | 공고 상세 + JSON-LD |
| `/dashboard?token=local-admin` | 운영 | 리드·수익·수집 현황 |
| `/developers` · `/legal` | 외부 AI·모두 | API 사용법 / 수집 원칙·법령·robots 로그 |

## API

```bash
curl "http://127.0.0.1:8840/api/v1/jobs?q=부산%20철근&min_daily=180000"
curl "http://127.0.0.1:8840/api/v1/jobs?lat=35.1155&lng=129.0425&radius_km=10"
curl "http://127.0.0.1:8840/api/v1/jobs?near=강남역&radius_km=10&kind=단기"
curl -X POST http://127.0.0.1:8840/api/v1/match -H 'Content-Type: application/json' \
  -d '{"query":"내일 부산 사상구 노가다 갈 데 없냐?"}'
```

- `POST /mcp` — MCP JSON-RPC (stdio 서버는 `python3 mcp_server.py`), 툴 4종
- `GET /llms.txt` · `/openapi.json` · `/mcp.json` · `/sitemap.xml`
- 정적 배포본: `/data/jobs.json`, `/data/regions.json`, `/data/meta.json`

## 자동 수집 (전국)

```bash
python3 collector.py --once                 # 전국 일용직 우선 + 최신 일반공고 + 빈 시·도 보강
python3 collector.py --loop --interval 1800 # 30분마다 상주
python3 collector.py --stats                # DB 요약
python3 collector.py --regeo                # 좌표 재계산
python3 collector.py --areas "경기 하남시"   # 특정 지역만(테스트)
```

- 트랙1: 전국 **일용직(고용형태 D)** 최대 6페이지(100건/페이지)
- 트랙2: 전국 **최신 일반공고** 2페이지
- 트랙3: 위 결과가 0건인 시·도만 1페이지 보강
- 요청 간격 1.5초 · 30분 캐시 · 회당 요청 10회 이내 · robots.txt 먼저 확인

## 테스트

```bash
CREWPASS_OFFLINE=1 python3 tests/test_api.py          # API·수집기·위치·MCP(HTTP) 87개
CREWPASS_OFFLINE=1 python3 tests/test_mcp_stdio.py    # MCP stdio 실제 프로토콜
python3 tests/static_check.py                          # 정적 배포본(로컬 서버 + Playwright)
python3 tests/live_check.py                            # 실제 전국 수집 점검
```

## 수집 기준 요약

- 로그인 뒤·비공개·우회 접근 없음. robots.txt 확인 후 공개 목록만.
- 원문 전문 복제 없음 — 제목·회사·지역·급여·마감일만 요약, **원문 링크 필수**.
- 2026년 최저임금(시간급 10,320원) 미달 공고는 노출·게시 모두 차단(직업안정법 제25조).
- **고용24(워크넷) 오픈API는 상업적 이용금지(제4유형)라 어댑터를 제거했다.**
- 알선(직업소개)은 하지 않음. 등록된 인력소가 수행. 정식 운영 전 직업정보제공사업 신고.

## 수익화 스위치

`config.BILLING_ENABLED = False` — 실업급여 수급 중에는 과금·청구 없음.
켜려면 `CREWPASS_BILLING=true`(실업급여 종료·신고·사업자등록 후에만).

## 라이선스·출처

- 건설e음(건설근로자공제회) 공개 일자리정보 — 사실정보 요약 + 원문 링크
- 시중노임단가 — 대한건설협회 「2026년 상반기 적용 건설업 임금실태조사 보고서」
- 최저임금 — 고용노동부 고시 제2025-47호
- 시·군·구·역 좌표 — 통계청 SGIS 중심점(2017) / OpenStreetMap Nominatim(ODbL 1.0), `data/regions.json`
