// D1 접근·검색·지원 접수 — HTTP 라우터(worker.js)와 MCP(mcp.js)가 같이 쓴다.
import {
  dailyAmount, dailyTax, makeAnchor, matchRegion, parseQuery, resolveRegion,
  scoreJobs, sidoOf, summaryLine, minWageOk,
} from "./search.js";
import { parseRecruitText } from "./parse.js";
import {
  LEAD_KINDS, MIN_DAILY_8H, MIN_WAGE_2026, PRICE, SOURCES, TRADE_LABEL,
} from "./taxonomy.js";

const KST_OFFSET_MS = 9 * 60 * 60 * 1000;
const pad = (n) => String(n).padStart(2, "0");

export function nowKst(now = new Date()) {
  return new Date(now.getTime() + KST_OFFSET_MS);
}

export function isoNow(now = new Date()) {
  const k = nowKst(now);
  return `${k.getUTCFullYear()}-${pad(k.getUTCMonth() + 1)}-${pad(k.getUTCDate())}T` +
    `${pad(k.getUTCHours())}:${pad(k.getUTCMinutes())}:${pad(k.getUTCSeconds())}+09:00`;
}

export function todayKst(now = new Date()) {
  return isoNow(now).slice(0, 10);
}

export function dayStartIso(now = new Date()) {
  return `${isoNow(now).slice(0, 10)}T00:00:00+09:00`;
}

export function hoursAgoIso(hours, now = new Date()) {
  return isoNow(new Date(now.getTime() - hours * 3600 * 1000));
}

export function billingEnabled(env) {
  return String(env?.BILLING_ENABLED ?? "false").toLowerCase() === "true";
}

export function randomId(bytes = 6) {
  const arr = new Uint8Array(bytes);
  crypto.getRandomValues(arr);
  return Array.from(arr, (b) => b.toString(16).padStart(2, "0")).join("");
}

const CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
export function randomCode(len = 8) {
  const arr = new Uint8Array(len);
  crypto.getRandomValues(arr);
  return Array.from(arr, (b) => CODE_ALPHABET[b % CODE_ALPHABET.length]).join("");
}

export async function sha256Hex(text) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(String(text)));
  return Array.from(new Uint8Array(buf), (b) => b.toString(16).padStart(2, "0")).join("");
}

export function hashIp(request) {
  const ip = request?.headers?.get("cf-connecting-ip")
    || (request?.headers?.get("x-forwarded-for") || "").split(",")[0].trim()
    || "";
  return ip;
}

export function clientMeta(request) {
  return {
    ip: hashIp(request),
    ua: String(request?.headers?.get("user-agent") || "").slice(0, 200),
  };
}

export function normalizePhone(value) {
  const digits = String(value || "").replace(/[^\d]/g, "");
  if (digits.length < 9 || digits.length > 11) return "";
  if (!digits.startsWith("0")) return "";
  if (digits.length === 10) return `${digits.slice(0, 3)}-${digits.slice(3, 6)}-${digits.slice(6)}`;
  if (digits.length === 11) return `${digits.slice(0, 3)}-${digits.slice(3, 7)}-${digits.slice(7)}`;
  return digits;
}

