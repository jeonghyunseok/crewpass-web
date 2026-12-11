#!/usr/bin/env bash
# 크루패스 Worker 최초 준비 — D1 데이터베이스를 만들고 database_id 를 wrangler.toml 에 넣는다.
#
#   npx wrangler login        # 또는 CLOUDFLARE_API_TOKEN / CLOUDFLARE_ACCOUNT_ID 환경변수
#   bash scripts/provision.sh
#
# 이미 database_id 가 들어 있으면 아무것도 하지 않는다(다시 돌려도 안전).
set -euo pipefail
cd "$(dirname "$0")/.."
. ./scripts/env.sh

PLACEHOLDER="00000000-0000-0000-0000-000000000000"
LOCATION="${CREWPASS_D1_LOCATION:-apac}"   # apac: 아시아(한국에서 가장 가깝다)

if grep -q "$PLACEHOLDER" wrangler.toml; then
  echo "== D1 데이터베이스 생성 (crewpass-db, $LOCATION)"
  OUT="$($WRANGLER d1 create crewpass-db --location "$LOCATION" 2>&1)" || { echo "$OUT"; exit 1; }
  echo "$OUT"
  ID="$(printf '%s' "$OUT" | grep -oE '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}' | head -1)"
  if [ -z "$ID" ]; then
    echo "database_id 를 찾지 못했어요. 위 출력의 database_id 를 wrangler.toml 에 직접 넣어 주세요."
    exit 1
  fi
  sed -i "s/$PLACEHOLDER/$ID/" wrangler.toml
  echo "== wrangler.toml 에 database_id=$ID 저장"
else
  echo "== D1 database_id 가 이미 설정돼 있어요. (건너뜀)"
fi

echo "== 스키마 적용"
$WRANGLER d1 execute crewpass-db --remote --file=./schema.sql
echo "== 준비 완료. 다음: CREWPASS_ADMIN_TOKEN=<토큰> bash scripts/deploy.sh"
