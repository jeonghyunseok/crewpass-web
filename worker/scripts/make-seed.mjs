#!/usr/bin/env node
// 공공 수집 공고(dist/data/jobs.json) → seed.sql (D1 원격 적재용)
//
//   node scripts/make-seed.mjs
//   npx wrangler d1 execute crewpass-db --remote --file=./seed.sql
//
// 이미 있는 id 는 갱신하고, 소장 등록(inbound) 공고는 건드리지 않는다.

import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..");
const args = process.argv.slice(2);
const getArg = (name, fallback) => {
  const i = args.indexOf(name);
  return i >= 0 && args[i + 1] ? args[i + 1] : fallback;
};

// worker 가 crewpass-web/worker 일 수도, 형제 폴더일 수도 있다.
const webCandidates = [
  process.env.CREWPASS_WEB,
  resolve(root, ".."),
  resolve(root, "..", ".."),
  resolve(root, "..", "crewpass-web"),
].filter(Boolean);
const defaultSrc = (webCandidates.find((p) => existsSync(resolve(p, "dist", "data", "jobs.json"))) || resolve(root, "..", "crewpass-web")) + "/dist/data/jobs.json";
const src = resolve(root, getArg("--src", defaultSrc));
const out = resolve(root, getArg("--out", "seed.sql"));
const limit = Number(getArg("--limit", "0")) || 0;

const raw = JSON.parse(readFileSync(src, "utf8"));
const list = (Array.isArray(raw) ? raw : raw.jobs || []).slice(0, limit || undefined);

const q = (v) => (v === undefined || v === null ? "NULL" : `'${String(v).replace(/'/g, "''")}'`);
const n = (v) => (v === undefined || v === null || v === "" ? "NULL" : Number(v));

const cols = [
  "id", "source", "source_name", "source_url", "title", "company", "region", "sido", "region_label",
  "region_group", "trade", "employment_type", "work_kind", "headcount", "filled", "pay_type", "pay",
  "pay_min", "pay_max", "pay_text", "hourly_equiv", "minwage_ok", "contact", "description", "lat", "lng",
  "geo_label", "geo_precision", "posted_at", "deadline", "collected_at", "created_at", "status", "applications",
];

const now = new Date(Date.now() + 9 * 3600 * 1000).toISOString().slice(0, 19) + "+09:00";
const lines = [
  `-- 크루패스 공공 공고 시드 (${list.length}건) — ${src}`,
  "-- 생성: node scripts/make-seed.mjs",
  "-- D1 은 SQL BEGIN/COMMIT 을 받지 않는다. 각 INSERT 는 upsert 라 다시 돌려도 안전하다.",
];

for (const job of list) {
  if (!job || !job.id || !job.title) continue;
  const values = [
    q(job.id), q("eum"), q(job.source_name || "건설e음 · 건설근로자공제회"), q(job.source_url),
    q(job.title), q(job.company), q(job.region), q(job.sido || ""), q(job.region_label || ""),
    n(job.region_group ?? 0), q(job.trade || "기타"), q(job.employment_type), q(job.work_kind),
    n(job.headcount ?? 1), n(job.filled ?? 0), q(job.pay_type), n(job.pay_min), n(job.pay_min),
    n(job.pay_max ?? job.pay_min), q(job.pay_text), n(job.hourly_equiv), n(job.minwage_ok === false ? 0 : 1),
    q(job.contact), q(job.description), n(job.lat), n(job.lng), q(job.geo_label), q(job.geo_precision),
    q(job.posted_at), q(job.deadline), q(job.collected_at || now), q(now), q("open"), n(0),
  ];
  lines.push(
    `INSERT INTO jobs (${cols.join(", ")}) VALUES (${values.join(", ")})
  ON CONFLICT(id) DO UPDATE SET
    title = excluded.title, company = excluded.company, region = excluded.region, sido = excluded.sido,
    region_label = excluded.region_label, trade = excluded.trade, employment_type = excluded.employment_type,
    work_kind = excluded.work_kind, pay_type = excluded.pay_type, pay = excluded.pay, pay_min = excluded.pay_min,
    pay_max = excluded.pay_max, pay_text = excluded.pay_text, hourly_equiv = excluded.hourly_equiv,
    minwage_ok = excluded.minwage_ok, contact = excluded.contact, description = excluded.description,
    lat = excluded.lat, lng = excluded.lng, geo_label = excluded.geo_label, geo_precision = excluded.geo_precision,
    posted_at = excluded.posted_at, deadline = excluded.deadline, collected_at = excluded.collected_at;`,
  );
}
lines.push("");

writeFileSync(out, lines.join("\n"), "utf8");
console.log(JSON.stringify({ ok: true, out, jobs: list.length, bytes: Buffer.byteLength(lines.join("\n")) }, null, 1));
