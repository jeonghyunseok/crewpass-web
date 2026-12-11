// 위치 해석·거리·검색 점수 — projects/crewpass-web 의 geo.py / matcher.py / static/app.js 와 같은 규칙.
// 좌표는 시·군·구·역 중심점이므로 거리는 '약' 값이다.

import { REGIONS } from "./regions.js";
import {
  NEIGHBORHOODS, SIDO_FULL, SIDO_LIST, TRADE_KEYWORDS, TRADE_LABEL, MIN_WAGE_2026,
} from "./taxonomy.js";

export const EARTH_RADIUS_KM = 6371.0088;

const norm = (s) => String(s || "").replace(/\s+/g, "");

export function haversine(lat1, lng1, lat2, lng2) {
  const toRad = (d) => (Number(d) * Math.PI) / 180;
  const p1 = toRad(lat1), p2 = toRad(lat2);
  const dphi = p2 - p1, dl = toRad(lng2 - lng1);
  const a = Math.sin(dphi / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
  return 2 * EARTH_RADIUS_KM * Math.asin(Math.sqrt(a));
}

export function distanceLabel(km) {
  if (km == null || !Number.isFinite(km)) return "";
  if (km < 1) return Math.round(km * 1000) + "m";
  if (km < 10) return km.toFixed(1) + "km";
  return Math.round(km) + "km";
}

export function sidoOf(region) {
  const head = String(region || "").split(" ")[0] || "";
  for (const s of SIDO_LIST) if (head.startsWith(s)) return s;
  return "";
}

// ------------------------------------------------------------------ 지역 인덱스
// 가장 긴 이름이 이긴다(성남시 분당구 > 성남시 > 성남).
function buildIndex() {
  const idx = [];
  for (const [hood, region] of Object.entries(NEIGHBORHOODS)) {
    idx.push({ alias: hood, name: region, kind: "neighborhood", detail: hood });
  }
  for (const st of REGIONS.stations || []) {
    const base = st.name.replace("역", "");
    const mapped = NEIGHBORHOODS[base];
    const near = nearestDistrict(st.lat, st.lng);
    idx.push({ alias: st.name, name: mapped || (near ? near.name : st.name), kind: "station", detail: base });
  }
  for (const d of REGIONS.districts || []) {
    idx.push({ alias: d.short, name: d.name, kind: "district", detail: String(d.short).split(" ").pop() });
    const parts = String(d.short).split(" ");
    if (parts.length >= 2) idx.push({ alias: parts[parts.length - 1], name: d.name, kind: "district", detail: parts[parts.length - 1] });
    const m = String(d.short).match(/^(.*?[시군])(.+[구군])$/);
    if (m) {
      idx.push({ alias: m[1], name: d.name, kind: "district", detail: m[2] });
      idx.push({ alias: m[1].replace(/[시군]$/, ""), name: d.name, kind: "district", detail: m[2] });
      idx.push({ alias: m[2], name: d.name, kind: "district", detail: m[2] });
    }
  }
  for (const c of REGIONS.cities || []) {
    idx.push({ alias: c.short, name: c.name, kind: "city", detail: String(c.short).replace(/시$/, "") });
    if (String(c.short).endsWith("시")) idx.push({ alias: String(c.short).slice(0, -1), name: c.name, kind: "city", detail: String(c.short).slice(0, -1) });
  }
  for (const s of SIDO_LIST) {
    idx.push({ alias: s, name: s, kind: "sido", detail: s });
    idx.push({ alias: SIDO_FULL[s], name: s, kind: "sido", detail: s });
  }
  return idx.filter((x) => x.alias && norm(x.alias).length >= 2)
    .sort((a, b) => norm(b.alias).length - norm(a.alias).length);
}

const INDEX = buildIndex();

export function matchRegion(text) {
  const q = norm(text);
  if (!q) return null;
  // 같은 이름이 광역시/경기 시에 겹친다: '경기'가 없으면 광역시로 본다.
  if (q.includes("광주") && !q.includes("경기") && !q.includes("광주시")) {
    return { name: "광주", alias: "광주", kind: "sido" };
  }
  for (const item of INDEX) {
    if (q.includes(norm(item.alias))) return { ...item };
  }
  return null;
}

export function regionMatches(jobRegion, wanted) {
  const a = norm(jobRegion), b = norm(wanted);
  if (!b) return true;
  if (!a) return false;
  if (a.startsWith(b) || b.startsWith(a)) return true;
  return b.length >= 2 && a.includes(b);
}

export function nearestDistrict(lat, lng) {
  let best = null, bestD = 1e9;
  for (const d of REGIONS.districts || []) {
    const dist = haversine(lat, lng, d.lat, d.lng);
    if (dist < bestD) { bestD = dist; best = d; }
  }
  return best;
}

function pointForName(name) {
  const n = norm(name);
  const d = (REGIONS.districts || []).find((x) => norm(x.name) === n);
  if (d) return { lat: d.lat, lng: d.lng };
  const c = (REGIONS.cities || []).find((x) => norm(x.name) === n);
  if (c) return { lat: c.lat, lng: c.lng };
  let best = null, bestLen = 0;
  for (const dd of REGIONS.districts || []) {
    if (norm(dd.name).startsWith(n) || n.startsWith(norm(dd.name))) {
      if (String(dd.name).length > bestLen) { best = dd; bestLen = String(dd.name).length; }
    }
  }
  return best ? { lat: best.lat, lng: best.lng } : null;
}

export function resolveRegion(text) {
  const hit = matchRegion(text);
  if (!hit) return null;
  let point = null;
  if (hit.kind === "station") {
    const st = (REGIONS.stations || []).find((s) => norm(s.name) === norm(hit.name) || norm(s.name) === norm(hit.alias));
    if (st) point = { lat: st.lat, lng: st.lng };
  }
  if (!point) point = pointForName(hit.name);
  if (!point) return null;
  const alias = String(hit.alias || "");
  const name = String(hit.name || "");
  return {
    lat: point.lat,
    lng: point.lng,
    label: alias && norm(alias) !== norm(name) && norm(alias).length < norm(name).length + 6
      ? `${alias} (${name})` : name,
    kind: hit.kind,
    district: name,
    precision: hit.kind === "station" ? "역 위치" : hit.kind === "sido" ? "시·도 중심" : "시·군·구 중심",
  };
}

// ---------------------------------------------------------------- 질의 해석
export function parseQuery(q) {
  const text = String(q || "").trim();
  const lowered = norm(text);
  const out = {
    query: text, region_key: "", region_city: "", region_kind: "",
    trade: "", min_daily: null, kind: "", daily_only: false, radius_km: null,
    when: "",
  };
  const hit = matchRegion(text);
  if (hit) {
    out.region_city = hit.name;
    out.region_key = hit.alias || hit.name;
    out.region_kind = hit.kind || "";
  }
  for (const [kw, key] of TRADE_KEYWORDS) {
    if (lowered.includes(kw)) { out.trade = key; break; }
  }
  let m = lowered.match(/(\d{1,3}(?:\.\d)?)\s*만/);
  if (m) out.min_daily = Math.round(parseFloat(m[1]) * 10000);
  else {
    m = lowered.match(/일당\s*(\d{5,7})/);
    if (m) out.min_daily = parseInt(m[1], 10);
  }
  out.daily_only = ["노가다", "일당", "일용", "하루", "당일", "출역"].some((w) => lowered.includes(w));
  if (["단기", "기간제", "한달", "몇일", "일수"].some((w) => lowered.includes(w))) out.kind = "단기";
  else if (out.daily_only) out.kind = "일용";
  const rm = lowered.match(/반경(\d{1,3})(?:km|킬로)/) || lowered.match(/(\d{1,3})(?:km|킬로)(?:이내|안|내)/);
  if (rm) out.radius_km = parseFloat(rm[1]);
  if (lowered.includes("오늘")) out.when = "오늘";
  else if (lowered.includes("내일")) out.when = "내일";
  else if (lowered.includes("모레")) out.when = "모레";
  return out;
}

export function summaryLine(parsed) {
  const bits = [];
  if (parsed.region_key) bits.push(`지역 ${parsed.region_key}`);
  if (parsed.trade) bits.push(`공종 ${TRADE_LABEL[parsed.trade] || parsed.trade}`);
  if (parsed.min_daily) bits.push(`일당 ${Number(parsed.min_daily).toLocaleString("ko-KR")}원 이상`);
  if (parsed.kind) bits.push(`${parsed.kind}만`);
  return bits.length ? bits.join(" · ") : "조건 없이 가까운 공고";
}

export function dailyAmount(job) {
  const pay = Number(job.pay_min || job.pay || 0);
  if (!pay) return null;
  const t = job.pay_type || "";
  if (t === "일급") return pay;
  if (t.startsWith("시급")) return pay * 8;
  if (t === "월급") return Math.round((pay / 209) * 8);
  return null;
}

// 일용근로소득 세후 — tool_engine.daily_tax 와 동일
export function dailyTax(dayPay) {
  const pay = Math.max(0, Math.round(Number(dayPay) || 0));
  const taxable = Math.max(0, pay - 150000);
  let income = Math.floor((taxable * 0.06 * 0.45) / 1000) * 1000;
  if (income < 1000) income = 0;
  const local = Math.floor(income * 0.1);
  return { day_pay: pay, taxable, income_tax: income, local_tax: local, total_tax: income + local, net: pay - income - local };
}

const CONSTRUCTION_HINTS = ["건설", "현장", "공사", "공구", "타설", "골조", "신축", "증축", "철거", "토목", "조경", "도급", "하도급", "안전"];
const FACTORY_HINTS = ["생산", "제조", "공장", "포장", "조립"];

// 공고 목록 → 조건 필터 + 점수 + 거리. 정적 검색 엔진(app.js scoreJobs)과 같은 규칙.
export function scoreJobs(rows, parsed, anchor, radiusKm, nowMs = Date.now()) {
  const out = [];
  for (const job of rows) {
    if (job.minwage_ok === 0 || job.minwage_ok === false) continue;
    if (job.deadline) {
      const d = Date.parse(String(job.deadline) + "T23:59:59+09:00");
      if (Number.isFinite(d) && d < nowMs - 86400000) continue;
    }
    if (parsed.region_city && !regionMatches(job.region || "", parsed.region_city)) continue;
    if (parsed.trade && job.trade !== parsed.trade && !String(job.title || "").includes(parsed.trade)) continue;
    const daily = job.daily_amount != null ? job.daily_amount : dailyAmount(job);
    if (parsed.min_daily && (!daily || daily < parsed.min_daily)) continue;
    if (parsed.daily_only && job.employment_type && !["일용직", "미표기"].includes(job.employment_type)) continue;
    const kind = job.work_kind || "상용";
    if (parsed.kind && kind !== parsed.kind) continue;

    let distance = null, sameArea = false;
    if (anchor) {
      const district = anchor.district || "";
      if (district && String(job.region || "").startsWith(district)) { sameArea = true; distance = 0; }
      else {
        if (job.lat == null || job.lng == null) continue;
        distance = haversine(anchor.lat, anchor.lng, job.lat, job.lng);
        if (radiusKm && distance > radiusKm) continue;
      }
    }

    let score = 50;
    const why = [];
    if (parsed.trade && job.trade === parsed.trade) { score += 22; why.push(`${TRADE_LABEL[parsed.trade] || parsed.trade} 공종`); }
    if (kind === "일용") score += 18;
    else if (kind === "단기") score += 6;
    const title = String(job.title || "");
    if (CONSTRUCTION_HINTS.some((h) => title.includes(h))) score += 8;
    else if (FACTORY_HINTS.some((h) => title.includes(h))) score -= 6;
    if (job.source === "inbound") { score += 10; why.push("인력소 직접 등록"); }
    if (job.posted_at) {
      const posted = Date.parse(String(job.posted_at) + "T00:00:00+09:00");
      if (Number.isFinite(posted) && (nowMs - posted) / 86400000 <= 3) { score += 6; why.push("최근 등록"); }
    }
    if (daily) score += Math.min(8, daily / 30000);
    if (job.sponsored) { score += 25; why.unshift("추천 슬롯"); }
    if (sameArea) score += 40;
    else if (distance != null) {
      if (distance <= 2) score += 34;
      else if (distance <= 5) score += 26;
      else if (distance <= 10) score += 18;
      else if (distance <= 20) score += 10;
      else score += 2;
    }
    out.push({
      ...job,
      distance_km: distance == null ? null : Math.round(distance * 10) / 10,
      distance_label: distanceLabel(distance),
      same_area: sameArea,
      why: why.filter((w) => !w.startsWith("일당")).slice(0, 3),
      _score: Math.round(score * 100) / 100,
    });
  }
  out.sort((a, b) => {
    // 1) 상단 추천(스폰서) → 2) 거리 → 3) 점수
    if (!!b.sponsored !== !!a.sponsored) return (b.sponsored ? 1 : 0) - (a.sponsored ? 1 : 0);
    if (anchor) {
      const da = a.distance_km == null ? 9e9 : a.distance_km;
      const db = b.distance_km == null ? 9e9 : b.distance_km;
      if (da !== db) return da - db;
    }
    return b._score - a._score;
  });
  return out;
}

const present = (v) => v !== undefined && v !== null && String(v).trim() !== "" && Number.isFinite(Number(v));

export function makeAnchor({ lat, lng, near } = {}) {
  const latN = Number(lat), lngN = Number(lng);
  if (present(lat) && present(lng)) {
    const nearD = nearestDistrict(latN, lngN);
    return {
      lat: latN, lng: lngN,
      label: `내 위치(${nearD ? nearD.name : "현재 위치"} 인근)`,
      kind: "gps",
      district: nearD ? nearD.name : "",
      precision: "GPS",
    };
  }
  if (near) {
    const hit = resolveRegion(near);
    if (hit) return hit;
  }
  return null;
}

export function minWageOk(pay, payType) {
  if (!pay) return true;
  const hourly = payType === "시급" || String(payType || "").startsWith("시급") ? Number(pay) : Math.round(Number(pay) / 8);
  return hourly >= MIN_WAGE_2026;
}
