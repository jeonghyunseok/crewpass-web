// 크루패스(CrewPass) 실시간 백엔드 — Cloudflare Workers + D1 (무료 티어, 0원)
//
//  GET    /                          서비스 안내
//  GET    /api/v1/health             상태·DB 확인
//  GET    /api/v1/jobs               공고 검색(반경·공종·일당, 상단 추천 우선)
//  POST   /api/v1/jobs               소장 공고 등록(공개 동의 + 최저임금 검증 + manage_code)
//  GET    /api/v1/jobs/:id           공고 상세
//  DELETE /api/v1/jobs/:id           manage_code 로 내리기
//  POST   /api/v1/jobs/:id/close     내리기(같은 동작)
//  GET    /api/v1/jobs/:id/applications   소장용 지원자 명단(manage_code)
//  POST   /api/v1/jobs/:id/sponsor   상단 추천(베타 무료)
//  POST   /api/v1/apply              실시간 출역 지원 접수
//  POST   /api/v1/leads              전화·원문·MCP 연결 리드
//  GET    /api/v1/dashboard          집계(공고·지원·리드·과금 스위치)
//  GET    /api/v1/sources            출처·라이선스·수집 로그
//  POST   /api/v1/admin/jobs/bulk    공공 수집 공고 일괄 적재(운영자 토큰)
//  POST   /mcp                       MCP JSON-RPC (search_jobs·get_job·apply_job·connect_job·list_sources)
//  GET    /openapi.json, /mcp.json, /llms.txt

import {
  addLead, applyToJob, billingEnabled, bulkUpsertJobs, closeJob, createJob,
  dashboard, getJob, isoNow, lastCollectLogs, listApplications, searchJobs, sponsorJob,
} from "./store.js";
import { handleMcp, mcpInfo, MCP_PROTOCOL } from "./mcp.js";
import { openApiSpec } from "./openapi.js";
import {
  MIN_DAILY_8H, MIN_WAGE_2026, PRICE, SOURCES, TRADE_KEYS, WAGE_SOURCE,
} from "./taxonomy.js";

const JSON_HEADERS = { "content-type": "application/json; charset=utf-8" };

function corsHeaders(env) {
  return {
    "access-control-allow-origin": env?.CORS_ORIGIN || "*",
    "access-control-allow-methods": "GET, POST, DELETE, OPTIONS",
    "access-control-allow-headers": "Content-Type, Authorization, X-Admin-Token, X-Manage-Code",
    "access-control-max-age": "86400",
    vary: "Origin",
  };
}

function json(env, data, status = 200, extra = {}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { ...JSON_HEADERS, ...corsHeaders(env), "cache-control": "no-store", ...extra },
  });
}

function text(env, body, status = 200, type = "text/plain; charset=utf-8") {
  return new Response(body, { status, headers: { "content-type": type, ...corsHeaders(env) } });
}

async function readBody(request) {
  if (request.method === "GET" || request.method === "HEAD") return {};
  const raw = await request.text();
  if (!raw) return {};
  try {
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return null;
  }
}

function isAdmin(env, request, url) {
  const expected = String(env.ADMIN_TOKEN || "");
  if (!expected) return false;
  const given = url.searchParams.get("token") || request.headers.get("x-admin-token") || "";
  return given && given === expected;
}

function originOf(request) {
  const url = new URL(request.url);
  return `${url.protocol}//${url.host}`;
}

function allowFallback(handlers) {
  // DB 가 없을 때도 화면이 죽지 않도록 안내를 돌려준다.
  return handlers;
}