// ------------------------------------------------------------------ 행 → 공개 공고
export function jobRowToPublic(row) {
  if (!row) return null;
  const pay = Number(row.pay || row.pay_min || 0) || null;
  const daily = dailyAmount(row);
  const tax = daily ? dailyTax(daily) : null;
  const headcount = Number(row.headcount || 1);
  const filled = Number(row.filled || 0);
  return {
    id: row.id,
    source: row.source,
    source_name: row.source_name,
    source_url: row.source_url,
    title: row.title,
    company: row.company || "",
    region: row.region || "",
    sido: row.sido || sidoOf(row.region || ""),
    region_label: row.region_label || sidoOf(row.region || ""),
    trade: row.trade || "기타",
    trade_label: TRADE_LABEL[row.trade] || row.trade || "기타",
    employment_type: row.employment_type || (row.source === "inbound" ? "일용직" : ""),
    work_kind: row.work_kind || (row.source === "inbound" ? "일용" : ""),
    pay_type: row.pay_type || "",
    pay_min: pay,
    pay_max: Number(row.pay_max || pay) || null,
    pay_text: row.pay_text || (pay ? `${Number(pay).toLocaleString("ko-KR")}원` : "급여 협의"),
    hourly_equiv: Number(row.hourly_equiv || 0) || null,
    minwage_ok: Number(row.minwage_ok ?? 1) === 1,
    daily_amount: daily,
    net_daily: tax ? tax.net : null,
    tax_daily: tax ? tax.total_tax : 0,
    posted_at: row.posted_at || "",
    deadline: row.deadline || "",
    work_date: row.work_date || "",
    collected_at: row.collected_at || row.created_at || "",
    contact: row.contact || "",
    meeting: row.meeting || "",
    supplies: row.supplies || "",
    description: row.description || "",
    headcount,
    filled,
    open_slots: Math.max(0, headcount - filled),
    lat: row.lat == null ? null : Number(row.lat),
    lng: row.lng == null ? null : Number(row.lng),
    geo_label: row.geo_label || "",
    geo_precision: row.geo_precision || "",
    sponsored: Number(row.sponsored || 0),
    sponsored_until: row.sponsored_until || null,
    applications: Number(row.applications || 0),
    apply_mode: row.source === "inbound" ? "instant" : "link",
  };
}

// ------------------------------------------------------------------ 검색
export async function allOpenJobs(env, limit = 1000) {
  const { results } = await env.DB.prepare(
    "SELECT * FROM jobs WHERE status = 'open' ORDER BY collected_at DESC LIMIT ?",
  ).bind(limit).all();
  return (results || []).map(jobRowToPublic);
}

function defaultParsed() {
  return {
    query: "", region_key: "", region_city: "", region_kind: "", trade: "",
    min_daily: null, kind: "", daily_only: false, radius_km: null, when: "",
  };
}

export async function searchJobs(env, params = {}) {
  const parsed = params.query ? parseQuery(params.query) : defaultParsed();
  if (params.region) {
    const hit = matchRegion(params.region);
    parsed.region_key = params.region;
    parsed.region_city = (hit && hit.name) || params.region;
  }
  if (params.trade) parsed.trade = String(params.trade);
  if (params.min_daily) {
    const n = Number(String(params.min_daily).replace(/[^\d]/g, ""));
    if (Number.isFinite(n) && n > 0) parsed.min_daily = n;
  }
  if (params.daily_only === true || params.daily_only === "1" || params.daily_only === "true") parsed.daily_only = true;
  if (params.kind) parsed.kind = String(params.kind);

  let radius = params.radius_km != null && params.radius_km !== "" ? Number(params.radius_km) : null;
  if (!Number.isFinite(radius)) radius = null;
  const anchor = makeAnchor({ lat: params.lat, lng: params.lng, near: params.near });
  if (anchor && radius == null) radius = 20;

  const limit = Math.min(Math.max(Number(params.limit) || 20, 1), 100);
  const rows = await allOpenJobs(env);
  const relaxed = [];

  let jobs = scoreJobs(rows, parsed, anchor, radius);
  if (!jobs.length && parsed.trade) {
    const loose = { ...parsed, trade: "" };
    jobs = scoreJobs(rows, loose, anchor, radius);
    if (jobs.length) relaxed.push("공종 조건을 빼고 가까운 곳부터 보여드려요");
  }
  if (!jobs.length && parsed.region_city && !anchor) {
    const sido = parsed.region_city.split(" ")[0];
    if (sido && sido !== parsed.region_city) {
      const loose = { ...parsed, region_city: sido, region_key: sido };
      jobs = scoreJobs(rows, loose, anchor, radius);
      if (jobs.length) relaxed.push(`${parsed.region_key} 안에는 지금 공고가 없어 ${sido} 전체를 보여드려요`);
    }
  }
  return {
    parsed,
    anchor,
    radius_km: radius,
    summary: summaryLine(parsed),
    relaxed,
    count: Math.min(jobs.length, limit),
    total: jobs.length,
    jobs: jobs.slice(0, limit),
  };
}

export async function getJob(env, id) {
  const row = await env.DB.prepare("SELECT * FROM jobs WHERE id = ?").bind(id).first();
  return row ? jobRowToPublic(row) : null;
}

// ------------------------------------------------------------------ 공고 등록
function toInt(value, fallback = 0) {
  const n = parseInt(String(value == null ? "" : value).replace(/[^\d-]/g, ""), 10);
  return Number.isFinite(n) ? n : fallback;
}

