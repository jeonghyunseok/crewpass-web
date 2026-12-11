// 카톡·밴드 구인글 → 공고 필드 파서. projects/crewpass-web/static/tool.js localParse 와 같은 규칙.
// (POST /api/v1/jobs 에 text 만 보내도 제목·지역·공종·일당·연락처를 채워 넣는다.)

import { matchRegion } from "./search.js";
import { TRADES, TRADE_LABEL, TRADE_WAGE_NAME, WAGE_TABLE, MIN_WAGE_2026 } from "./taxonomy.js";

const pad = (n) => String(n).padStart(2, "0");

export function todayKst(now = new Date()) {
  const kst = new Date(now.getTime() + 9 * 60 * 60 * 1000);
  return { year: kst.getUTCFullYear(), month: kst.getUTCMonth() + 1, day: kst.getUTCDate() };
}

const ymd = (y, m, d) => `${y}-${pad(m)}-${pad(d)}`;

export function pickDate(text, today = todayKst()) {
  const t = String(text || "");
  let m = t.match(/(\d{1,2})\s*[/월.]\s*(\d{1,2})/);
  if (m) {
    const month = +m[1], day = +m[2];
    const year = month >= today.month ? today.year : today.year + 1;
    const d = new Date(Date.UTC(year, month - 1, day));
    if (!Number.isNaN(d.getTime()) && d.getUTCDate() === day) return ymd(year, month, day);
  }
  const rel = { 오늘: 0, 내일: 1, 모레: 2 };
  for (const [word, delta] of Object.entries(rel)) {
    if (t.includes(word)) {
      const d = new Date(Date.UTC(today.year, today.month - 1, today.day + delta));
      return ymd(d.getUTCFullYear(), d.getUTCMonth() + 1, d.getUTCDate());
    }
  }
  const wm = t.match(/([월화수목금토일])\s*요일/);
  if (wm) {
    const idx = "월화수목금토일".indexOf(wm[1]);
    const base = new Date(Date.UTC(today.year, today.month - 1, today.day));
    const weekday = (base.getUTCDay() + 6) % 7; // 0=월
    let ahead = (idx - weekday + 7) % 7;
    if (ahead === 0) ahead = 7;
    const d = new Date(Date.UTC(today.year, today.month - 1, today.day + ahead));
    return ymd(d.getUTCFullYear(), d.getUTCMonth() + 1, d.getUTCDate());
  }
  return "";
}

export function detectTradeKey(text) {
  const t = String(text || "");
  let best = null;
  for (const [key, , kws] of TRADES) {
    for (const kw of kws) {
      const i = t.indexOf(kw);
      if (i >= 0 && (best === null || i < best.i)) best = { i, key };
    }
  }
  return best ? best.key : "기타";
}

export function parseRecruitText(raw, today = todayKst()) {
  const text = String(raw || "").trim();
  const flat = text.replace(/\s+/g, " ");
  const regionHit = matchRegion(flat);
  let region = "", regionDetail = "";
  if (regionHit) {
    region = regionHit.name;
    if (regionHit.kind === "neighborhood" || regionHit.kind === "station") {
      regionDetail = String(regionHit.alias).replace("역", "");
    } else if (regionHit.kind === "district" && String(regionHit.name).includes(" ")) {
      regionDetail = String(regionHit.name).split(" ").pop().replace(/[구시]$/, "");
    }
  }

  const trade = detectTradeKey(flat);
  const tradeLabel = trade === "기타" ? "" : (TRADE_LABEL[trade] || trade);

  let headcount = 1;
  const hm = flat.match(/(\d{1,3})\s*(명|분|사람|인)/);
  if (hm) headcount = parseInt(hm[1], 10);

  let pay = null;
  let pm = flat.match(/일당\s*([\d,]+)\s*(만)?\s*원?/);
  if (pm) {
    const v = parseInt(pm[1].replace(/,/g, ""), 10);
    pay = pm[2] || v <= 100 ? v * 10000 : v;
  }
  if (pay === null) {
    pm = flat.match(/(\d{1,3}(?:\.\d)?)\s*만\s*원/);
    if (pm) pay = Math.round(parseFloat(pm[1]) * 10000);
  }
  if (pay === null) {
    pm = flat.match(/(\d{5,7})\s*원/);
    if (pm) pay = parseInt(pm[1], 10);
  }
  const payType = /시급|시간당/.test(flat) ? "시급" : "일급";

  let startTime = "";
  const tm = flat.match(/(\d{1,2})\s*[:시]\s*(\d{2})?/);
  if (tm) {
    const h = parseInt(tm[1], 10);
    if (h >= 0 && h <= 23) startTime = `${pad(h)}:${tm[2] || "00"}`;
  }

  let meeting = "", supplies = "", company = "";
  text.split(/\n+/).map((l) => l.trim()).filter(Boolean).forEach((line) => {
    if (!meeting && /집합|모임/.test(line)) {
      const parts = line.split(/집합|모임\s*/);
      const head = parts[0] || "";
      const tail = parts.slice(1).join("");
      const clean = (chunk) => String(chunk || "")
        .replace(/\d{1,2}\s*[:시]\s*\d{0,2}\s*(반)?\s*(까지|부터)?/, "")
        .split(/일당|현장|준비물|연락|010-|문의/)[0]
        .replace(/^[\s:,\-/]+/, "").replace(/[\s:,\-/]+$/, "");
      const candidates = [clean(tail.split("/")[0]), clean(head.split("/").pop())];
      for (const c of candidates) {
        if (c.length >= 2) { meeting = c; break; }
      }
    }
    if (!supplies && line.includes("준비물")) supplies = line.split("준비물")[1].replace(/^[\s:,\-]+/, "");
    if (!company && (line.includes("현장") || line.includes("공구"))) {
      const m = line.match(/(?:현장|공구)\s*[:\-]?\s*(.+)$/);
      if (m) company = m[1].split(/연락|문의|전화|010-/)[0].replace(/^[\s:,\-]+/, "").trim();
    }
  });

  const phone = flat.match(/01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}/);
  const contact = phone ? phone[0].replace(/[-\s.]/g, "-") : "";
  const workDate = pickDate(flat, today);
  const hourly = pay ? (payType === "일급" ? Math.round(pay / 8) : pay) : null;
  const place = regionDetail || (region ? region.split(" ").pop() : "");
  const title = [place || region || "현장", tradeLabel, `${headcount}명`].filter(Boolean).join(" ");
  const missing = [["날짜", workDate], ["지역", region], ["일당", pay], ["연락처", contact]]
    .filter((x) => !x[1]).map((x) => x[0]);

  return {
    raw: text,
    title,
    work_date: workDate,
    region,
    region_detail: regionDetail,
    trade,
    trade_label: tradeLabel,
    headcount,
    pay,
    pay_type: payType,
    hourly,
    minwage_ok: pay == null || hourly >= MIN_WAGE_2026,
    start_time: startTime,
    meeting,
    supplies,
    contact,
    company,
    market_wage_name: TRADE_WAGE_NAME[trade] || "보통인부",
    market_wage: WAGE_TABLE[TRADE_WAGE_NAME[trade] || "보통인부"] || null,
    missing,
  };
}