export default {
  async fetch(request, env = {}) {
    const url = new URL(request.url);
    const path = url.pathname.replace(/\/+$/, "") || "/";
    const method = request.method.toUpperCase();

    if (method === "OPTIONS") {
      return new Response(null, { status: 204, headers: corsHeaders(env) });
    }

    try {
      if (path === "/") {
        return json(env, {
          ok: true,
          service: "crewpass",
          name: "크루패스 실시간 API",
          version: "1.0.0",
          stack: "Cloudflare Workers + D1",
          description: "전국 건설 일용 공고 검색 · 소장 공고 등록 · 실시간 출역 지원 접수 · AI 비서 MCP",
          endpoints: [
            "GET /api/v1/jobs", "POST /api/v1/jobs", "GET /api/v1/jobs/:id", "DELETE /api/v1/jobs/:id",
            "POST /api/v1/apply", "POST /api/v1/leads", "GET /api/v1/dashboard", "GET /api/v1/sources",
            "POST /mcp", "GET /openapi.json",
          ],
          billing_enabled: billingEnabled(env),
          min_wage_2026: MIN_WAGE_2026,
        });
      }

      if (path === "/robots.txt") {
        return text(env, ["User-agent: *", "Allow: /", "Disallow: /api/v1/dashboard", ""].join("\n"));
      }

      if (path === "/api/v1/health") {
        let dbOk = true, counts = null, dbError = null;
        try {
          counts = await env.DB.prepare(
            "SELECT (SELECT COUNT(*) FROM jobs WHERE status='open') AS open_jobs, (SELECT COUNT(*) FROM applications) AS applications",
          ).first();
        } catch (err) {
          dbOk = false;
          dbError = String(err && err.message || err);
        }
        return json(env, {
          ok: dbOk,
          service: "crewpass",
          version: "1.0.0",
          time: isoNow(),
          db: { ok: dbOk, error: dbError, counts },
          billing_enabled: billingEnabled(env),
          min_wage_2026: MIN_WAGE_2026,
        }, dbOk ? 200 : 503);
      }

      // ------------------------------------------------------------- 공고 검색/등록
      if (path === "/api/v1/jobs" && method === "GET") {
        const q = url.searchParams;
        const result = await searchJobs(env, {
          query: q.get("q") || "",
          region: q.get("region") || "",
          trade: q.get("trade") || "",
          min_daily: q.get("min_daily") || "",
          daily_only: q.get("daily_only") || "",
          kind: q.get("kind") || "",
          lat: q.get("lat"), lng: q.get("lng"), near: q.get("near") || "",
          radius_km: q.get("radius_km") || q.get("radius"),
          limit: q.get("limit"),
        });
        return json(env, {
          ok: true,
          query: result.parsed,
          anchor: result.anchor,
          radius_km: result.radius_km,
          summary: result.summary,
          count: result.count,
          total: result.total,
          relaxed: result.relaxed,
          jobs: result.jobs,
          sponsored_first: true,
          attribution: "공고 원문과 출처는 각 항목의 source_url 에 있습니다. 최저임금 미달 공고는 제외됩니다.",
        });
      }

      if (path === "/api/v1/jobs" && method === "POST") {
        const body = await readBody(request);
        if (body === null) return json(env, { ok: false, error: "bad_json" }, 400);
        const result = await createJob(env, body, request, originOf(request));
        return json(env, result.body, result.status);
      }

      // ------------------------------------------------------------- 공고 하나
      const seg = path.split("/").filter(Boolean);
      if (seg[0] === "api" && seg[1] === "v1" && seg[2] === "jobs" && seg[3] && seg.length <= 5) {
        const id = decodeURIComponent(seg[3]);
        if (seg.length === 4 && method === "GET") {
          const job = await getJob(env, id);
          if (!job) return json(env, { ok: false, error: "not_found" }, 404);
          return json(env, { ok: true, job });
        }
        if (seg.length === 4 && method === "DELETE") {
          const body = (await readBody(request)) || {};
          const code = body.manage_code || url.searchParams.get("manage_code") || request.headers.get("x-manage-code") || "";
          const result = await closeJob(env, id, code);
          return json(env, result.body, result.status);
        }
        if (seg.length === 5 && seg[4] === "close" && method === "POST") {
          const body = (await readBody(request)) || {};
          const code = body.manage_code || url.searchParams.get("manage_code") || request.headers.get("x-manage-code") || "";
          const result = await closeJob(env, id, code);
          return json(env, result.body, result.status);
        }
        if (seg.length === 5 && seg[4] === "sponsor" && method === "POST") {
          const body = (await readBody(request)) || {};
          const result = await sponsorJob(env, id, body.manage_code || url.searchParams.get("manage_code") || "", body.days || 7);
          return json(env, result.body, result.status);
        }
        if (seg.length === 5 && seg[4] === "applications" && method === "GET") {
          const code = url.searchParams.get("manage_code") || request.headers.get("x-manage-code") || "";
          const result = await listApplications(env, id, code);
          return json(env, result.body, result.status);
        }
      }

      // ------------------------------------------------------------- 지원 접수
      if (path === "/api/v1/apply" && method === "POST") {
        const body = await readBody(request);
        if (body === null) return json(env, { ok: false, error: "bad_json" }, 400);
        const surface = ["web", "mcp", "api"].includes(body.surface) ? body.surface : "web";
        const result = await applyToJob(env, body, request, surface);
        return json(env, result.body, result.status);
      }

      // ------------------------------------------------------------- 리드
      if (path === "/api/v1/leads" && method === "POST") {
        const body = await readBody(request);
        if (body === null) return json(env, { ok: false, error: "bad_json" }, 400);
        const result = await addLead(env, body, request);
        return json(env, result.body, result.status);
      }
      if (path === "/api/v1/leads" && method === "GET") {
        if (!isAdmin(env, request, url)) return json(env, { ok: false, error: "forbidden" }, 403);
        const { results } = await env.DB.prepare(
          "SELECT kind, COUNT(*) AS n FROM leads GROUP BY kind",
        ).all();
        return json(env, {
          ok: true,
          billing_enabled: billingEnabled(env),
          price: PRICE,
          by_kind: Object.fromEntries((results || []).map((r) => [r.kind, Number(r.n)])),
        });
      }

      // ------------------------------------------------------------- 대시보드
      if (path === "/api/v1/dashboard" && method === "GET") {
        const result = await dashboard(env, { token: url.searchParams.get("token") || "", admin: isAdmin(env, request, url) });
        return json(env, result.body, result.status);
      }

      // ------------------------------------------------------------- 출처·통계
      if (path === "/api/v1/sources" && method === "GET") {
        const logs = await lastCollectLogs(env, 5);
        return json(env, {
          ok: true,
          sources: Object.values(SOURCES),
          logs,
          min_wage_2026: MIN_WAGE_2026,
          min_daily_8h: MIN_DAILY_8H,
          wage_source: WAGE_SOURCE,
          billing_enabled: billingEnabled(env),
          now: isoNow(),
        });
      }
      if (path === "/api/v1/stats" && method === "GET") {
        const open = await env.DB.prepare("SELECT COUNT(*) AS n FROM jobs WHERE status='open'").first();
        const inbound = await env.DB.prepare("SELECT COUNT(*) AS n FROM jobs WHERE source='inbound'").first();
        const apps = await env.DB.prepare("SELECT COUNT(*) AS n FROM applications").first();
        return json(env, {
          ok: true,
          open_jobs: Number(open?.n || 0),
          inbound_jobs: Number(inbound?.n || 0),
          applications: Number(apps?.n || 0),
          billing_enabled: billingEnabled(env),
        });
      }

      // ------------------------------------------------------------- 운영자: 공공 공고 적재
      if (path === "/api/v1/admin/jobs/bulk" && method === "POST") {
        if (!isAdmin(env, request, url)) return json(env, { ok: false, error: "forbidden", message: "운영자 토큰이 필요해요." }, 403);
        const body = await readBody(request);
        if (body === null) return json(env, { ok: false, error: "bad_json" }, 400);
        const result = await bulkUpsertJobs(env, body.jobs || []);
        return json(env, result.body, result.status);
      }

      // ------------------------------------------------------------- MCP
      if (path === "/mcp" && method === "POST") {
        const body = await readBody(request);
        if (body === null) {
          return json(env, { jsonrpc: "2.0", id: null, error: { code: -32700, message: "Parse error" } }, 400);
        }
        const ctx = { request };
        if (Array.isArray(body)) {
          const replies = [];
          for (const msg of body) {
            const reply = await handleMcp(env, msg, ctx);
            if (reply) replies.push(reply);
          }
          return json(env, replies);
        }
        const reply = await handleMcp(env, body, ctx);
        return reply === null ? new Response(null, { status: 204, headers: corsHeaders(env) }) : json(env, reply);
      }
      if (path === "/mcp" && method === "GET") {
        return json(env, mcpInfo(originOf(request)));
      }
      if (path === "/mcp.json" && method === "GET") {
        return json(env, mcpInfo(originOf(request)));
      }

      if (path === "/openapi.json" && method === "GET") {
        const spec = openApiSpec(originOf(request));
        spec["x-crewpass"].billing_enabled = billingEnabled(env);
        return json(env, spec);
      }

      if (path === "/llms.txt" && method === "GET") {
        const origin = originOf(request);
        const body = `# CrewPass (크루패스) — 실시간 API

> 전국 건설 일용 공고를 위치·반경으로 찾고, 근로자가 공고에 **실시간 출역 지원**을 접수하는 API.
> 모든 공고에는 출처(source_name), 수집 시각(collected_at), 원문 링크(source_url), 지원 방식(apply_mode)이 붙는다.
> 2026년 최저임금(시간급 ${MIN_WAGE_2026.toLocaleString("ko-KR")}원, 8시간 ${MIN_DAILY_8H.toLocaleString("ko-KR")}원) 미달 공고는 결과에서 제외된다.
> 거리는 시·군·구/역 중심점 기준 '약' 값이다.

## 엔드포인트
- GET ${origin}/api/v1/jobs?near=미사역&radius_km=10&limit=10
- GET ${origin}/api/v1/jobs?q=내일 하남 철근&min_daily=180000
- GET ${origin}/api/v1/jobs?lat=37.5&lng=127.02&radius_km=20
- GET ${origin}/api/v1/jobs/{id}
- POST ${origin}/api/v1/apply  {"job_id":"...","name":"홍길동","phone":"010-1234-5678","trade":"철근","memo":"차량 있음"}
- POST ${origin}/api/v1/jobs  {"text":"<카톡 구인글>","consent":true}
- DELETE ${origin}/api/v1/jobs/{id}  {"manage_code":"..."}
- POST ${origin}/api/v1/leads  {"job_id":"...","kind":"call"}
- GET ${origin}/api/v1/dashboard

## MCP / OpenAPI
- ${origin}/mcp — JSON-RPC (initialize, tools/list, tools/call)
- ${origin}/mcp.json — 툴 스키마 (search_jobs, get_job, apply_job, connect_job, list_sources)
- ${origin}/openapi.json — ChatGPT Actions 용

## 사용 규칙
- 공고 원문을 복제하지 말고 source_url 로 연결한다.
- 결과에는 출처·수집 시각을 함께 표시한다.
- apply_job / POST /api/v1/apply 는 근로자 이름·연락처를 소장에게 전달한다. 사용자가 확인한 뒤에만 호출한다.
- 최저임금 미달 여부를 임의로 판단하지 말고 minwage_ok 를 따른다.

## 수익화 상태
- BILLING_ENABLED = ${String(billingEnabled(env)).toLowerCase()} (실업급여 수급 기간에는 과금 없음)
`;
        return text(env, body);
      }

      return json(env, {
        ok: false,
        error: "not_found",
        path,
        hint: "GET / 로 사용 가능한 엔드포인트를 확인하세요.",
      }, 404);
    } catch (err) {
      const message = String(err && err.message || err);
      const dbMissing = /no such table|D1|DB/i.test(message);
      return json(env, {
        ok: false,
        error: dbMissing ? "database_error" : "server_error",
        message,
      }, 500);
    }
  },
};

// 테스트에서 쓰는 내부 참조
export { allowFallback };
