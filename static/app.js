// 크루패스 — 검색 화면 (Flask 서버 모드 / GitHub Pages 정적 모드 공통)
// 정적 모드에서는 data/jobs.json + data/regions.json 만으로 검색·거리계산·정렬을 브라우저에서 한다.
(function () {
  "use strict";

  const STATIC = !!window.CREWPASS_STATIC;
  const BASE = (window.CREWPASS_BASE || "").replace(/\/$/, "");
  const $ = (id) => document.getElementById(id);
  // 실시간 서버(Cloudflare Workers)가 연결돼 있으면 검색·지원 접수를 그쪽으로 한다.
  const apiClient = () => (window.CrewPassAPI && window.CrewPassAPI.enabled() ? window.CrewPassAPI : null);
  let LAST_RESULTS = [];

  // ---------------------------------------------------------------- 유틸
  const norm = (s) => String(s || "").replace(/\s+/g, "");
  const fmt = (n) => (n || n === 0 ? Number(n).toLocaleString("ko-KR") : "-");
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function haversine(aLat, aLng, bLat, bLng) {
    const R = 6371.0088, toRad = (d) => (d * Math.PI) / 180;
    const dLat = toRad(bLat - aLat), dLng = toRad(bLng - aLng);
    const h = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(aLat)) * Math.cos(toRad(bLat)) * Math.sin(dLng / 2) ** 2;
    return 2 * R * Math.asin(Math.sqrt(h));
  }

  function distanceLabel(km) {
    if (km == null) return "";
    if (km < 1) return Math.round(km * 1000) + "m";
    if (km < 10) return km.toFixed(1) + "km";
    return Math.round(km) + "km";
  }

  // 일용근로소득 세후 실수령액: (일급-15만)×6%×45%, 1,000원 미만 절사, 지방세 10%
  function dailyTax(pay) {
    const p = Number(pay) || 0;
    const taxable = Math.max(0, p - 150000);
    let income = Math.floor((taxable * 0.06 * 0.45) / 1000) * 1000;
    if (income < 1000) income = 0;
    const local = Math.floor(income * 0.1);
    return { income_tax: income, local_tax: local, total_tax: income + local, net: p - income - local };
  }

  function dailyAmount(job) {
    const low = Number(job.pay_min) || 0;
    if (!low) return null;
    const t = job.pay_type || "";
    if (t === "일급") return low;
    if (t.indexOf("시급") === 0) return low * 8;
    if (t === "월급") return Math.round((low / 209) * 8);
    return null;
  }

  // ---------------------------------------------------------------- 리드 기록
  function logLead(id, kind, surface) {
    const api = apiClient();
    if (api) {
      api.post("/api/v1/leads", { job_id: id, kind: kind || "link", surface: surface || "web" }).catch(() => {});
      return;
    }
    if (STATIC) return;
    const payload = JSON.stringify({ job_id: id, kind: kind || "link", surface: surface || "web" });
    try {
      if (navigator.sendBeacon) {
        navigator.sendBeacon("/api/v1/leads", new Blob([payload], { type: "application/json" }));
      } else {
        fetch("/api/v1/leads", { method: "POST", headers: { "Content-Type": "application/json" }, body: payload, keepalive: true });
      }
    } catch (e) { /* 이동이 우선 */ }
  }

  document.addEventListener("click", (e) => {
    const a = e.target.closest && e.target.closest("a.apply");
    if (a) logLead(a.dataset.jobId, a.dataset.kind, "web");
  });

  // ---------------------------------------------------------------- 최근 검색
  const RECENT_KEY = "crewpass_recent";
  const readJSON = (key, fallback) => {
    try { return JSON.parse(localStorage.getItem(key) || "") ?? fallback; } catch (e) { return fallback; }
  };
  const writeJSON = (key, val) => {
    try { localStorage.setItem(key, JSON.stringify(val)); } catch (e) { /* 저장 불가 */ }
  };

  function currentQuery() {
    const q = new URLSearchParams(location.search).get("q") || "";
    const near = new URLSearchParams(location.search).get("near") || "";
    if (q && q !== "전국 일용") return q;
    if (near) return near + " 근처";
    return "";
  }

  function rememberSearch() {
    const q = currentQuery();
    if (!q) return;
    let list = readJSON(RECENT_KEY, []);
    if (!Array.isArray(list)) list = [];
    list = list.filter((x) => x !== q);
    list.unshift(q);
    writeJSON(RECENT_KEY, list.slice(0, 6));
    renderRecent();
  }

  function renderRecent() {
    const row = $("recentRow"), box = $("recentChips");
    if (!row || !box) return;
    const list = readJSON(RECENT_KEY, []);
    if (!Array.isArray(list) || !list.length) { row.hidden = true; return; }
    box.innerHTML = list.map((q) =>
      `<a class="chip" href="${BASE}/${STATIC ? "index.html?" : "?"}q=${encodeURIComponent(q)}">${esc(q)}</a>`).join("");
    row.hidden = false;
  }

  const clearBtn = $("recentClear");
  if (clearBtn) clearBtn.addEventListener("click", () => {
    try { localStorage.removeItem(RECENT_KEY); } catch (e) {}
    renderRecent();
  });

  // ---------------------------------------------------------------- 관심 현장 저장
  const SAVED_KEY = "crewpass_saved";

  function readSaved() {
    const v = readJSON(SAVED_KEY, []);
    if (!Array.isArray(v)) return [];
    // 예전 형식(href 없음)으로 저장된 항목은 원문으로 갈 수 없어 정리한다.
    return v.filter((x) => x && x.id && x.href && x.href !== "#");
  }

  function toggleSaved(job, btn) {
    let list = readSaved();
    const idx = list.findIndex((x) => x.id === job.id);
    if (idx >= 0) list.splice(idx, 1);
    else {
      const href = job.href || job.source_url || "";
      const kind = job.kind || (job.contact ? "call" : "link");
      list.unshift({
        id: job.id, title: job.title || "", region: job.region || "",
        pay: job.pay || payText(job), href: href, kind: kind, saved_at: Date.now()
      });
      list = list.slice(0, 30);
    }
    writeJSON(SAVED_KEY, list);
    if (btn) {
      const on = list.some((x) => x.id === job.id);
      btn.textContent = on ? "★ 저장됨" : "☆ 저장";
      btn.classList.toggle("on", on);
    }
    renderSaved();
  }

  function cardFromDOM(btn) {
    const card = btn.closest(".job");
    if (!card) return null;
    const apply = card.querySelector("a.apply");
    return {
      id: btn.dataset.id,
      title: card.querySelector("h3") ? card.querySelector("h3").textContent.trim() : "",
      region: card.querySelector(".meta") ? card.querySelector(".meta").textContent.trim() : "",
      pay: card.querySelector(".pay") ? card.querySelector(".pay").textContent.trim() : "",
      href: apply ? apply.getAttribute("href") : "",
      kind: apply && apply.dataset.kind ? apply.dataset.kind : "link"
    };
  }

  document.addEventListener("click", (e) => {
    const btn = e.target.closest && e.target.closest("button.save");
    if (!btn) return;
    const job = btn._job || cardFromDOM(btn);
    if (!job) return;
    toggleSaved(job, btn);
  });

  function savedCard(job) {
    const on = true;
    return `<li class="job" data-job="${esc(job.id)}">
      <div class="job-top"><span class="badge type">저장</span><span class="pay">${esc(job.pay || "")}</span></div>
      <h3>${esc(job.title || "저장한 공고")}</h3>
      <p class="meta">${esc(job.region || "")}</p>
      <div class="job-foot"><span>이 브라우저에만 저장됨</span>
        <button type="button" class="save on" data-id="${esc(job.id)}">★ 저장됨</button>
        <a href="${esc(job.href || "#")}" class="apply" data-job-id="${esc(job.id)}" data-kind="${esc(job.kind || "link")}" target="_blank" rel="noopener noreferrer">원문에서 지원 →</a>
      </div></li>`;
  }

  function renderSaved() {
    const box = $("savedBox"), list = $("savedList");
    if (!box || !list) return;
    const saved = readSaved();
    if (!saved.length) { box.hidden = true; list.innerHTML = ""; return; }
    list.innerHTML = saved.map(savedCard).join("");
    box.hidden = false;
  }

  renderRecent();
  renderSaved();

  // 저장 버튼 상태 복원(서버 렌더 카드)
  document.querySelectorAll("button.save").forEach((btn) => {
    if (readSaved().some((x) => x.id === btn.dataset.id)) {
      btn.textContent = "★ 저장됨";
      btn.classList.add("on");
    }
  });

  // ---------------------------------------------------------------- 내 위치
  const geoBtn = $("geoBtn");
  const note = $("geoNote");
  const latInput = $("latInput");
  const lngInput = $("lngInput");

  function say(msg, ok) {
    if (!note) return;
    note.hidden = false;
    note.textContent = msg;
    note.style.color = ok ? "#0f7b5a" : "#b4530a";
  }

  if (geoBtn) {
    geoBtn.addEventListener("click", () => {
      if (!navigator.geolocation) { say("이 브라우저에서는 위치를 쓸 수 없어요. 지역 이름으로 찾아주세요."); return; }
      geoBtn.textContent = "위치 확인 중…";
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          try {
            localStorage.setItem("crewpass_loc", JSON.stringify({
              lat: pos.coords.latitude, lng: pos.coords.longitude, at: Date.now()
            }));
          } catch (e) {}
          const nearInput = document.querySelector('form.geo input[name=near]');
          if (nearInput) nearInput.value = "";
          if (latInput) latInput.value = pos.coords.latitude.toFixed(6);
          if (lngInput) lngInput.value = pos.coords.longitude.toFixed(6);
          const form = document.getElementById("geoForm");
          if (STATIC) {
            const params = new URLSearchParams({ lat: latInput.value, lng: lngInput.value, radius: "20" });
            location.href = BASE + "/index.html?" + params.toString();
          } else if (form) {
            form.submit();
          }
        },
        (err) => {
          geoBtn.textContent = "📍 내 위치로 찾기";
          say(err.code === 1 ? "위치 권한이 꺼져 있어요. 브라우저에서 허용하거나 지역 이름을 입력해 주세요."
            : "위치를 가져오지 못했어요. 지역 이름으로 찾아주세요.");
        },
        { enableHighAccuracy: false, timeout: 8000, maximumAge: 600000 }
      );
    });
  }

  // 정적 모드가 아니면 여기까지(서버 렌더 결과 사용)
  if (!STATIC) return;

  // =================================================================
  // 정적 모드 — data/jobs.json 으로 브라우저 검색
  // =================================================================
  const SIDO = ["서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기", "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주"];
  let DATA = { jobs: [], regions: { districts: [], cities: [], stations: [] }, meta: {} };
  let INDEX = [];

  const NEIGHBORHOODS = {
    "미사": "경기 하남시", "감일": "경기 하남시", "덕풍": "경기 하남시", "신장": "경기 하남시",
    "풍산": "경기 하남시", "망월": "경기 하남시", "초이": "경기 하남시", "위례": "경기 하남시",
    "판교": "경기 성남시 분당구", "정자": "경기 성남시 분당구", "서현": "경기 성남시 분당구",
    "야탑": "경기 성남시 분당구", "분당": "경기 성남시 분당구",
    "별내": "경기 남양주시", "다산": "경기 남양주시", "잠실": "서울 송파구", "문정": "서울 송파구",
    "가락": "서울 송파구", "천호": "서울 강동구", "길동": "서울 강동구", "고덕": "서울 강동구"
  };

  function buildIndex() {
    const idx = [];
    Object.keys(NEIGHBORHOODS).forEach((hood) => idx.push({ alias: hood, name: NEIGHBORHOODS[hood], kind: "neighborhood", detail: hood }));
    (DATA.regions.stations || []).forEach((st) => {
      const base = st.name.replace("역", "");
      const mapped = NEIGHBORHOODS[base];
      const near = nearestDistrict(st.lat, st.lng);
      idx.push({ alias: st.name, name: mapped || (near ? near.name : st.name), kind: "station", detail: base });
    });
    (DATA.regions.districts || []).forEach((d) => {
      idx.push({ alias: d.short, name: d.name, kind: "district", detail: String(d.short).split(" ").pop() });
      const parts = String(d.short).split(" ");
      if (parts.length >= 2) idx.push({ alias: parts[parts.length - 1], name: d.name, kind: "district", detail: parts[parts.length - 1] });
      const m = String(d.short).match(/^(.*?[시군])(.+[구군])$/);
      if (m) {
        idx.push({ alias: m[1], name: d.name, kind: "district", detail: m[2] });
        idx.push({ alias: m[1].replace(/[시군]$/, ""), name: d.name, kind: "district", detail: m[2] });
        idx.push({ alias: m[2], name: d.name, kind: "district", detail: m[2] });
      }
    });
    (DATA.regions.cities || []).forEach((c) => {
      idx.push({ alias: c.short, name: c.name, kind: "city", detail: String(c.short).replace(/시$/, "") });
      if (String(c.short).endsWith("시")) idx.push({ alias: String(c.short).slice(0, -1), name: c.name, kind: "city", detail: String(c.short).slice(0, -1) });
    });
    SIDO.forEach((s) => idx.push({ alias: s, name: s, kind: "sido", detail: s }));
    INDEX = idx.filter((x) => x.alias && x.alias.length >= 2).sort((a, b) => b.alias.length - a.alias.length);
  }

  function nearestDistrict(lat, lng) {
    let best = null, bestD = 1e9;
    (DATA.regions.districts || []).forEach((d) => {
      const dist = haversine(lat, lng, d.lat, d.lng);
      if (dist < bestD) { bestD = dist; best = d; }
    });
    return best;
  }

  function matchRegion(text) {
    const q = norm(text);
    if (!q) return null;
    if (q.indexOf("광주") >= 0 && q.indexOf("경기") < 0 && q.indexOf("광주시") < 0) return { name: "광주", kind: "sido", detail: "광주" };
    for (const item of INDEX) {
      if (q.indexOf(norm(item.alias)) >= 0) return item;
    }
    return null;
  }

  function regionMatches(jobRegion, wanted) {
    const a = norm(jobRegion), b = norm(wanted);
    if (!b) return true;
    if (!a) return false;
    if (a.indexOf(b) === 0 || b.indexOf(a) === 0) return true;
    return b.length >= 2 && a.indexOf(b) >= 0;
  }

  const TRADES = [
    ["철근", ["철근", "배근"]], ["형틀", ["형틀", "유로폼", "거푸집", "목공", "경량목"]],
    ["콘크리트", ["콘크리트", "타설", "레미콘", "다짐"]], ["방수", ["방수", "우레탄", "에폭시", "도막"]],
    ["타일", ["타일", "줄눈"]], ["조적", ["조적", "벽돌", "블록", "쌓기"]], ["미장", ["미장", "견출"]],
    ["도장", ["도장", "페인트", "도배", "락카"]], ["설비", ["설비", "배관", "공조", "냉동", "보일러", "위생"]],
    ["전기", ["전기", "배선", "조명", "분전", "수변전"]], ["용접", ["용접", "알곤", "판금", "티그"]],
    ["비계", ["비계", "동바리", "강관"]], ["신호수", ["신호수", "유도원", "교통정리"]],
    ["안전", ["안전관리", "안전감시", "안전순찰", "관제"]],
    ["장비", ["지게차", "굴삭기", "포크레인", "크레인", "호이스트", "운전원"]],
    ["보통인부", ["보통인부", "잡부", "인부", "보조", "노무", "단순노무"]],
    ["미화", ["미화", "청소", "환경미화"]], ["물류", ["상하차", "물류", "택배", "창고"]]
  ];

  function detectTrade(text) {
    const t = String(text || "");
    let best = null;
    TRADES.forEach(([key, kws]) => kws.forEach((kw) => {
      const i = t.indexOf(kw);
      if (i >= 0 && (best === null || i < best.i)) best = { i: i, key: key };
    }));
    return best ? best.key : "";
  }

  function parseQuery(q) {
    const text = String(q || "").trim();
    const lower = norm(text);
    const out = { query: text, region_city: "", region_key: "", trade: "", min_daily: null, kind: "", daily_only: false, radius_km: null };
    const hit = matchRegion(text);
    if (hit) { out.region_city = hit.name; out.region_key = hit.detail || hit.name; }
    out.trade = detectTrade(text);
    const man = lower.match(/(\d{1,3}(?:\.\d)?)만/);
    if (man) out.min_daily = Math.round(parseFloat(man[1]) * 10000);
    else {
      const won = lower.match(/일당(\d{5,7})/);
      if (won) out.min_daily = parseInt(won[1], 10);
    }
    out.daily_only = ["노가다", "일당", "일용", "하루", "당일", "출역"].some((w) => lower.indexOf(w) >= 0);
    if (["단기", "기간제", "한달", "일수"].some((w) => lower.indexOf(w) >= 0)) out.kind = "단기";
    else if (out.daily_only) out.kind = "일용";
    const rm = lower.match(/반경(\d{1,3})(?:km|킬로)/) || lower.match(/(\d{1,3})(?:km|킬로)(?:이내|안|내)/);
    if (rm) out.radius_km = parseFloat(rm[1]);
    return out;
  }

  function regionMatchesJob(job, wanted) { return regionMatches(job.region || "", wanted); }

  function scoreJobs(jobs, parsed, anchor, radius) {
    const now = Date.now();
    const out = [];
    jobs.forEach((job) => {
      if (job.minwage_ok === false) return;
      if (job.deadline) {
        const d = new Date(job.deadline + "T23:59:59+09:00").getTime();
        if (d < now - 86400000) return;
      }
      if (parsed.region_city && !regionMatchesJob(job, parsed.region_city)) return;
      if (parsed.trade && job.trade !== parsed.trade && String(job.title || "").indexOf(parsed.trade) < 0) return;
      const daily = job.daily_amount || dailyAmount(job);
      if (parsed.min_daily && (!daily || daily < parsed.min_daily)) return;
      if (parsed.daily_only && job.employment_type && !["일용직", "미표기"].includes(job.employment_type)) return;
      const kind = job.work_kind || "상용";
      if (parsed.kind && kind !== parsed.kind) return;

      let distance = null, sameArea = false;
      const district = anchor ? anchor.district || "" : "";
      if (anchor) {
        if (district && String(job.region || "").indexOf(district) === 0) { sameArea = true; distance = 0; }
        else {
          if (job.lat == null || job.lng == null) return;
          distance = haversine(anchor.lat, anchor.lng, job.lat, job.lng);
          if (radius && distance > radius) return;
        }
      }

      let score = 50, why = [];
      if (parsed.trade && job.trade === parsed.trade) { score += 22; why.push(tradeLabel(parsed.trade) + " 공종"); }
      if (kind === "일용") { score += 18; if (!parsed.daily_only) why.push("일용직"); }
      else if (kind === "단기") score += 6;
      const titleText = String(job.title || "");
      if (["건설", "현장", "공사", "공구", "타설", "골조", "신축", "증축", "철거", "토목", "조경", "도급", "하도급", "안전"].some((h) => titleText.indexOf(h) >= 0)) score += 8;
      else if (["생산", "제조", "공장", "포장", "조립"].some((h) => titleText.indexOf(h) >= 0)) score -= 6;
      if (job.source === "inbound") { score += 10; why.push("인력소 직접 등록"); }
      if (job.posted_at) {
        const days = (now - new Date(job.posted_at + "T00:00:00+09:00").getTime()) / 86400000;
        if (days <= 3) { score += 6; why.push("최근 등록"); }
      }
      if (daily) { score += Math.min(8, daily / 30000); why.push("일당 " + fmt(daily) + "원"); }
      if (job.sponsored) { score += 25; why.unshift("추천 슬롯"); }
      if (sameArea) { score += 40; }
      else if (distance != null) {
        if (distance <= 2) score += 34; else if (distance <= 5) score += 26;
        else if (distance <= 10) score += 18; else if (distance <= 20) score += 10; else score += 2;
      }
      out.push(Object.assign({}, job, {
        _score: score, _distance: distance, _same: sameArea,
        _why: why.filter((w) => w.indexOf("일당") !== 0).slice(0, 3)
      }));
    });
    out.sort((a, b) => {
      if (anchor) {
        const da = a._distance == null ? 9e9 : a._distance, db = b._distance == null ? 9e9 : b._distance;
        if (da !== db) return da - db;
      }
      return b._score - a._score;
    });
    return out;
  }

  const TRADE_LABEL = { "철근": "철근", "형틀": "형틀·목공", "콘크리트": "콘크리트", "방수": "방수", "타일": "타일", "조적": "조적", "미장": "미장", "도장": "도장·도배", "설비": "설비·배관", "전기": "전기", "용접": "용접", "비계": "비계", "신호수": "신호수", "안전": "안전관리", "장비": "장비기사", "보통인부": "보통인부", "미화": "미화·청소", "물류": "상하차·물류" };
  const tradeLabel = (key) => TRADE_LABEL[key] || key || "기타";

  function payText(job) {
    const text = String(job.pay_text || "").replace(/(\d{4,})원/g, (m, n) => {
      const v = Number(n);
      if (v >= 100000 && v % 10000 === 0) return (v / 10000) + "만원";
      if (v >= 100000) return (v / 10000).toFixed(1).replace(".0", "") + "만원";
      return fmt(v) + "원";
    });
    const unit = { "일급": "일당", "시급": "시급", "시급(표기)": "시급", "월급": "월급", "연봉": "연봉" }[job.pay_type] || "";
    if (unit && text && text.indexOf(unit) < 0 && text.indexOf("급여") !== 0) return unit + " " + text;
    return text || "급여 협의";
  }

  function md(iso) {
    if (!iso) return "";
    const p = String(iso).slice(5, 10).split("-");
    return p.length === 2 ? parseInt(p[0], 10) + "/" + parseInt(p[1], 10) : iso;
  }

  function dt(iso) {
    const m = String(iso || "").match(/^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/);
    return m ? m[2] + "-" + m[3] + " " + m[4] + ":" + m[5] : iso || "";
  }

  function jobCard(job) {
    const kind = job.work_kind || "상용";
    const daily = job.daily_amount || dailyAmount(job);
    const tax = daily ? dailyTax(daily) : null;
    const badges = [
      `<span class="badge trade">${esc(tradeLabel(job.trade))}</span>`,
      kind === "일용" ? '<span class="badge type daily">일용</span>' : (kind === "단기" ? '<span class="badge type short">단기</span>' : ""),
      job._same ? `<span class="badge dist">같은 ${esc(String(job.region || "").split(" ").pop())}</span>` : (job._distance != null ? `<span class="badge dist">${distanceLabel(job._distance)}</span>` : ""),
      job.sponsored ? '<span class="badge ad">추천 · 광고</span>' : "",
      job.source === "inbound" ? '<span class="badge own">인력소 등록</span>' : ""
    ].join("");
    const meta = [job.region, job.deadline ? md(job.deadline) + "까지" : "", job.posted_at ? md(job.posted_at) + " 등록" : ""].filter(Boolean).join(" · ");
    const net = tax && tax.total_tax ? `<p class="net">예상 세후 <b>${fmt(tax.net)}원</b> <span>(소득세·지방세 약 ${fmt(tax.total_tax)}원)</span></p>` : "";
    const contact = job.contact ? `<span class="contact">문의 ${esc(job.contact)}</span>` : "";
    const apply = job.source === "inbound" && job.contact
      ? `<a href="tel:${String(job.contact).replace(/-/g, "")}" class="apply" data-job-id="${esc(job.id)}" data-kind="call">전화하기 →</a>`
      : `<a href="${esc(job.source_url)}" class="apply" data-job-id="${esc(job.id)}" data-kind="link" target="_blank" rel="noopener noreferrer">원문에서 지원 →</a>`;
    const instant = apiClient() && (job.apply_mode === "instant" || job.source === "inbound")
      ? `<button type="button" class="apply instant" data-job-id="${esc(job.id)}">바로 출역 지원</button>` : "";
    const why = job._why && job._why.length ? `<p class="why">${job._why.map((w) => `<span>${esc(w)}</span>`).join("")}</p>` : "";
    return `<li class="job" data-job="${esc(job.id)}">
      <div class="job-top">${badges}<span class="pay">${esc(payText(job))}</span></div>
      <h3>${esc(job.title)}</h3>
      <p class="meta">${esc(meta)}</p>
      ${job.meeting || job.supplies ? `<p class="meta">${job.meeting ? "집합 " + esc(job.meeting) : ""}${job.meeting && job.supplies ? " · " : ""}${job.supplies ? "준비물 " + esc(job.supplies) : ""}</p>` : ""}
      ${net}${why}
      <div class="job-foot">
        <span>${esc(job.source_name || "건설e음")} · ${esc(dt(job.collected_at))} 수집</span>
        ${contact}
        ${instant}
        <button type="button" class="save" data-id="${esc(job.id)}">☆ 저장</button>
        ${apply}
      </div></li>`;
  }

  function resolveAnchor(params) {
    const lat = parseFloat(params.get("lat")), lng = parseFloat(params.get("lng"));
    if (!isNaN(lat) && !isNaN(lng)) {
      const near = nearestDistrict(lat, lng);
      return { lat: lat, lng: lng, label: "내 위치(" + (near ? near.name : "현재 위치") + " 인근)", district: near ? near.name : "" };
    }
    const near = params.get("near");
    if (!near) return null;
    const hit = matchRegion(near);
    if (!hit) return null;
    let point = null;
    (DATA.regions.districts || []).forEach((d) => { if (!point && norm(d.name) === norm(hit.name)) point = { lat: d.lat, lng: d.lng }; });
    if (!point) (DATA.regions.cities || []).forEach((c) => { if (!point && norm(c.name) === norm(hit.name)) point = { lat: c.lat, lng: c.lng }; });
    if (!point) (DATA.regions.stations || []).forEach((s) => { if (!point && norm(s.name) === norm(hit.alias)) point = { lat: s.lat, lng: s.lng }; });
    if (!point) {
      const n = nearestDistrictForName(hit.name);
      if (n) point = { lat: n.lat, lng: n.lng };
    }
    if (!point) return null;
    return { lat: point.lat, lng: point.lng, label: hit.alias && hit.alias !== hit.name ? hit.alias + " (" + hit.name + ")" : hit.name, district: hit.name };
  }

  function nearestDistrictForName(name) {
    let best = null, bestLen = 0;
    (DATA.regions.districts || []).forEach((d) => {
      if (norm(d.name).indexOf(norm(name)) === 0 || norm(name).indexOf(norm(d.name)) === 0) {
        if (String(d.name).length > bestLen) { best = d; bestLen = String(d.name).length; }
      }
    });
    return best;
  }

  // ------------------------------------------------------------- 결과 그리기
  function paintJobs(shown) {
    LAST_RESULTS = shown || [];
    const list = $("jobList"), empty = $("emptyState");
    if (list) list.innerHTML = LAST_RESULTS.map(jobCard).join("");
    if (empty) empty.hidden = LAST_RESULTS.length > 0;
    if (list) list.hidden = LAST_RESULTS.length === 0;
    const count = $("understandCount");
    if (count) count.textContent = "· " + LAST_RESULTS.length + "건";
    const saved = readSaved();
    document.querySelectorAll("button.save").forEach((btn) => {
      if (saved.some((x) => x.id === btn.dataset.id)) { btn.textContent = "★ 저장됨"; btn.classList.add("on"); }
      btn._job = LAST_RESULTS.find((j) => j.id === btn.dataset.id);
    });
    document.querySelectorAll("button.apply.instant").forEach((btn) => {
      btn._job = LAST_RESULTS.find((j) => j.id === btn.dataset.jobId);
    });
  }

  function markLive(on) {
    const badge = $("liveBadge");
    if (badge) badge.hidden = !on;
  }

  function paintUnderstand(data, radius) {
    const box = $("understand");
    if (!box) return;
    const text = $("understandText"), anchorEl = $("understandAnchor");
    if (text && data.summary) text.textContent = data.summary;
    if (anchorEl) {
      anchorEl.textContent = data.anchor
        ? "· " + data.anchor.label + (data.radius_km ? " 기준 " + data.radius_km + "km" : "")
        : "";
    }
    if (radius) {
      const radiusSel = document.querySelector("form.geo select[name=radius]");
      if (radiusSel) radiusSel.value = String(Math.round(radius));
    }
    box.hidden = false;
  }

  // 실시간 서버가 연결돼 있으면 그 결과로 화면을 다시 그린다(실패하면 저장된 공고 유지).
  async function refreshFromApi(localShown) {
    const api = apiClient();
    if (!api) return;
    const params = new URLSearchParams(location.search);
    const qs = new URLSearchParams();
    const query = (params.get("q") || "").trim();
    if (query && query !== "전국 일용") qs.set("q", query);
    const near = (params.get("near") || "").trim();
    if (near) qs.set("near", near);
    const lat = params.get("lat"), lng = params.get("lng");
    if (lat && lng) { qs.set("lat", lat); qs.set("lng", lng); }
    const radius = params.get("radius");
    if (radius) qs.set("radius_km", radius);
    qs.set("limit", "30");
    try {
      const data = await api.get("/api/v1/jobs?" + qs.toString());
      if (!data || !Array.isArray(data.jobs)) return;
      const shown = data.jobs.map((j) => Object.assign({}, j, {
        _distance: j.distance_km == null ? (j.same_area ? 0 : null) : j.distance_km,
        _same: !!j.same_area,
        _why: (j.why || []).slice(0, 3)
      }));
      const notesBox = $("notes");
      let notesHtml = (data.relaxed || []).map((n) => `<p class="relaxed">${esc(n)}</p>`).join("");
      // 서버에 아직 안 들어온 공공 공고는 저장된 JSON 것으로 보충한다(중복 제외).
      const seen = new Set(shown.map((j) => j.id));
      const extras = (localShown || []).filter((j) => !seen.has(j.id));
      const merged = shown.concat(extras).slice(0, 30);
      if (!shown.length && extras.length) {
        notesHtml += `<p class="relaxed">실시간 서버에는 이 조건 공고가 아직 없어 저장된 공고를 함께 보여드려요.</p>`;
      }
      paintJobs(merged);
      if (notesBox) notesBox.innerHTML = notesHtml;
      paintUnderstand(data, parseFloat(radius));
      markLive(shown.length > 0);
    } catch (e) {
      const notesBox = $("notes");
      if (notesBox) notesBox.innerHTML += `<p class="relaxed">실시간 서버에 연결하지 못해 저장된 공고로 보여드려요.</p>`;
      markLive(false);
    }
  }

  // ------------------------------------------------------------- 바로 출역 지원
  function openApply(job) {
    const modal = $("applyModal");
    if (!modal) return;
    if (!apiClient()) {
      say("실시간 서버를 먼저 연결해 주세요. (아래 연결 칸)", false);
      return;
    }
    const j = job || {};
    $("applyJobId").value = j.id || "";
    $("applyJobLine").textContent = [j.title, j.region, j.pay_text || payText(j), j.work_date ? md(j.work_date) : ""].filter(Boolean).join(" · ");
    $("applyTrade").value = j.trade_label && j.trade_label !== "기타" ? j.trade_label : "";
    $("applyDate").value = j.work_date || "";
    $("applyMemo").value = "";
    const status = $("applyStatus");
    if (status) { status.textContent = ""; status.className = "apply-status"; }
    modal.hidden = false;
    const name = $("applyName");
    if (name) name.focus();
  }

  function closeApply() {
    const modal = $("applyModal");
    if (modal) modal.hidden = true;
  }

  (function bindApply() {
    const modal = $("applyModal");
    if (!modal) return;
    const closeBtn = $("applyClose");
    if (closeBtn) closeBtn.addEventListener("click", closeApply);
    modal.addEventListener("click", (e) => { if (e.target === modal) closeApply(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeApply(); });
    const form = $("applyForm");
    if (form) form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const api = apiClient();
      const status = $("applyStatus"), submit = $("applySubmit");
      const body = {
        job_id: $("applyJobId").value, name: ($("applyName").value || "").trim(),
        phone: ($("applyPhone").value || "").trim(), trade: ($("applyTrade").value || "").trim(),
        available_date: $("applyDate").value, memo: ($("applyMemo").value || "").trim(), surface: "web"
      };
      if (!api) { if (status) status.textContent = "실시간 서버가 연결되지 않았어요."; return; }
      if (!body.name || !body.phone) {
        if (status) { status.className = "apply-status warn"; status.textContent = "이름과 연락처를 적어 주세요."; }
        return;
      }
      if (submit) submit.disabled = true;
      if (status) { status.className = "apply-status"; status.textContent = "접수 중…"; }
      try {
        const data = await api.post("/api/v1/apply", body);
        const connect = data.connect || {};
        if (status) {
          status.className = "apply-status ok";
          status.innerHTML = `${esc(data.message || "접수됐어요.")}<br><span style="color:#6b7280">접수번호 ${esc(data.lead_id || "")}</span>` +
            (connect.type === "phone" && connect.contact
              ? `<br><a href="${esc(connect.tel || "")}" style="color:#1f5eff;font-weight:800">${esc(connect.contact)} 전화하기 →</a>`
              : (connect.url ? `<br><a href="${esc(connect.url)}" target="_blank" rel="noopener noreferrer" style="color:#1f5eff;font-weight:800">원문에서 지원 →</a>` : ""));
        }
        if (submit) submit.textContent = "접수 완료";
      } catch (err) {
        if (status) {
          status.className = "apply-status warn";
          status.textContent = err && err.message && err.message !== "Failed to fetch" ? err.message : "접수하지 못했어요. 잠시 뒤 다시 시도해 주세요.";
        }
      } finally {
        if (submit) submit.disabled = false;
      }
    });
  })();

  document.addEventListener("click", (e) => {
    const btn = e.target.closest && e.target.closest("button.apply.instant");
    if (!btn) return;
    e.preventDefault();
    const job = btn._job || LAST_RESULTS.find((j) => j.id === btn.dataset.id);
    openApply(job || { id: btn.dataset.id });
  });

  function renderStatic() {
    const params = new URLSearchParams(location.search);
    let q = (params.get("q") || "").trim();
    const qInput = document.querySelector("form.ask input[name=q]");
    if (qInput) qInput.value = q;
    let radius = parseFloat(params.get("radius"));
    if (isNaN(radius)) radius = null;
    const anchor = resolveAnchor(params);
    if (anchor && radius == null) radius = 20;
    if (!q) q = anchor ? "" : "전국 일용";

    const parsed = parseQuery(q);
    let results = scoreJobs(DATA.jobs, parsed, anchor, radius);
    const notes = [];
    if (!results.length && parsed.trade) {
      const loose = Object.assign({}, parsed, { trade: "" });
      results = scoreJobs(DATA.jobs, loose, anchor, radius);
      if (results.length) notes.push("공종 조건을 빼고 가까운 곳부터 보여드려요");
    }
    if (!results.length && parsed.region_city) {
      const sido = String(parsed.region_city).split(" ")[0];
      const loose = Object.assign({}, parsed, { region_city: sido, region_key: sido });
      results = scoreJobs(DATA.jobs, loose, anchor, radius);
      if (results.length) notes.push(parsed.region_key + " 안에는 지금 공고가 없어 " + sido + " 전체를 보여드려요");
    }
    const shown = results.slice(0, 30);

    paintJobs(shown);

    const radiusSel = document.querySelector('form.geo select[name=radius]');
    if (radiusSel && radius) radiusSel.value = String(Math.round(radius));

    const box = $("understand"), text = $("understandText"), count = $("understandCount"), anchorEl = $("understandAnchor");
    if (box && text) {
      const bits = [];
      if (parsed.region_key) bits.push("지역 " + parsed.region_key);
      if (parsed.trade) bits.push("공종 " + tradeLabel(parsed.trade));
      if (parsed.min_daily) bits.push("일당 " + fmt(parsed.min_daily) + "원 이상");
      if (parsed.kind) bits.push(parsed.kind + "만");
      text.textContent = bits.length ? bits.join(" · ") : "조건 없이 가까운 공고";
      if (count) count.textContent = "· " + shown.length + "건";
      if (anchorEl) anchorEl.textContent = anchor ? "· " + anchor.label + " 기준" + (radius ? " " + radius + "km" : "") : "";
      box.hidden = false;
    }
    const notesBox = $("notes");
    if (notesBox) notesBox.innerHTML = notes.map((n) => `<p class="relaxed">${esc(n)}</p>`).join("") +
      (anchor && !shown.length ? `<p class="relaxed">반경 ${radius}km 안에 맞는 공고가 없어요. 반경을 넓혀 보세요.</p>` : "");

    rememberSearch();

    // 실시간 서버가 연결돼 있으면 실제 D1 결과로 새로 그린다.
    if (apiClient()) refreshFromApi(shown);
  }

  async function boot() {
    try {
      const bust = "?v=" + (window.CREWPASS_VERSION || "1");
      const [jobs, regions] = await Promise.all([
        fetch(BASE + "/data/jobs.json" + bust).then((r) => r.json()),
        fetch(BASE + "/data/regions.json" + bust).then((r) => r.json())
      ]);
      DATA.jobs = Array.isArray(jobs) ? jobs : (jobs.jobs || []);
      DATA.regions = regions;
      buildIndex();
      renderStatic();
    } catch (e) {
      const box = $("understandText");
      if (box) box.textContent = "데이터를 불러오지 못했어요. 잠시 뒤 새로고침해 주세요.";
      console.error("crewpass static data error", e);
    }
  }

  // 테스트·재사용용 (정적 검색 엔진 밖으로 노출)
  window.CrewPassCore = {
    setData(d) { DATA = d; buildIndex(); },
    parseQuery, scoreJobs, dailyTax, dailyAmount, matchRegion, regionMatches, jobCard, renderStatic, buildIndex
  };

  // 검색 폼은 정적 페이지에서 index.html 로 보낸다
  const askForm = $("askForm");
  if (askForm) askForm.setAttribute("action", BASE + "/index.html");
  const geoForm = $("geoForm");
  if (geoForm) geoForm.setAttribute("action", BASE + "/index.html");

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