export async function createJob(env, body = {}, request = null, origin = "") {
  if (!body.consent) {
    return { status: 400, body: { ok: false, error: "consent_required", message: "공개 게시에 동의해야 보드에 올릴 수 있어요." } };
  }
  const text = String(body.text || "").trim();
  const parsed = text ? parseRecruitText(text) : {
    title: "", region: "", trade: "기타", headcount: 1, pay: null, pay_type: "일급",
    contact: "", company: "", meeting: "", supplies: "", work_date: "",
  };
  const pick = (key, fallback) => (body[key] === undefined || body[key] === null || body[key] === "" ? fallback : body[key]);

  const title = String(pick("title", parsed.title) || "").trim() || "현장 인력 모집";
  const region = String(pick("region", parsed.region) || "").trim();
  const trade = String(pick("trade", parsed.trade) || "기타").trim();
  const payType = String(pick("pay_type", parsed.pay_type) || "일급").trim();
  const headcount = Math.min(Math.max(toInt(pick("headcount", parsed.headcount), 1), 1), 999);
  const payRaw = pick("pay", parsed.pay);
  const pay = payRaw === null || payRaw === undefined || payRaw === "" ? null : toInt(payRaw, 0) || null;
  const contact = normalizePhone(pick("contact", parsed.contact)) || String(pick("contact", parsed.contact) || "").trim();
  if (!contact) {
    return { status: 400, body: { ok: false, error: "contact_required", message: "공개 게시에는 연락처가 필요해요. (근로자가 바로 지원할 수 있게)" } };
  }
  if (pay && !minWageOk(pay, payType)) {
    return {
      status: 400,
      body: {
        ok: false, error: "below_minimum_wage",
        message: `일당 ${pay.toLocaleString("ko-KR")}원은 8시간 기준 최저임금(${MIN_DAILY_8H.toLocaleString("ko-KR")}원)보다 낮아 게시할 수 없어요. (직업안정법 제25조)`,
        min_wage: { hourly: MIN_WAGE_2026, daily_8h: MIN_DAILY_8H },
      },
    };
  }

  const meta = clientMeta(request);
  const hourAgo = hoursAgoIso(1);
  const recent = await env.DB.prepare(
    "SELECT COUNT(*) AS n FROM jobs WHERE ip_hash = ? AND created_at >= ?",
  ).bind(meta.ip, hourAgo).first();
  if (meta.ip && Number(recent?.n || 0) >= 20) {
    return { status: 429, body: { ok: false, error: "rate_limited", message: "같은 곳에서 너무 많이 올렸어요. 잠시 뒤 다시 시도해 주세요." } };
  }

  const now = isoNow();
  const workDate = String(pick("work_date", parsed.work_date) || "");
  const spot = region ? resolveRegion(region) : null;
  const id = `inbound:${randomId(6)}`;
  const manageCode = randomCode(8);
  const manageHash = await sha256Hex(manageCode);
  const hourly = pay ? (payType === "일급" ? Math.round(pay / 8) : pay) : null;
  const publicBase = String(env.PUBLIC_BASE || origin || "").replace(/\/+$/, "");

  const record = {
    id,
    source: "inbound",
    source_name: SOURCES.inbound.name,
    source_url: publicBase ? `${publicBase}/tool#published-${id.replace("inbound:", "")}` : "/tool",
    title,
    company: String(pick("company", parsed.company) || body.poster || "").trim(),
    region: region || "지역 미표기",
    sido: sidoOf(region),
    region_label: sidoOf(region),
    region_group: 0,
    trade,
    employment_type: "일용직",
    work_kind: "일용",
    headcount,
    filled: 0,
    work_date: workDate,
    pay_type: payType,
    pay,
    pay_min: pay,
    pay_max: pay,
    pay_text: pay ? `${pay.toLocaleString("ko-KR")}원` : "급여 협의",
    hourly_equiv: hourly,
    minwage_ok: minWageOk(pay, payType) ? 1 : 0,
    contact,
    meeting: String(pick("meeting", parsed.meeting) || ""),
    supplies: String(pick("supplies", parsed.supplies) || ""),
    description: String(pick("note", "") || "").slice(0, 500),
    lat: spot ? spot.lat : null,
    lng: spot ? spot.lng : null,
    geo_label: spot ? spot.label : "",
    geo_precision: spot ? spot.precision : "",
    posted_at: todayKst(),
    deadline: workDate || "",
    collected_at: now,
    created_at: now,
    status: "open",
    manage_hash: manageHash,
    ip_hash: meta.ip,
    applications: 0,
  };

  await env.DB.prepare(`INSERT INTO jobs (
      id, source, source_name, source_url, title, company, region, sido, region_label, region_group,
      trade, employment_type, work_kind, headcount, filled, work_date, pay_type, pay, pay_min, pay_max,
      pay_text, hourly_equiv, minwage_ok, contact, meeting, supplies, description,
      lat, lng, geo_label, geo_precision, posted_at, deadline, collected_at, created_at,
      status, manage_hash, ip_hash, applications
    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)`)
    .bind(
      record.id, record.source, record.source_name, record.source_url, record.title, record.company,
      record.region, record.sido, record.region_label, record.region_group, record.trade,
      record.employment_type, record.work_kind, record.headcount, record.filled, record.work_date,
      record.pay_type, record.pay, record.pay_min, record.pay_max, record.pay_text, record.hourly_equiv,
      record.minwage_ok, record.contact, record.meeting, record.supplies, record.description,
      record.lat, record.lng, record.geo_label, record.geo_precision, record.posted_at, record.deadline,
      record.collected_at, record.created_at, record.status, record.manage_hash, record.ip_hash,
      record.applications,
    ).run();

  await env.DB.prepare(
    "INSERT INTO collect_logs (ran_at, source, ok, count, detail) VALUES (?,?,?,?,?)",
  ).bind(now, "inbound", 1, 1, JSON.stringify({ id, title, region })).run();

  return {
    status: 201,
    body: {
      ok: true,
      id,
      manage_code: manageCode,
      job: jobRowToPublic(record),
      search_query: `${region} ${TRADE_LABEL[trade] || ""}`.trim(),
      search_url: `/?q=${encodeURIComponent(`${region} ${TRADE_LABEL[trade] || ""}`.trim())}`,
      withdraw: { method: "DELETE", path: `/api/v1/jobs/${encodeURIComponent(id)}`, body: { manage_code: manageCode } },
      note: "manage_code 는 이 공고를 내릴 때만 쓰는 코드입니다. 지금 한 번만 보여드려요.",
      billing_enabled: billingEnabled(env),
      billed_krw: 0,
    },
  };
}

