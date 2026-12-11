#!/usr/bin/env bash
# 크루패스 실시간 백엔드 배포 (Cloudflare Workers + D1)
#
#   npx wrangler login                      # 최초 1회
#   npx wrangler d1 create crewpass-db      # 최초 1회 → database_id 를 wrangler.toml 에
#   CREWPASS_ADMIN_TOKEN=<긴 문자열> bash scripts/deploy.sh
#
# 이미 배포된 Worker 라면 이 스크립트만 다시 돌리면 된다(스키마는 IF NOT EXISTS).
# CREWPASS_API 가 있으면 배포 뒤 공공 공고도 밀어 넣는다.
set -euo pipefail
cd "$(dirname "$0")/.."

: "${CREWPASS_ADMIN_TOKEN:?CREWPASS_ADMIN_TOKEN 환경변수가 필요합니다 (운영자 토큰)}"

echo "== 1) 로그인 확인"
npx wrangler whoami

echo "== 2) D1 스키마 적용"
npx wrangler d1 execute crewpass-db --remote --file=./schema.sql

echo "== 3) 운영자 토큰 등록"
printf '%s' "$CREWPASS_ADMIN_TOKEN" | npx wrangler secret put ADMIN_TOKEN

echo "== 4) Worker 배포"
npx wrangler deploy

if [ -n "${CREWPASS_API:-}" ]; then
  echo "== 5) 공공 공고 적재"
  CREWPASS_API="$CREWPASS_API" CREWPASS_ADMIN_TOKEN="$CREWPASS_ADMIN_TOKEN" node scripts/push-jobs.mjs
else
  echo "== 5) 공공 공고는 배포 주소가 나오면 다음으로 적재하세요:"
  echo "   CREWPASS_API=https://crewpass-api.<서브도메인>.workers.dev CREWPASS_ADMIN_TOKEN=... node scripts/push-jobs.mjs"
fi
