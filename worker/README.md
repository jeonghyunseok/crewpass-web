# 크루패스 실시간 백엔드 (Cloudflare Workers + D1)

`projects/crewpass-web` (GitHub Pages 정적 사이트)에 붙는 **0원 실시간 서버**.
소장 공고를 실제 DB에 저장하고, 근로자가 **바로 출역 지원**을 접수하면 소장에게 전달하며,
외부 AI 비서(피클·클로드·GPT)가 MCP로 검색·지원까지 할 수 있게 한다.

```
[근로자 화면]  ─┐
[소장 툴]      ─┼→  Cloudflare Worker (src/worker.js)  →  D1 (SQLite)
[AI 비서 MCP]  ─┘        CORS 전체 허용, 무료 티어
```

## 구성

| 파일 | 내용 |
|---|---|
| `wrangler.toml` | Worker 이름·D1 바인딩(`DB`)·환경변수(`BILLING_ENABLED=false`, CORS, PUBLIC_BASE) |
| `schema.sql` | D1 스키마 — `jobs`, `applications`, `leads`, `sponsors`, `collect_logs` |
| `src/worker.js` | HTTP 라우터 (CORS·에러 처리) |
| `src/store.js` | D1 접근, 검색·점수, 공고 등록(최저임금·manage_code), 지원 접수, 리드, 대시보드 |
| `src/search.js` | 하버사인 거리, 전국 지역 인덱스, 반경·공종·일당 필터, 정렬(추천→거리→점수) |
| `src/parse.js` | 카톡 구인글 파서 (지역·공종·일당·연락처·집합·준비물·날짜) |
| `src/mcp.js` | MCP JSON-RPC (search_jobs·get_job·apply_job·connect_job·list_sources) |
| `src/openapi.js` | OpenAPI 3.1 (ChatGPT Actions 용) |
| `src/regions.js` | 전국 250 시·군·구 + 154 시 + 50 역 좌표 (자동 생성) |
| `seed.sql` | 공공 공고 688건 D1 적재용 (자동 생성, `npm run seed`) |

## API

| 메서드 | 경로 | 내용 |
|---|---|---|
| GET | `/api/v1/jobs` | 검색 — `q`, `near`, `lat`/`lng`, `radius_km`, `region`, `trade`, `min_daily`, `kind`, `limit`. 상단 추천(스폰서) → 가까운 순 |
| POST | `/api/v1/jobs` | 소장 공고 등록 — 공개 동의 필수, 최저임금(8시간 82,560원) 미달 400, `manage_code` 1회 발급 |
| GET | `/api/v1/jobs/:id` | 공고 상세 |
| DELETE | `/api/v1/jobs/:id` | `manage_code` 로 내리기 |
| POST | `/api/v1/jobs/:id/close` · `/sponsor` | 내리기(같은 동작) · 상단 추천(베타 무료) |
| GET | `/api/v1/jobs/:id/applications?manage_code=` | 소장용 지원자 명단 |
| POST | `/api/v1/apply` | **실시간 출역 지원** — 이름·연락처·공종·가능일·메모 → `applications`+`leads`, `lead_id`·연결 안내 반환 |
| POST | `/api/v1/leads` | 전화·원문·MCP 연결 리드 기록 |
| GET | `/api/v1/dashboard` | 공고·지원·리드·과금 스위치 (`?token=` 이면 최근 지원자까지) |
| GET | `/api/v1/sources` | 출처·라이선스·수집 로그 |
| POST | `/api/v1/admin/jobs/bulk` | 공공 공고 일괄 적재 (`X-Admin-Token`) |
| POST | `/mcp` | MCP JSON-RPC |
| GET | `/openapi.json` · `/mcp.json` · `/llms.txt` | AI용 문서 |

## 검증 (배포 없이)

```bash
node test/run.mjs          # D1 대역(node:sqlite) 전 경로 129개
node test/frontend.mjs     # jsdom 으로 실제 화면 코드 + Worker + D1 연동 25개
python3 tests/wrangler_check.py http://127.0.0.1:8787   # 실제 workerd + 로컬 D1 (npx wrangler dev 필요)
```

`test/run.mjs` 는 Cloudflare 계정 없이 돈다. D1 대역은 `test/harness.mjs` 가 `node:sqlite` 로 만든다.

이 작업 환경 메모(CrewPass 개발 당시 설치한 것):

- node: `/workspace/.local/node/bin` (`export PATH=/workspace/.local/node/bin:$PATH`)
- wrangler: `/workspace/.local/npm-global/node_modules/.bin/wrangler` (`scripts/env.sh` 가 자동으로 찾는다)
- jsdom(화면 테스트): `/workspace/.local/npm-global/node_modules/jsdom` — 없으면 `test/frontend.mjs` 는 건너뛴다.

## 배포

[DEPLOY.md](DEPLOY.md) 참고. 요약:

```bash
npx wrangler login
npx wrangler d1 create crewpass-db          # database_id 를 wrangler.toml 에
npx wrangler d1 execute crewpass-db --remote --file=./schema.sql
npx wrangler secret put ADMIN_TOKEN
npx wrangler deploy
CREWPASS_API=https://... CREWPASS_ADMIN_TOKEN=... node scripts/push-jobs.mjs
```

## 돈 이야기

- 무료 티어로 충분: Workers 10만 요청/일, D1 5GB·읽기 500만 행/일.
- 과금 스위치 `BILLING_ENABLED=false` — 실업급여 수급 기간에는 매출·청구가 발생하지 않는다.
  켜면 스폰서 슬롯·리드 단가(`src/taxonomy.js` 의 `PRICE`)가 기록되지만, 결제 연동 전에는
  스폰서 API 가 402로 막힌다.

## 법·개인정보

- 공고 등록은 등록자가 **공개 동의**를 체크해야 저장되고, `manage_code` 로 언제든 내릴 수 있다.
- 지원 접수는 근로자가 직접 입력한 이름·연락처만 저장하며(소장에게 전달 목적), 대시보드 공개 집계에는 포함되지 않는다.
- 최저임금 미달 공고는 저장·노출·지원 모두 차단한다(직업안정법 제25조).
- 크루패스는 알선·채용 확정을 하지 않는다. 등록된 인력소가 직접 연락한다.