export async function verifyManageCode(env, id, code) {
  if (!code) return false;
  const row = await env.DB.prepare("SELECT manage_hash FROM jobs WHERE id = ?").bind(id).first();
  if (!row || !row.manage_hash) return false;
  return (await sha256Hex(String(code).trim().toUpperCase())) === row.manage_hash
    || (await sha256Hex(String(code).trim())) === row.manage_hash;
}

export async function closeJob(env, id, code) {
  const job = await env.DB.prepare("SELECT id, source, status, manage_hash FROM jobs WHERE id = ?").bind(id).first();
  if (!job) return { status: 404, body: { ok: false, error: "not_found" } };
  if (job.source !== "inbound") {
    return { status: 403, body: { ok: false, error: "not_editable", message: "공공 수집 공고는 여기서 내릴 수 없어요. (원문 기관 기준)" } };
  }
  if (!(await verifyManageCode(env, id, code))) {
    return { status: 403, body: { ok: false, error: "bad_manage_code", message: "내리기 코드가 맞지 않아요." } };
  }
  await env.DB.prepare("UPDATE jobs SET status = 'closed' WHERE id = ?").bind(id).run();
  await env.DB.prepare(
    "INSERT INTO collect_logs (ran_at, source, ok, count, detail) VALUES (?,?,?,?,?)",
  ).bind(isoNow(), "inbound", 1, 0, JSON.stringify({ closed: id })).run();
  return { status: 200, body: { ok: true, id, status: "closed" } };
}

