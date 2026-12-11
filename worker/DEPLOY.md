# 크루패스 실시간 백엔드 배포 가이드 (Cloudflare Workers + D1, 0원)

전제: Cloudflare 계정 1개(무료 플랜), Node 22 이상.
결제 카드 등록 없이 Workers 하루 10만 요청 · D1 5GB까지 무료로 돌아간다.

> **이 작업 환경 참고**: node 가 기본 PATH 에 없어서 `scripts/env.sh` 가 `/workspace/.local/node/bin` 과
> 설치된 wrangler(`/workspace/.local/npm-global/node_modules/.bin/wrangler`)를 자동으로 찾는다.
> 스크립트(`provision.sh`·`deploy.sh`)는 그대로 쓰면 되고, 손으로 명령할 때는 먼저
> `export PATH=/workspace/.local/node/bin:$PATH` 를 한다.

---

## 0. 한 번만: 로그인 (사람이 브라우저에서 승인)

```bash
cd projects/crewpass-worker
npx wrangler login
```

브라우저가 열리면 Cloudflare 계정(Google `jhs92043@gmail.com`으로 가입)으로 **Allow** 를 누른다.
승인 후 터미널에 `Successfully logged in` 이 나오면 끝.

브라우저 없이 돌리려면 대시보드 → My Profile → API Tokens 에서 `Edit Cloudflare Workers` 토큰을 만들어
`CLOUDFLARE_API_TOKEN` · `CLOUDFLARE_ACCOUNT_ID` 환경변수로 넘기면 된다(로그인 생략).

확인:

```bash
npx wrangler whoami
```

## 1. D1 데이터베이스 만들기 (한 번) — 자동

```bash
bash scripts/provision.sh
```

`crewpass-db` 를 만들고, 나온 `database_id` 를 `wrangler.toml` 에 자동으로 넣은 뒤 스키마까지 적용한다.
(직접 하려면 `npx wrangler d1 create crewpass-db` 출력의 UUID 를 `wrangler.toml` 의
`database_id` 자리표시자(`00000000-...`) 대신 붙여넣고 `npx wrangler d1 execute crewpass-db --remote --file=./schema.sql`)

## 2. 스키마 적용 (한 번, 이후 스키마가 바뀔 때마다)

```bash
npx wrangler d1 execute crewpass-db --remote --file=./schema.sql
```

`jobs` · `applications` · `leads` · `sponsors` · `collect_logs` 5개 표가 만들어진다.

## 3. 운영자 토큰 (한 번)

공공 공고 일괄 적재와 지원자 명단 확인에 쓰는 비밀값. 아무 긴 문자열이나 된다.

```bash
openssl rand -hex 16          # 나온 값을 아래에 붙여넣기
npx wrangler secret put ADMIN_TOKEN
```

## 4. 배포

2~4단계는 한 줄로 끝낼 수 있다:

```bash
CREWPASS_ADMIN_TOKEN=<3에서 정한 토큰> bash scripts/deploy.sh
CREWPASS_API=https://crewpass-api.<서브도메인>.workers.dev CREWPASS_ADMIN_TOKEN=<토큰> bash scripts/deploy.sh  # 배포+공고 적재까지
```

아래는 손으로 할 때의 같은 명령이다.

```bash
npx wrangler deploy
```

출력에 나오는 주소가 API 주소다. 예:

```
https://crewpass-api.<계정-서브도메인>.workers.dev
```

확인:

```bash
curl https://crewpass-api.<서브도메인>.workers.dev/api/v1/health
# {"ok":true, ..., "db":{"ok":true, ...}, "billing_enabled":false}
```

## 5. 공공 공고 넣기 (688건, 첫 배포 직후)

```bash
CREWPASS_API=https://crewpass-api.<서브도메인>.workers.dev \
CREWPASS_ADMIN_TOKEN=<3에서 정한 토큰> \
node scripts/push-jobs.mjs
```

`../crewpass-web/dist/data/jobs.json` 을 300건씩 밀어 넣는다(같은 공고는 갱신).

또는 SQL 파일로 넣으려면:

```bash
node scripts/make-seed.mjs
npx wrangler d1 execute crewpass-db --remote --file=./seed.sql
```

## 6. 프론트엔드 연결 (한 번 열면 브라우저에 저장)

```
https://jeonghyunseok.github.io/crewpass-web/?api=https://crewpass-api.<서브도메인>.workers.dev
```

- 이 주소로 한 번 열면 `localStorage` 에 저장되고, 이후 그 브라우저에서는 항상 실시간 API를 쓴다.
- 소장 툴: `https://jeonghyunseok.github.io/crewpass-web/tool.html?api=https://...`
- 모든 사용자에게 기본으로 켜려면 `crewpass-web/static/api.js` 를 부르기 전에 한 줄을 넣는다:
  ```html
  <script>window.CREWPASS_API_URL = "https://crewpass-api.<서브도메인>.workers.dev";</script>
  ```
  (또는 `templates/base.html` 에 넣고 `python3 scripts/build_static.py ...` 재빌드)
- 연결을 끊으려면 화면의 **연결 해제** 또는 주소 뒤 `?api=` 제거.

## 7. 매일 최신으로 유지

6시간마다 도는 수집기(`crewpass-web/.github/workflows`)가 끝난 뒤 한 줄:

```bash
CREWPASS_API=https://... CREWPASS_ADMIN_TOKEN=... node scripts/push-jobs.mjs
```

## 8. 확인할 것

| 주소 | 내용 |
|---|---|
| `/api/v1/health` | DB 연결·건수 |
| `/api/v1/jobs?near=미사역&radius_km=10` | 반경 검색 |
| `/api/v1/dashboard?token=<ADMIN_TOKEN>` | 등록 공고·지원·리드·과금 스위치 |
| `/openapi.json` | ChatGPT Actions 용 |
| `/mcp.json` · `POST /mcp` | AI 비서 MCP (search_jobs·get_job·apply_job·connect_job·list_sources) |

## 9. 로컬에서 미리 돌려보기 (배포 없이)

```bash
npm install                     # wrangler
npx wrangler d1 execute crewpass-db --local --file=./schema.sql
npx wrangler dev --port 8787    # http://127.0.0.1:8787
```

## 10. 비용·한도 (무료 플랜)

| 항목 | 무료 한도 |
|---|---|
| Workers 요청 | 100,000 /일 |
| Workers CPU | 10ms /요청 (이 워커는 1ms 안쪽) |
| D1 저장 | 5GB (공고 1건 ≈ 1KB → 500만 건) |
| D1 읽기 | 500만 행 /일 |
| D1 쓰기 | 10만 행 /일 (지원 접수 1건 = 2~3행) |

과금은 코드 스위치 `BILLING_ENABLED=false` 로 꺼져 있다. 실업급여 수급 중에는 켜지 않는다.

## 11. 문제가 생기면

- `wrangler login` 이 안 되면: Cloudflare 대시보드 → My Profile → API Tokens 에서
  `Edit Cloudflare Workers` 템플릿 토큰을 만들어 `CLOUDFLARE_API_TOKEN` 환경변수로 쓰면 된다.
- `database_id` 를 안 바꿨으면 `wrangler deploy` 가 `Couldn't find a D1 DB` 로 실패한다 → 1번 다시.
- 401/403 이 나오면 `ADMIN_TOKEN` 이 다르다 → 3번에서 넣은 값과 비교.
- 프론트에 "실시간 서버 연결" 이 안 뜨면 오래된 캐시다 → `?v=` 를 바꿔 새로고침하거나 시크릿 창.
