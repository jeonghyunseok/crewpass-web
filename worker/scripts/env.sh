#!/usr/bin/env bash
# 다른 스크립트가 source 해 쓰는 공용 환경.
# 이 작업 환경에는 node 가 기본 PATH 에 없어서, 설치해 둔 위치를 먼저 찾는다.

if [ -d /workspace/.local/node/bin ]; then
  case ":$PATH:" in
    *":/workspace/.local/node/bin:"*) ;;
    *) PATH="/workspace/.local/node/bin:$PATH" ;;
  esac
  export PATH
fi

if [ -z "${WRANGLER:-}" ]; then
  if command -v wrangler >/dev/null 2>&1; then
    WRANGLER="$(command -v wrangler)"
  elif [ -x /workspace/.local/npm-global/node_modules/.bin/wrangler ]; then
    WRANGLER="/workspace/.local/npm-global/node_modules/.bin/wrangler"
  elif [ -x "$(dirname "$0")/../node_modules/.bin/wrangler" ]; then
    WRANGLER="$(cd "$(dirname "$0")/.." && pwd)/node_modules/.bin/wrangler"
  else
    WRANGLER="npx wrangler"
  fi
fi
export WRANGLER
export WRANGLER_SEND_METRICS="${WRANGLER_SEND_METRICS:-false}"