// ------------------------------------------------------------------ 지원 접수
export async function applyToJob(env, payload = {}, request = null, surface = "web") {
  const jobId = String(payload.job_id || payload.id || "").trim();
  if (!jobId) return { status: 400, body: { ok: false, error: "job_id_required" } };
  const row = await env.DB.prepare("SELECT * FROM jobs WHERE id = ?").bind(jobId).first();
  if (!row) return { status: 404, body: { ok: false, error: "not_found", message: "공고를 찾지 못했어요." } };
  if (row.status !== "open") return { status: 409, body: { ok: false, error: "job_closed", message: "이미 내려간 공고예요." } };
  if (!Number(row.minwage_ok ?? 1)) return { status: 400, body: { ok: false, error: "blocked_minwage" } };

  const name = String(payload.name || "").trim().slice(0, 40);
  if (!name) return { status: 400, body: { ok: false, error: "name_required", message: "이름을 적어 주세요." } };
  const phone = normalizePhone(payload.phone);
  if (!phone) {
    return { status: 400, body: { ok: false, error: "phone_required", message: "연락처를 정확히 적어 주세요. (예: 010-1234-5678)" } };
  }
  const job = jobRowToPublic(row);
  const meta = clientMeta(request);
  const now = isoNow();

  // 같은 곳에서 한 시간에 30건 넘게 넣으면 막는다(지원서 도배 방지).
  if (meta.ip) {
    const recent = await env.DB.prepare(
      "SELECT COUNT(*) AS n FROM applications WHERE ip_hash = ? AND created_at >= ?",
    ).bind(meta.ip, hoursAgoIso(1)).first();
    if (Number(recent?.n || 0) >= 30) {
      return { status: 429, body: { ok: false, error: "rate_limited", message: "지원 접수가 너무 많았어요. 잠시 뒤 다시 시도해 주세요." } };
    }
  }

  const dupe = await env.DB.prepare(
    "SELECT lead_id, created_at FROM applications WHERE job_id = ? AND phone = ? AND created_at >= ? ORDER BY id DESC LIMIT 1",
  ).bind(jobId, phone, hoursAgoIso(1)).first();
  if (dupe) {
    return {
      status: 200,
      body: {
        ok: true, duplicate: true, lead_id: dupe.lead_id, job_id: jobId,
        message: "같은 공고에 이미 접수돼 있어요. 소장님이 확인하면 연락드립니다.",
        connect: buildConnect(job, phone),
        billing_enabled: billingEnabled(env), billed_krw: 0,
      },
    };
  }

  const leadId = `ld_${randomId(6)}`;
  const trade = String(payload.trade || job.trade || "").slice(0, 40);
  const availableDate = String(payload.available_date || payload.date || job.work_date || "").slice(0, 20);
  const memo = String(payload.memo || "").slice(0, 300);
  const insertApp = env.DB.prepare(`INSERT INTO applications (
      lead_id, job_id, name, phone, trade, available_date, memo, surface, channel, created_at, ip_hash, ua
    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)`)
    .bind(leadId, jobId, name, phone, trade, availableDate, memo, surface,
      String(payload.channel || "crewpass"), now, meta.ip, meta.ua);
  const insertLead = env.DB.prepare(`INSERT INTO leads (
      lead_id, created_at, job_id, kind, surface, name, phone, sponsored, billed, amount_krw, ua, ip_hash, meta
    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)`)
    .bind(leadId, now, jobId, "apply", surface, name, phone, Number(row.sponsored || 0), 0, 0,
      meta.ua, meta.ip, JSON.stringify({ trade, available_date: availableDate }));
  const bump = env.DB.prepare("UPDATE jobs SET applications = applications + 1 WHERE id = ?").bind(jobId);

  if (env.DB.batch) await env.DB.batch([insertApp, insertLead, bump]);
  else { await insertApp.run(); await insertLead.run(); await bump.run(); }

  return {
    status: 201,
    body: {
      ok: true,
      lead_id: leadId,
      job_id: jobId,
      applied_at: now,
      status_label: "접수 완료",
      job: {
        id: job.id, title: job.title, region: job.region, company: job.company,
        pay_text: job.pay_text, work_date: job.work_date, source: job.source,
        contact: job.contact, source_url: job.source_url,
      },
      worker: { name, phone, trade, available_date: availableDate, memo },
      connect: buildConnect(job, phone),
      message: job.source === "inbound"
        ? "지원 내용이 소장님께 바로 전달됩니다. 현장 집합 시간과 준비물은 공고 카드에서 확인하세요."
        : "지원 내용이 기록됐어요. 공공 공고는 원문에서 직접 지원해야 합니다.",
      billing_enabled: billingEnabled(env),
      billed_krw: 0,
      note: "실업급여 수급 기간에는 접수·연결 모두 무료이며 과금하지 않습니다.",
    },
  };
}

