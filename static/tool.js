// 크루패스 소장 툴 — 붙여넣기 → 카드/출역표/노임표/지급명세서 → (서버 모드) 공개 게시
// 서버(Flask) 모드와 정적(GitHub Pages) 모드 양쪽에서 동작한다.
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const STATIC = !!window.CREWPASS_STATIC;
  const BASE = (window.CREWPASS_BASE || "").replace(/\/$/, "");
  // 실시간 서버(Cloudflare Workers + D1)가 연결돼 있으면 공개 게시가 실제 DB에 저장된다.
  const apiClient = () => (window.CrewPassAPI && window.CrewPassAPI.enabled() ? window.CrewPassAPI : null);
  const state = { parsed: null, card: "", checklist: [], payroll: null, receipt: "", tax: null };

  const fmt = (n) => (n || n === 0 ? Number(n).toLocaleString("ko-KR") : "-");
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const dateLabel = (iso) => {
    if (!iso) return "";
    const d = new Date(iso + "T00:00:00");
    if (isNaN(d)) return iso;
    return `${d.getMonth() + 1}/${d.getDate()}(${"일월화수목금토"[d.getDay()]})`;
  };

  // ---------------- 일용근로소득 세금 ----------------
  function dailyTax(pay) {
    const p = Number(pay) || 0;
    const taxable = Math.max(0, p - 150000);
    let income = Math.floor((taxable * 0.06 * 0.45) / 1000) * 1000;
    if (income < 1000) income = 0;
    const local = Math.floor(income * 0.1);
    return { taxable: taxable, income_tax: income, local_tax: local, total_tax: income + local, net: p - income - local };
  }

  // ---------------- 정적 모드용 로컬 파서 ----------------
  const TRADES = [
    ["철근", "철근", ["철근", "배근"]], ["형틀", "형틀·목공", ["형틀", "유로폼", "거푸집", "목공", "경량목"]],
    ["콘크리트", "콘크리트", ["콘크리트", "타설", "레미콘", "다짐"]], ["방수", "방수", ["방수", "우레탄", "에폭시", "도막"]],
    ["타일", "타일", ["타일", "줄눈"]], ["조적", "조적", ["조적", "벽돌", "블록", "쌓기"]], ["미장", "미장", ["미장", "견출"]],
    ["도장", "도장·도배", ["도장", "페인트", "도배", "락카"]], ["설비", "설비·배관", ["설비", "배관", "공조", "냉동", "보일러", "위생"]],
    ["전기", "전기", ["전기", "배선", "조명", "분전", "수변전"]], ["용접", "용접", ["용접", "알곤", "판금", "티그"]],
    ["비계", "비계", ["비계", "동바리", "강관"]], ["신호수", "신호수", ["신호수", "유도원", "교통정리"]],
    ["안전", "안전관리", ["안전관리", "안전감시", "안전순찰", "관제"]],
    ["장비", "장비기사", ["지게차", "굴삭기", "포크레인", "크레인", "호이스트", "운전원"]],
    ["보통인부", "보통인부", ["보통인부", "잡부", "인부", "보조", "노무", "단순노무"]],
    ["미화", "미화·청소", ["미화", "청소", "환경미화"]], ["물류", "상하차·물류", ["상하차", "물류", "택배", "창고"]]
  ];
  const TRADE_LABEL = Object.fromEntries(TRADES.map((t) => [t[0], t[1]]));
  const TRADE_WAGE = { "철근": "철근공", "형틀": "형틀목공", "콘크리트": "콘크리트공", "방수": "방수공", "타일": "타일공", "조적": "조적공", "미장": "미장공", "도장": "도장공", "설비": "배관공", "전기": "내선전공", "용접": "용접공", "비계": "비계공" };
  const WAGE_TABLE = window.CREWPASS_WAGES || {};
  const MIN_WAGE = window.CREWPASS_MIN_WAGE || 10320;
  const NEIGHBORHOODS = { "미사": "경기 하남시", "감일": "경기 하남시", "덕풍": "경기 하남시", "신장": "경기 하남시", "풍산": "경기 하남시", "망월": "경기 하남시", "판교": "경기 성남시 분당구", "분당": "경기 성남시 분당구", "정자": "경기 성남시 분당구", "야탑": "경기 성남시 분당구", "별내": "경기 남양주시", "다산": "경기 남양주시", "잠실": "서울 송파구", "천호": "서울 강동구", "길동": "서울 강동구", "고덕": "서울 강동구" };
  let REGIONS = null;

  async function loadRegions() {
    if (REGIONS || !STATIC) return REGIONS;
    try { REGIONS = await fetch(BASE + "/data/regions.json").then((r) => r.json()); } catch (e) { REGIONS = { districts: [], cities: [], stations: [] }; }
    return REGIONS;
  }

  function matchRegion(text) {
    const q = String(text || "").replace(/\s+/g, "");
    if (!q) return null;
    let best = null;
    const offer = (alias, name, kind, detail) => {
      const a = String(alias || "").replace(/\s+/g, "");
      if (a.length < 2 || q.indexOf(a) < 0) return;
      if (!best || a.length > best.len) best = { len: a.length, name: name, kind: kind, detail: detail || alias };
    };
    Object.keys(NEIGHBORHOODS).forEach((h) => offer(h, NEIGHBORHOODS[h], "neighborhood", h));
    (REGIONS.districts || []).forEach((d) => {
      offer(d.short, d.name, "district", String(d.short).split(" ").pop());
      const parts = String(d.short).split(" ");
      if (parts.length >= 2) offer(parts[parts.length - 1], d.name, "district", parts[parts.length - 1]);
      const m = String(d.short).match(/^(.*?[시군])(.+[구군])$/);
      if (m) { offer(m[1], d.name, "district", m[2]); offer(m[1].replace(/[시군]$/, ""), d.name, "district", m[2]); offer(m[2], d.name, "district", m[2]); }
    });
    (REGIONS.cities || []).forEach((c) => {
      offer(c.short, c.name, "city", String(c.short).replace(/시$/, ""));
      if (String(c.short).endsWith("시")) offer(String(c.short).slice(0, -1), c.name, "city", String(c.short).slice(0, -1));
    });
    ["서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기", "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주"].forEach((s) => offer(s, s, "sido", s));
    if (!best) return null;
    return { name: best.name, alias: best.detail, kind: best.kind };
  }

  const ymd = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

  function pickDate(text, today) {
    const t = String(text || "");
    let m = t.match(/(\d{1,2})\s*[/월.]\s*(\d{1,2})/);
    if (m) {
      const month = +m[1], day = +m[2];
      const year = month >= today.getMonth() + 1 ? today.getFullYear() : today.getFullYear() + 1;
      const d = new Date(year, month - 1, day);
      if (!isNaN(d.getTime()) && d.getDate() === day) return ymd(d);
    }
    const rel = { "오늘": 0, "내일": 1, "모레": 2 };
    for (const [word, delta] of Object.entries(rel)) {
      if (t.indexOf(word) >= 0) { const d = new Date(today); d.setDate(d.getDate() + delta); return ymd(d); }
    }
    const wm = t.match(/([월화수목금토일])\s*요일/);
    if (wm) {
      const idx = "월화수목금토일".indexOf(wm[1]);
      const d = new Date(today);
      let ahead = (idx - ((d.getDay() + 6) % 7) + 7) % 7;
      if (ahead === 0) ahead = 7;
      d.setDate(d.getDate() + ahead);
      return ymd(d);
    }
    return "";
  }

  function localParse(raw) {
    const text = String(raw || "").trim();
    const flat = text.replace(/\s+/g, " ");
    const today = new Date();
    const regionHit = matchRegion(flat);
    let region = "", regionDetail = "";
    if (regionHit) {
      region = regionHit.name;
      if (regionHit.kind === "neighborhood" || regionHit.kind === "station") regionDetail = String(regionHit.alias).replace("역", "");
      else if (regionHit.kind === "district" && regionHit.name.indexOf(" ") > 0) regionDetail = String(regionHit.name).split(" ").pop().replace(/[구시]$/, "");
    }
    let trade = "기타";
    let bestIdx = null;
    TRADES.forEach(([key, , kws]) => kws.forEach((kw) => {
      const i = flat.indexOf(kw);
      if (i >= 0 && (bestIdx === null || i < bestIdx)) bestIdx = i, trade = key;
    }));

    let headcount = 1;
    const hm = flat.match(/(\d{1,3})\s*(명|분|사람|인)/);
    if (hm) headcount = parseInt(hm[1], 10);

    let pay = null;
    let pm = flat.match(/일당\s*([\d,]+)\s*(만)?\s*원?/);
    if (pm) { const v = parseInt(pm[1].replace(/,/g, ""), 10); pay = (pm[2] || v <= 100) ? v * 10000 : v; }
    if (pay === null) { pm = flat.match(/(\d{1,3}(?:\.\d)?)\s*만\s*원/); if (pm) pay = Math.round(parseFloat(pm[1]) * 10000); }
    if (pay === null) { pm = flat.match(/(\d{5,7})\s*원/); if (pm) pay = parseInt(pm[1], 10); }
    let payType = /시급|시간당/.test(flat) ? "시급" : "일급";

    let startTime = "";
    const tm = flat.match(/(\d{1,2})\s*[:시]\s*(\d{2})?/);
    if (tm) { const h = parseInt(tm[1], 10); if (h >= 0 && h <= 23) startTime = String(h).padStart(2, "0") + ":" + (tm[2] || "00"); }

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
      if (!supplies && line.indexOf("준비물") >= 0) supplies = line.split("준비물")[1].replace(/^[\s:,\-]+/, "");
      if (!company && (line.indexOf("현장") >= 0 || line.indexOf("공구") >= 0)) {
        const m = line.match(/(?:현장|공구)\s*[:\-]?\s*(.+)$/);
        if (m) company = m[1].split(/연락|문의|전화|010-/)[0].replace(/^[\s:,\-]+/, "").trim();
      }
    });
    const phone = flat.match(/01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}/);
    const contact = phone ? phone[0].replace(/[-.\s]/g, "-") : "";
    const workDate = pickDate(flat, today);
    const hourly = pay ? (payType === "일급" ? Math.round(pay / 8) : pay) : null;
    const label = trade === "기타" ? "" : TRADE_LABEL[trade];
    const place = regionDetail || (region ? region.split(" ").pop() : "");
    const title = [place || region || "현장", label, headcount + "명"].filter(Boolean).join(" ");
    const missing = [["날짜", workDate], ["지역", region], ["일당", pay], ["연락처", contact]].filter((x) => !x[1]).map((x) => x[0]);
    return {
      raw: text, title: title, work_date: workDate, region: region, region_detail: regionDetail,
      trade: trade, trade_label: label, headcount: headcount, pay: pay, pay_type: payType,
      hourly: hourly, minwage_ok: !pay || (hourly >= MIN_WAGE), start_time: startTime,
      meeting: meeting, supplies: supplies, contact: contact, company: company,
      market_wage_name: TRADE_WAGE[trade] || "보통인부", market_wage: WAGE_TABLE[TRADE_WAGE[trade] || "보통인부"] || null,
      missing: missing
    };
  }

  function fmtDate(iso) {
    if (!iso) return "";
    const d = new Date(iso + "T00:00:00");
    if (isNaN(d)) return iso;
    return `${d.getMonth() + 1}/${d.getDate()}(${"일월화수목금토"[d.getDay()]})`;
  }

  function buildCardLocal(p, poster) {
    const head = `[${p.region_detail || (p.region ? p.region.split(" ").pop() : "현장")}] ${p.trade_label || "일용"} ${p.headcount}명`;
    const lines = [head];
    if (p.work_date) lines.push(`· 날짜 ${fmtDate(p.work_date)}` + (p.start_time ? ` ${p.start_time} 시작` : ""));
    if (p.pay) lines.push(`· ${p.pay_type === "일급" ? "일당" : "시급"} ${fmt(p.pay)}원` + (p.pay_type === "일급" ? " (8시간 기준)" : ""));
    if (p.meeting) lines.push(`· 집합 ${p.meeting}`);
    if (p.supplies) lines.push(`· 준비물 ${p.supplies}`);
    if (p.pay && p.pay_type === "일급") {
      const t = dailyTax(p.pay);
      if (t.total_tax) lines.push(`· 세후 ${fmt(t.net)}원 (소득세·지방세 ${fmt(t.total_tax)}원)`);
    }
    if (p.contact) lines.push(`· 문의 ${p.contact}`);
    if (poster) lines.push(`· 올린 곳 ${poster}`);
    lines.push("");
    lines.push("출처: 크루패스에서 만든 카드");
    return lines.join("\n");
  }

  function checklistLocal(p) {
    const n = Math.max(1, parseInt(p.headcount, 10) || 1);
    return Array.from({ length: n }, (_, i) => ({ no: i + 1 }));
  }

  function payrollLocal(p) {
    const pay = parseInt(p.pay, 10) || 0;
    const n = Math.max(1, parseInt(p.headcount, 10) || 1);
    const rows = [];
    let totalPay = 0, totalIncome = 0, totalLocal = 0, totalNet = 0;
    for (let i = 1; i <= n; i++) {
      const t = dailyTax(pay);
      rows.push({ no: i, name: "", gongsu: 1, amount: pay, income_tax: t.income_tax, local_tax: t.local_tax, net: t.net });
      totalPay += pay; totalIncome += t.income_tax; totalLocal += t.local_tax; totalNet += t.net;
    }
    const tax = dailyTax(pay);
    const market = p.market_wage || 0;
    return {
      rows: rows, tax: tax, total_gongsu: n, total_pay: totalPay, per_day: pay, headcount: n,
      total_income_tax: totalIncome, total_local_tax: totalLocal, total_net: totalNet,
      market_wage: market, market_wage_name: p.market_wage_name || "",
      market_pct: market && pay ? Math.round((pay / market) * 100) : null,
      minwage_hourly: MIN_WAGE, minwage_day: MIN_WAGE * 8, minwage_ok: p.minwage_ok
    };
  }

  function receiptLocal(p) {
    const pr = payrollLocal(p);
    const lines = [`[일용 노임 지급 명세] ${fmtDate(p.work_date)} ${p.region || ""} ${p.trade_label || "일용"}`.trim()];
    if (p.company) lines.push("현장: " + p.company);
    lines.push("", "번호 | 이름 | 공수 | 일당 | 지급액(세전) | 소득세 | 지방소득세 | 실수령");
    pr.rows.forEach((r) => lines.push(`${r.no} | ${r.name || ""} | ${r.gongsu} | ${fmt(pr.per_day)} | ${fmt(r.amount)} | ${fmt(r.income_tax)} | ${fmt(r.local_tax)} | ${fmt(r.net)}`));
    lines.push("", `합계: ${pr.rows.length}명 / ${pr.total_gongsu}공수 / 세전 ${fmt(pr.total_pay)}원`);
    lines.push(`세후 예상: ${fmt(pr.total_net)}원 (소득세 ${fmt(pr.total_income_tax)} + 지방소득세 ${fmt(pr.total_local_tax)})`);
    lines.push("", "* 일용근로소득: (일급-15만원)×6%×45%, 1,000원 미만 절사 · 지방소득세 10%", "* 예상 금액입니다. 실제 공제는 신고 내용에 따라 달라질 수 있습니다.");
    return lines.join("\n");
  }

  // ---------------- 빌드 ----------------
  async function build() {
    const text = $("raw").value.trim();
    if (!text) { $("parseInfo").innerHTML = '<p class="notice warn">구인글을 먼저 붙여넣어 주세요.</p>'; return; }
    if (STATIC) {
      await loadRegions();
      const p = localParse(text);
      state.parsed = p;
      state.card = buildCardLocal(p, $("poster").value.trim());
      state.checklist = checklistLocal(p);
      state.payroll = payrollLocal(p);
      state.receipt = receiptLocal(p);
      state.tax = dailyTax(p.pay);
      render();
      return;
    }
    try {
      const res = await fetch("/api/v1/tool/preview", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: text, poster: $("poster").value.trim() })
      });
      const data = await res.json();
      if (!data.ok) throw new Error("preview failed");
      state.parsed = data.parsed;
      state.card = data.card;
      state.checklist = data.checklist;
      state.payroll = data.payroll;
      state.receipt = data.receipt;
      state.tax = data.payroll.tax;
      render();
    } catch (e) {
      $("parseInfo").innerHTML = '<p class="notice warn">만들지 못했어요. 잠시 뒤 다시 시도해 주세요.</p>';
    }
  }

  function chip(label, value, tone) {
    if (!value) return "";
    return `<span class="badge ${tone || ""}" style="margin:2px 4px 2px 0;">${esc(label)} ${esc(String(value))}</span>`;
  }

  function render() {
    const p = state.parsed;
    if (!p) return;
    $("resultHint").textContent = p.headcount + "명 · " + (p.trade_label || "일용");

    let info = '<div class="row" style="gap:4px;margin-top:12px;">';
    info += chip("날짜", dateLabel(p.work_date), "trade");
    info += chip("지역", p.region, "trade");
    info += chip("공종", p.trade_label || "미분류");
    info += chip("인원", p.headcount + "명");
    info += chip("일당", p.pay ? fmt(p.pay) + "원" : "");
    info += chip("연락", p.contact);
    info += "</div>";
    if (p.missing && p.missing.length) info += `<p class="notice warn">빠진 항목: ${esc(p.missing.join(", "))}. 아래에서 직접 채워 주세요.</p>`;
    const minDay = state.payroll ? state.payroll.minwage_day : MIN_WAGE * 8;
    if (p.pay && !p.minwage_ok) info += `<p class="notice warn">일당 ${fmt(p.pay)}원은 8시간 기준 최저임금(${fmt(minDay)}원)보다 낮아 게시할 수 없어요.</p>`;
    else if (p.pay) info += `<p class="notice ok">최저임금 기준을 넘어요 (시간급 환산 ${fmt(p.hourly)}원).</p>`;
    $("parseInfo").innerHTML = info;

    $("cardText").textContent = state.card;

    // 세후
    const t = state.tax || dailyTax(p.pay);
    if (p.pay) {
      $("taxBox").hidden = false;
      $("taxNet").textContent = fmt(t.net) + "원";
      $("taxPay").textContent = fmt(p.pay) + "원";
      $("taxIncome").textContent = fmt(t.income_tax) + "원";
      $("taxLocal").textContent = fmt(t.local_tax) + "원";
      $("taxRate").textContent = p.pay ? ((t.total_tax / p.pay) * 100).toFixed(2) + "%" : "-";
    } else {
      $("taxBox").hidden = true;
    }

    // 출역표
    let rows = '<thead><tr><th>#</th><th>이름</th><th>연락처</th><th>출역</th><th>공수</th><th>서명</th></tr></thead><tbody>';
    state.checklist.forEach((r) => {
      rows += `<tr><td>${r.no}</td><td style="width:22%"></td><td style="width:28%"></td><td>☐</td><td></td><td></td></tr>`;
    });
    rows += "</tbody>";
    $("checkTable").innerHTML = rows;

    // 노임표
    const pr = state.payroll;
    let pay = `<thead><tr><th>#</th><th>이름</th><th class="num">공수</th><th class="num">세전</th><th class="num">세후</th></tr></thead><tbody>`;
    pr.rows.forEach((r) => {
      pay += `<tr><td>${r.no}</td><td></td><td class="num">${r.gongsu}</td><td class="num">${fmt(r.amount)}</td><td class="num">${fmt(r.net)}</td></tr>`;
    });
    pay += `<tr class="total"><td colspan="2">합계 ${pr.rows.length}명</td><td class="num">${pr.total_gongsu}</td><td class="num">${fmt(pr.total_pay)}원</td><td class="num">${fmt(pr.total_net)}원</td></tr></tbody>`;
    $("payTable").innerHTML = pay;

    let note = `일당 ${fmt(pr.per_day)}원 × ${pr.total_gongsu}공수 = ${fmt(pr.total_pay)}원. 세후 예상 ${fmt(pr.total_net)}원.`;
    if (pr.market_wage) note += ` ${pr.market_wage_name} 시중노임 ${fmt(pr.market_wage)}원의 ${pr.market_pct}% 수준이에요.`;
    note += ` 2026년 최저임금 시간급 ${fmt(pr.minwage_hourly)}원 기준.`;
    $("payNote").textContent = note;

    $("receiptText").textContent = state.receipt;

    ["title", "region", "trade", "pay", "headcount", "contact"].forEach((key) => {
      const el = $("f-" + key);
      if (!el) return;
      if (el.value === "" || el.dataset.auto === "1") { el.value = p[key] == null ? "" : p[key]; el.dataset.auto = "1"; }
    });
    const publishBoxEl = $("publishBox");
    if (publishBoxEl) publishBoxEl.hidden = false;
    const staticNoteEl = $("staticNote");
    if (staticNoteEl) staticNoteEl.hidden = !!apiClient() || !STATIC;
    drawCard();
  }

  // ---------------- 카드 PNG (실제 Canvas 렌더링) ----------------
  function roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r);
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r);
    ctx.lineTo(x, y + r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
  }

  function wrap(ctx, text, maxWidth) {
    const out = [];
    let line = "";
    for (const ch of String(text)) {
      if (ctx.measureText(line + ch).width > maxWidth && line) { out.push(line); line = ch; }
      else line += ch;
    }
    out.push(line);
    return out;
  }

  function drawCard() {
    const canvas = $("cardCanvas");
    if (!canvas || !state.parsed) return;
    const p = state.parsed;
    const W = 1080, H = 1180;
    canvas.width = W; canvas.height = H;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#ffffff"; ctx.fillRect(0, 0, W, H);
    // 상단 브랜드 바
    const grad = ctx.createLinearGradient(0, 0, W, 260);
    grad.addColorStop(0, "#111214"); grad.addColorStop(1, "#243049");
    ctx.fillStyle = grad; ctx.fillRect(0, 0, W, 300);
    ctx.fillStyle = "#ffffff"; ctx.textBaseline = "top";
    ctx.font = '900 34px "Noto Sans KR", system-ui, sans-serif';
    ctx.fillText("크루패스", 64, 48);
    ctx.font = '600 24px "Noto Sans KR", system-ui, sans-serif';
    ctx.fillStyle = "#c3c8d2";
    ctx.fillText("건설 일용 구인 카드", 64, 96);
    // 지역 뱃지
    const place = p.region_detail || (p.region ? p.region.split(" ").pop() : "");
    if (place) {
      ctx.font = '800 28px "Noto Sans KR", system-ui, sans-serif';
      const tw = ctx.measureText(place).width + 44;
      ctx.fillStyle = "#1f5eff"; roundRect(ctx, 64, 158, tw, 58, 29); ctx.fill();
      ctx.fillStyle = "#ffffff"; ctx.fillText(place, 86, 172);
    }
    // 공종·인원
    ctx.fillStyle = "#ffffff";
    ctx.font = '900 54px "Noto Sans KR", system-ui, sans-serif';
    ctx.fillText(`${p.trade_label || "일용"} ${p.headcount}명`, 64, 236);

    let y = 344;
    const row = (label, value, strong) => {
      if (!value) return;
      ctx.font = '700 28px "Noto Sans KR", system-ui, sans-serif';
      ctx.fillStyle = "#8a909a";
      ctx.fillText(label, 64, y + 4);
      ctx.font = `${strong ? "900" : "800"} ${strong ? 40 : 34}px "Noto Sans KR", system-ui, sans-serif`;
      ctx.fillStyle = strong ? "#0f7b5a" : "#111214";
      const lines = wrap(ctx, value, W - 64 - 180);
      lines.forEach((ln, i) => ctx.fillText(ln, 200, y + (strong ? 0 : 2) + i * 44));
      y += Math.max(58, lines.length * 44 + 18);
    };
    if (p.work_date) row("날짜", `${fmtDate(p.work_date)}${p.start_time ? " " + p.start_time + " 시작" : ""}`);
    if (p.pay) row("일당", `${fmt(p.pay)}원`, false);
    if (p.pay) {
      const t = dailyTax(p.pay);
      if (t.total_tax) row("세후", `${fmt(t.net)}원`, true);
    }
    if (p.meeting) row("집합", p.meeting);
    if (p.supplies) row("준비물", p.supplies);
    if (p.contact) row("문의", p.contact);
    if (p.company) row("현장", p.company);

    // 구분선 + 안내
    ctx.strokeStyle = "#e6e8ec"; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(64, H - 190); ctx.lineTo(W - 64, H - 190); ctx.stroke();
    ctx.fillStyle = "#111214";
    ctx.font = '800 30px "Noto Sans KR", system-ui, sans-serif';
    ctx.fillText("카톡방에 공유하세요", 64, H - 152);
    ctx.fillStyle = "#6b7280";
    ctx.font = '600 24px "Noto Sans KR", system-ui, sans-serif';
    ctx.fillText(`크루패스 · 전국 건설 일용 · ${p.pay && p.minwage_ok ? "최저임금 이상" : "원문 확인"}`, 64, H - 108);
    // 우측 하단 CTA 박스
    ctx.fillStyle = "#eaf0ff"; roundRect(ctx, W - 320, H - 168, 256, 88, 18); ctx.fill();
    ctx.fillStyle = "#1f5eff"; ctx.font = '900 30px "Noto Sans KR", system-ui, sans-serif';
    ctx.fillText("일자리 더 보기", W - 292, H - 146);
    canvas.style.display = "block";
  }

  // ---------------- 탭 ----------------
  document.querySelectorAll(".tabs button").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("on", b === btn));
      const map = { card: "pane-card", check: "pane-check", pay: "pane-pay", receipt: "pane-receipt" };
      Object.values(map).forEach((id) => { const el = $(id); if (el) el.hidden = true; });
      const pane = $(map[btn.dataset.tab]);
      if (pane) pane.hidden = false;
    });
  });

  // ---------------- 입력 ----------------
  $("build").addEventListener("click", build);
  $("poster").addEventListener("change", build);
  $("sampleBtn").addEventListener("click", () => {
    $("raw").value = window.CREWPASS_TOOL_SAMPLE || $("raw").value;
    build();
  });
  $("clearBtn").addEventListener("click", () => {
    $("raw").value = "";
    $("cardText").textContent = "왼쪽에 구인글을 붙여넣고 카드 만들기를 눌러 주세요.";
    $("parseInfo").innerHTML = "";
    $("taxBox").hidden = true;
    $("publishBox").hidden = true;
    const canvas = $("cardCanvas"); if (canvas) canvas.style.display = "none";
  });

  function flash(id, text) {
    const el = $(id); if (!el) return;
    const old = el.textContent;
    el.textContent = text; setTimeout(() => { el.textContent = old; }, 1400);
  }

  async function copyText(text, btnId) {
    try { await navigator.clipboard.writeText(text); flash(btnId, "복사됨"); }
    catch (e) {
      const ta = document.createElement("textarea");
      ta.value = text; document.body.appendChild(ta); ta.select();
      try { document.execCommand("copy"); flash(btnId, "복사됨"); } catch (err) { flash(btnId, "복사 실패"); }
      ta.remove();
    }
  }

  $("copyCard").addEventListener("click", () => copyText($("cardText").textContent, "copyCard"));

  $("copyCheck").addEventListener("click", () => {
    const p = state.parsed || {};
    const head = `출역 체크표 ${fmtDate(p.work_date)} ${p.region || ""} ${p.trade_label || ""}`.trim();
    const lines = [head, "번호 / 이름 / 연락처 / 출역 / 공수 / 서명"];
    state.checklist.forEach((r) => lines.push(`${r.no} /  /  / ☐ /  / `));
    copyText(lines.join("\n"), "copyCheck");
  });

  $("copyReceipt").addEventListener("click", () => copyText($("receiptText").textContent, "copyReceipt"));

  $("pngCard").addEventListener("click", () => {
    if (!state.parsed) return;
    drawCard();
    const canvas = $("cardCanvas");
    canvas.toBlob((blob) => {
      if (!blob) return;
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "크루패스-구인카드.png";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 3000);
    }, "image/png");
  });

  function printPane(id) {
    const panes = ["pane-card", "pane-check", "pane-pay", "pane-receipt"];
    panes.forEach((p) => { const el = $(p); if (el) el.hidden = p !== id; });
    window.print();
    setTimeout(() => { panes.forEach((p) => { const el = $(p); if (el) el.hidden = p !== id; }); }, 300);
  }
  $("printCheck").addEventListener("click", () => printPane("pane-check"));
  $("printPay").addEventListener("click", () => printPane("pane-pay"));
  $("printReceipt").addEventListener("click", () => printPane("pane-receipt"));

  // ---------------- 공개 게시 (실시간 서버 또는 Flask 서버) ----------------
  const publishForm = $("publishBox");
  if (publishForm) {
    publishForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const status = $("publishStatus");
      if (!$("consent").checked) { status.textContent = "동의 체크가 필요해요."; return; }
      const api = apiClient();
      if (STATIC && !api) { status.textContent = "실시간 서버를 먼저 연결해 주세요. (위 연결 칸)"; return; }
      const p = state.parsed || {};
      const body = {
        text: $("raw").value, consent: true,
        title: $("f-title").value || p.title, region: $("f-region").value || p.region,
        trade: $("f-trade").value || p.trade, pay: $("f-pay").value || p.pay,
        headcount: $("f-headcount").value || p.headcount, contact: $("f-contact").value || p.contact,
        company: $("poster").value, note: $("f-note").value, pay_type: p.pay_type || "일급",
        work_date: p.work_date, meeting: p.meeting, supplies: p.supplies, poster: $("poster").value
      };
      status.textContent = "올리는 중…";
      $("publishBtn").disabled = true;
      let data = null;
      try {
        if (STATIC) {
          data = await api.post("/api/v1/jobs", body);
        } else {
          const res = await fetch("/api/v1/inbound", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
          data = await res.json();
        }
      } catch (err) {
        status.innerHTML = `<span style="color:#b4530a">${esc((err && err.message) || "네트워크 오류로 올리지 못했어요.")}</span>`;
        $("publishBtn").disabled = false;
        return;
      }
      $("publishBtn").disabled = false;
      if (!data || !data.ok) {
        status.innerHTML = `<span style="color:#b4530a">${esc((data && data.message) || "올리지 못했어요.")}</span>`;
        return;
      }
      const code = data.manage_code || data.token || "";
      const searchUrl = STATIC ? BASE + (data.search_url || "/") : (data.search_url || "/");
      status.innerHTML = `올렸어요. <a href="${esc(searchUrl)}" style="color:#1f5eff;font-weight:800">검색에서 보기 →</a>
        <span style="color:#8a909a">· 내리기 코드 <b>${esc(code)}</b> (한 번만 보여드려요)</span>
        <button type="button" class="btn small ghost" id="sponsorBtn" style="margin-left:8px">상단 추천 켜기</button>`;
      $("consent").checked = false;
      const sBtn = $("sponsorBtn");
      if (sBtn) sBtn.addEventListener("click", async () => {
        sBtn.disabled = true;
        try {
          let result;
          if (STATIC) {
            result = await api.post("/api/v1/jobs/" + encodeURIComponent(data.id) + "/sponsor", { manage_code: code, days: 7 });
          } else {
            const r = await fetch(`/api/v1/inbound/${data.id}/sponsor`, {
              method: "POST", headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ token: code, days: 7 })
            });
            result = await r.json();
          }
          sBtn.textContent = result && result.ok ? "추천 슬롯 켜짐(무료 베타)" : ((result && result.message) || "켜지 못했어요");
        } catch (err) { sBtn.textContent = "켜지 못했어요"; }
      });
    });
  }

  window.CrewPassTool = {
    localParse, buildCardLocal, payrollLocal, receiptLocal, dailyTax, setRegions: (r) => { REGIONS = r; },
    apiClient
  };

  build();
})();
