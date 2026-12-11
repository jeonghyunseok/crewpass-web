#!/usr/bin/env node
// 배포된 Worker 에 최신 공공 공고를 밀어 넣는다(운영자 토큰 필요).
//
//   CREWPASS_API=https://crewpass-api.<계정>.workers.dev \
//   CREWPASS_ADMIN_TOKEN=<ADMIN_TOKEN> \
//   node scripts/push-jobs.mjs [../crewpass-web/dist/data/jobs.json]
//
// 수집기(collector.py)가 만든 dist/data/jobs.json 을 그대로 쓰므로,
// 6시간 자동 수집 뒤 이 한 줄만 돌리면 실시간 API 도 최신이 된다.

import { existsSync, readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..");

const api = (process.env.CREWPASS_API || "").replace(/\/+$/, "");
const token = process.env.CREWPASS_ADMIN_TOKEN || process.env.ADMIN_TOKEN || "";
const webCandidates = [
  process.env.CREWPASS_WEB,
  resolve(root, ".."),
  resolve(root, "..", ".."),
  resolve(root, "..", "crewpass-web"),
].filter(Boolean);
const defaultFile = (webCandidates.find((p) => existsSync(resolve(p, "dist", "data", "jobs.json"))) || resolve(root, "..", "crewpass-web")) + "/dist/data/jobs.json";
const file = process.argv[2] || defaultFile;

if (!api || !token) {
  console.error("CREWPASS_API 와 CREWPASS_ADMIN_TOKEN 환경변수가 필요해요.");
  process.exit(1);
}

const raw = JSON.parse(readFileSync(file, "utf8"));
const jobs = Array.isArray(raw) ? raw : raw.jobs || [];
const CHUNK = 300;

let done = 0;
for (let i = 0; i < jobs.length; i += CHUNK) {
  const chunk = jobs.slice(i, i + CHUNK);
  const res = await fetch(`${api}/api/v1/admin/jobs/bulk`, {
    method: "POST",
    headers: { "content-type": "application/json", "x-admin-token": token },
    body: JSON.stringify({ jobs: chunk }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || !data.ok) {
    console.error(`실패 (${res.status})`, JSON.stringify(data).slice(0, 300));
    process.exit(1);
  }
  done += data.upserted || chunk.length;
  console.log(`  ${done}/${jobs.length} 적재`);
}

const health = await fetch(`${api}/api/v1/health`).then((r) => r.json()).catch(() => null);
console.log(JSON.stringify({ ok: true, pushed: done, public_jobs: health?.db?.counts }, null, 1));