function buildConnect(job, workerPhone = "") {
  if (job.source === "inbound" && job.contact) {
    const tel = String(job.contact).replace(/[^\d]/g, "");
    return {
      type: "phone",
      contact: job.contact,
      tel: `tel:${tel}`,
      sms: `sms:${tel}?body=${encodeURIComponent(`[크루패스] ${job.title} 지원 문의드립니다.`)}`,
      message: `소장님께 지원서가 전달됩니다. 급하면 ${job.contact} 로 바로 전화하셔도 됩니다.`,
    };
  }
  return {
    type: "link",
    url: job.source_url || "",
    message: "공공 공고는 원문에서 지원해야 합니다. 원문 링크로 이동해 확인하세요.",
  };
}

// ------------------------------------------------------------------ 리드
export async function addLead(env, payload = {}, request = null) {
  const jobId = String(payload.job_id || "").trim();
  const kind = String(payload.kind || "link");
  if (!LEAD_KINDS.includes(kind)) {
    return { status: 400, body: { ok: false, error: "bad_kind", allowed: LEAD_KINDS } };
  }
  const row = jobId ? await env.DB.prepare("SELECT * FROM jobs WHERE id = ?").bind(jobId).first() : null;
  if (jobId && !row) return { status: 404, body: { ok: false, error: "not_found" } };
  if (row && !Number(row.minwage_ok ?? 1)) return { status: 400, body: { ok: false, error: "blocked_minwage" } };

  const job = row ? jobRowToPublic(row) : null;
  const url = job ? (job.contact ? `tel:${String(job.contact).replace(/[^\d]/g, "")}` : job.source_url || "") : "";
  const meta = clientMeta(request);
  const leadId = `ld_${randomId(6)}`;
  const sponsored = Number(row?.sponsored || 0);
  const billed = Boolean(billingEnabled(env) && sponsored);
  const amount = billed ? (kind === "call" ? PRICE.lead_call : PRICE.lead_apply) : 0;

  await env.DB.prepare(`INSERT INTO leads (
      lead_id, created_at, job_id, kind, surface, name, phone, sponsored, billed, amount_krw, ua, ip_hash, meta
    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)`)
    .bind(leadId, isoNow(), jobId || null, kind, String(payload.surface || "web"), null, null,
      sponsored, billed ? 1 : 0, amount, meta.ua, meta.ip, null).run();

  return {
    status: 200,
    body: {
      ok: true, lead_id: leadId, url, kind,
      billing_enabled: billingEnabled(env), billed_krw: amount,
      note: billingEnabled(env) ? "" : "실업급여 수급 중이라 과금하지 않습니다.",
    },
  };
}

// ------------------------------------------------------------------ 소장 화면(지원자 명단)
export async function listApplications(env, jobId, code) {
  if (!(await verifyManageCode(env, jobId, code))) {
    return { status: 403, body: { ok: false, error: "bad_manage_code", message: "내리기 코드가 필요해요." } };
  }
  const { results } = await env.DB.prepare(
    "SELECT lead_id, name, phone, trade, available_date, memo, surface, created_at FROM applications WHERE job_id = ? ORDER BY id DESC LIMIT 200",
  ).bind(jobId).all();
  return {
    status: 200,
    body: {
      ok: true, job_id: jobId, count: (results || []).length,
      applications: results || [],
      guide: "지원자에게 직접 연락해 출역을 확정하세요. 크루패스는 알선·채용 확정을 하지 않습니다.",
    },
  };
}

