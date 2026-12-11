#!/usr/bin/env node
// 크루패스 전국 좌표 데이터를 Worker 번들용 ES 모듈로 만든다.
// 원본: ../crewpass-web/data/regions.json (통계청 SGIS 중심점 + OpenStreetMap Nominatim, ODbL 1.0)
//
//   node scripts/build-regions.mjs
//   node scripts/build-regions.mjs --src ../crewpass-web/data/regions.json --out src/regions.js

import { readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..");

const args = process.argv.slice(2);
const getArg = (name, fallback) => {
  const i = args.indexOf(name);
  return i >= 0 && args[i + 1] ? args[i + 1] : fallback;
};

const src = resolve(root, getArg("--src", "../crewpass-web/data/regions.json"));
const out = resolve(root, getArg("--out", "src/regions.js"));

const raw = JSON.parse(readFileSync(src, "utf8"));
const round = (n) => Math.round(Number(n) * 1e5) / 1e5;

const data = {
  source: {
    districts: raw.source?.districts || "",
    stations: raw.source?.stations || "",
    note: raw.source?.note || "",
  },
  districts: (raw.districts || []).map((d) => ({
    name: d.name, short: d.short, sido: d.sido, lat: round(d.lat), lng: round(d.lng),
  })),
  cities: (raw.cities || []).map((c) => ({
    name: c.name, short: c.short, sido: c.sido, lat: round(c.lat), lng: round(c.lng),
  })),
  stations: (raw.stations || []).map((s) => ({ name: s.name, lat: round(s.lat), lng: round(s.lng) })),
};

const body = `// 자동 생성 파일 — 직접 고치지 말 것.
// 원본: projects/crewpass-web/data/regions.json (${data.districts.length}개 시·군·구, ${data.cities.length}개 시, ${data.stations.length}개 역)
// 다시 만들기: node scripts/build-regions.mjs
//
// 좌표 출처: 통계청 SGIS 기초자치단체 중심점 / OpenStreetMap Nominatim (ODbL 1.0)
// 거리는 시·군·구·역 중심점 기준의 '약' 값이다.

export const REGIONS = ${JSON.stringify(data)};

export default REGIONS;
`;

writeFileSync(out, body, "utf8");
console.log(JSON.stringify({
  ok: true, out,
  districts: data.districts.length, cities: data.cities.length, stations: data.stations.length,
  bytes: Buffer.byteLength(body),
}, null, 1));
