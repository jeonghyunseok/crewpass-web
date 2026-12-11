#!/usr/bin/env bash
# 크루패스 GitHub Pages 배포 (0원)
#   - main : 소스
#   - gh-pages : 정적 빌드 결과(dist)
# 사용: scripts/deploy_pages.sh [저장소]   (기본 jeonghyunseok/crewpass-web)
set -euo pipefail

REPO="${1:-jeonghyunseok/crewpass-web}"
OWNER="${REPO%%/*}"
NAME="${REPO##*/}"
BASE="/${NAME}"
PUBLIC="https://${OWNER}.github.io/${NAME}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "== 1) 정적 빌드 (base=${BASE})"
python3 scripts/build_static.py --base-path "$BASE" --public-base "$PUBLIC"

echo "== 2) main 브랜치 push"
git push -u origin main

echo "== 3) gh-pages 브랜치 구성 (dist → 새 커밋)"
WORK="$(mktemp -d)"
cp -r dist/. "$WORK/"
cd "$WORK"
git init -q -b gh-pages
git config user.email "jhs92043@gmail.com"
git config user.name "jeonghyunseok"
git add -A
git commit -q -m "deploy: 크루패스 정적 빌드 $(date +%Y-%m-%dT%H:%M:%S%z)"
git remote add origin "https://github.com/${REPO}.git"
git push -f origin gh-pages

echo "== 4) 결과"
echo "라이브(활성화 후): ${PUBLIC}/"
echo "확인: gh api repos/${REPO}/pages --jq .html_url"