// ------------------------------------------------------------------ 대시보드
export async function dashboard(env, { token = "", admin = false } = {}) {
  const db = env.DB;
  const now = isoNow();
  const todayStart = dayStartIso();
  const [total, inbound, open, appsTotal, appsToday, leadsTotal, leadsToday, sponsorsActive, closed] = await Promise.all([
    db.prepare("SELECT COUNT(*) AS n FROM jobs").first(),
    db.prepare("SELECT COUNT(*) AS n FROM jobs WHERE source = 'inbound'").first(),
    db.prepare("SELECT COUNT(*) AS n FROM jobs WHERE status = 'open'").first(),
    db.prepare("SELECT COUNT(*) AS n FROM applications").first(),
    db.prepare("SELECT COUNT(*) AS n FROM applications WHERE created_at >= ?").bind(todayStart).first(),
    db.prepare("SELECT COUNT(*) AS n FROM leads").first(),
    db.prepare("SELECT COUNT(*) AS n FROM leads WHERE created_at >= ?").bind(todayStart).first(),
    db.prepare("SELECT COUNT(*) AS n FROM sponsors WHERE until_at >= ?").bind(now).first(),
    db.prepare("SELECT COUNT(*) AS n FROM jobs WHERE status = 'closed'").first(),
  ]);
  const byKind = await db.prepare("SELECT kind, COUNT(*) AS n FROM leads GROUP BY kind").all();
  const bySurface = await db.prepare("SELECT surface, COUNT(*) AS n FROM applications GROUP BY surface").all();
  const publicJobs = Number(total?.n || 0) - Number(inbound?.n || 0);

  const body = {
    ok: true,
    updated_at: now,
    billing: {
      enabled: billingEnabled(env),
      note: billingEnabled(env) ? "과금이 켜져 있습니다." : "실업급여 수급 기간에는 매출·청구가 발생하지 않습니다(스위치 OFF).",
      price: PRICE,
    },
    jobs: {
      total: Number(total?.n || 0),
      public_collected: Math.max(0, publicJobs),
      inbound: Number(inbound?.n || 0),
      open: Number(open?.n || 0),
      closed: Number(closed?.n || 0),
    },
    applications: {
      total: Number(appsTotal?.n || 0),
      today: Number(appsToday?.n || 0),
      by_surface: Object.fromEntries((bySurface.results || []).map((r) => [r.surface || "web", Number(r.n)])),
    },
    leads: {
      total: Number(leadsTotal?.n || 0),
      today: Number(leadsToday?.n || 0),
      by_kind: Object.fromEntries((byKind.results || []).map((r) => [r.kind, Number(r.n)])),
    },
    sponsors: { active: Number(sponsorsActive?.n || 0) },
    min_wage_2026: MIN_WAGE_2026,
    min_daily_8h: MIN_DAILY_8H,
  };

  if (admin) {
    const recentApps = await db.prepare(
      "SELECT j.title, a.name, a.phone, a.trade, a.created_at, a.surface FROM applications a LEFT JOIN jobs j ON j.id = a.job_id ORDER BY a.id DESC LIMIT 10",
    ).all();
    const recentJobs = await db.prepare(
      "SELECT id, title, region, created_at, status, applications FROM jobs WHERE source = 'inbound' ORDER BY created_at DESC LIMIT 10",
    ).all();
    body.recent_applications = recentApps.results || [];
    body.recent_jobs = recentJobs.results || [];
  }
  return { status: 200, body };
}

// ------------------------------------------------------------------ 스폰서
export async function sponsorJob(env, jobId, code, days = 7) {
  const row = await env.DB.prepare("SELECT * FROM jobs WHERE id = ?").bind(jobId).first();
  if (!row) return { status: 404, body: { ok: false, error: "not_found" } };
  if (row.source !== "inbound") return { status: 403, body: { ok: false, error: "not_editable" } };
  if (!(await verifyManageCode(env, jobId, code))) {
    return { status: 403, body: { ok: false, error: "bad_manage_code" } };
  }
  const nDays = [7, 30].includes(Number(days)) ? Number(days) : 7;
  const priceKey = nDays >= 30 ? "sponsored_slot_30d" : "sponsored_slot_7d";
  if (billingEnabled(env)) {
    return {
      status: 402,
      body: { ok: false, error: "payment_required", price_krw: PRICE[priceKey], message: "유료 스폰서 슬롯은 결제 연동 후 열립니다." },
    };
  }
  const now = new Date();
  const until = isoNow(new Date(now.getTime() + nDays * 24 * 3600 * 1000));
  await env.DB.prepare("UPDATE jobs SET sponsored = 1, sponsored_until = ? WHERE id = ?").bind(until, jobId).run();
  await env.DB.prepare(
    "INSERT INTO sponsors (job_id, started_at, until_at, days, price_krw, billed, created_at) VALUES (?,?,?,?,?,?,?)",
  ).bind(jobId, isoNow(now), until, nDays, 0, 0, isoNow(now)).run();
  return {
    status: 200,
    body: { ok: true, id: jobId, sponsored: true, until_at: until, days: nDays, price_krw: 0, billing_enabled: false,
      message: "베타 기간에는 무료로 상단 추천에 올라갑니다." },
  };
}

// ------------------------------------------------------------------ 공공 공고 일괄 적재(운영자)
export async function bulkUpsertJobs(env, jobs = []) {
  if (!Array.isArray(jobs) || !jobs.length) {
    return { status: 400, body: { ok: false, error: "empty", message: "jobs 배열이 필요해요." } };
  }
  if (jobs.length > 500) {
    return { status: 413, body: { ok: false, error: "too_many", message: "한 번에 500건까지 올릴 수 있어요." } };
  }
  const stmts = [];
  const now = isoNow();
  for (const job of jobs) {
    if (!job || !job.id || !job.title) continue;
    stmts.push(env.DB.prepare(`INSERT INTO jobs (
        id, source, source_name, source_url, title, company, region, sido, region_label, region_group,
        trade, employment_type, work_kind, headcount, filled, pay_type, pay, pay_min, pay_max, pay_text,
        hourly_equiv, minwage_ok, contact, description, lat, lng, geo_label, geo_precision,
        posted_at, deadline, collected_at, created_at, status, sponsored, sponsored_until, applications
      ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
      ON CONFLICT(id) DO UPDATE SET
        title = excluded.title, company = excluded.company, region = excluded.region, sido = excluded.sido,
        region_label = excluded.region_label, trade = excluded.trade, employment_type = excluded.employment_type,
        work_kind = excluded.work_kind, pay_type = excluded.pay_type, pay = excluded.pay,
        pay_min = excluded.pay_min, pay_max = excluded.pay_max, pay_text = excluded.pay_text,
        hourly_equiv = excluded.hourly_equiv, minwage_ok = excluded.minwage_ok, contact = excluded.contact,
        description = excluded.description, lat = excluded.lat, lng = excluded.lng,
        geo_label = excluded.geo_label, geo_precision = excluded.geo_precision, posted_at = excluded.posted_at,
        deadline = excluded.deadline, collected_at = excluded.collected_at`)
      .bind(
        String(job.id), "eum", job.source_name || SOURCES.eum.name, job.source_url || "",
        String(job.title), job.company || "", job.region || "", job.sido || sidoOf(job.region || ""),
        job.region_label || sidoOf(job.region || ""), Number(job.region_group || 0), job.trade || "기타",
        job.employment_type || "", job.work_kind || "", Number(job.headcount || 1), Number(job.filled || 0),
        job.pay_type || "", Number(job.pay_min || 0) || null, Number(job.pay_min || 0) || null,
        Number(job.pay_max || job.pay_min || 0) || null, job.pay_text || "",
        Number(job.hourly_equiv || 0) || null, job.minwage_ok === false ? 0 : 1, job.contact || "",
        job.description || "", job.lat == null ? null : Number(job.lat), job.lng == null ? null : Number(job.lng),
        job.geo_label || "", job.geo_precision || "", job.posted_at || "", job.deadline || "",
        job.collected_at || now, now, "open", Number(job.sponsored || 0), job.sponsored_until || null, 0,
      ));
  }
  if (!stmts.length) return { status: 400, body: { ok: false, error: "invalid_jobs" } };
  for (let i = 0; i < stmts.length; i += 100) {
    await env.DB.batch(stmts.slice(i, i + 100));
  }
  const count = await env.DB.prepare("SELECT COUNT(*) AS n FROM jobs WHERE source = 'eum'").first();
  await env.DB.prepare(
    "INSERT INTO collect_logs (ran_at, source, ok, count, detail) VALUES (?,?,?,?,?)",
  ).bind(now, "eum", 1, stmts.length, JSON.stringify({ upserted: stmts.length })).run();
  return { status: 200, body: { ok: true, upserted: stmts.length, public_jobs: Number(count?.n || 0), updated_at: now } };
}

export async function lastCollectLogs(env, limit = 5) {
  const { results } = await env.DB.prepare(
    "SELECT ran_at, source, ok, count, detail FROM collect_logs ORDER BY id DESC LIMIT ?",
  ).bind(limit).all();
  return results || [];
}
