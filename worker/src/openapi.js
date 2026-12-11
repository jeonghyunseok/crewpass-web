// OpenAPI 3.1 — ChatGPT Actions · 외부 AI 비서가 그대로 가져다 쓸 수 있는 스펙.
import { PRICE, TRADE_KEYS } from "./taxonomy.js";

export function openApiSpec(origin = "") {
  const server = { url: origin || "https://crewpass-api.example.workers.dev", description: "Cloudflare Workers + D1 실시간 API" };
  return {
    openapi: "3.1.0",
    info: {
      title: "CrewPass API",
      version: "1.0.0",
      description:
        "전국 건설 일용 공고 검색 + 소장 공고 등록 + 실시간 출역 지원 접수 API. " +
        "공고에는 항상 출처(source_name)·수집시각(collected_at)·원문 링크(source_url)가 붙고, " +
        "2026년 최저임금(시간급 10,320원) 미달 공고는 결과에서 제외된다. " +
        "지원 접수(POST /api/v1/apply)는 근로자의 이름·연락처를 소장에게 전달하므로 사용자가 확인한 뒤에만 호출한다.",
    },
    servers: [server],
    paths: {
      "/api/v1/jobs": {
        get: {
          operationId: "searchJobs",
          summary: "조건·위치(반경)로 공고 검색 (상단 추천 → 가까운 순)",
          parameters: [
            { name: "q", in: "query", schema: { type: "string" }, description: "예: 내일 하남 철근 일당 18만" },
            { name: "lat", in: "query", schema: { type: "number" } },
            { name: "lng", in: "query", schema: { type: "number" } },
            { name: "near", in: "query", schema: { type: "string" }, description: "지역·역 이름 (미사역, 부산 사상구, 수원)" },
            { name: "radius_km", in: "query", schema: { type: "number", enum: [5, 10, 20, 30, 50] } },
            { name: "region", in: "query", schema: { type: "string" } },
            { name: "trade", in: "query", schema: { type: "string", enum: TRADE_KEYS } },
            { name: "min_daily", in: "query", schema: { type: "integer" } },
            { name: "kind", in: "query", schema: { type: "string", enum: ["일용", "단기", "상용"] } },
            { name: "daily_only", in: "query", schema: { type: "boolean" } },
            { name: "limit", in: "query", schema: { type: "integer", default: 20, maximum: 100 } },
          ],
          responses: { 200: { description: "공고 목록 (jobs, anchor, relaxed, attribution)" } },
        },
        post: {
          operationId: "publishJob",
          summary: "소장 공고 등록 — 공개 동의 필수, 최저임금 검증, 내리기 코드 발급",
          requestBody: {
            required: true,
            content: {
              "application/json": {
                schema: {
                  type: "object",
                  properties: {
                    text: { type: "string", description: "카톡 구인글 원문(붙여넣기). 제목·지역·공종·일당을 자동으로 채운다." },
                    title: { type: "string" }, region: { type: "string" }, trade: { type: "string" },
                    headcount: { type: "integer" }, pay: { type: "integer", description: "일당(원)" },
                    pay_type: { type: "string", enum: ["일급", "시급"] },
                    contact: { type: "string", description: "공개할 연락처" },
                    company: { type: "string" }, poster: { type: "string" },
                    meeting: { type: "string" }, supplies: { type: "string" },
                    work_date: { type: "string", description: "YYYY-MM-DD" },
                    note: { type: "string" },
                    consent: { type: "boolean", description: "공개 게시 동의(필수)" },
                  },
                  required: ["consent"],
                },
              },
            },
          },
          responses: {
            201: { description: "등록 결과 (id, manage_code, job, withdraw)" },
            400: { description: "동의 없음 / 연락처 없음 / 최저임금 미달" },
          },
        },
      },
      "/api/v1/jobs/{id}": {
        get: {
          operationId: "getJob", summary: "공고 상세",
          parameters: [{ name: "id", in: "path", required: true, schema: { type: "string" } }],
          responses: { 200: { description: "공고" }, 404: { description: "없음" } },
        },
        delete: {
          operationId: "closeJob", summary: "내리기 코드로 공고 내리기",
          parameters: [{ name: "id", in: "path", required: true, schema: { type: "string" } }],
          requestBody: {
            required: true,
            content: { "application/json": { schema: { type: "object", properties: { manage_code: { type: "string" } }, required: ["manage_code"] } } },
          },
          responses: { 200: { description: "내림" }, 403: { description: "코드 불일치" } },
        },
      },
      "/api/v1/jobs/{id}/applications": {
        get: {
          operationId: "listApplications", summary: "소장용 지원자 명단(내리기 코드 필요)",
          parameters: [
            { name: "id", in: "path", required: true, schema: { type: "string" } },
            { name: "manage_code", in: "query", required: true, schema: { type: "string" } },
          ],
          responses: { 200: { description: "지원자 목록" }, 403: { description: "코드 불일치" } },
        },
      },
      "/api/v1/apply": {
        post: {
          operationId: "applyJob",
          summary: "실시간 출역 지원 접수 (이름·연락처·공종·가능일·메모)",
          requestBody: {
            required: true,
            content: {
              "application/json": {
                schema: {
                  type: "object",
                  properties: {
                    job_id: { type: "string" },
                    name: { type: "string" },
                    phone: { type: "string", description: "010-1234-5678" },
                    trade: { type: "string" },
                    available_date: { type: "string", description: "YYYY-MM-DD" },
                    memo: { type: "string" },
                    surface: { type: "string", enum: ["web", "mcp", "api"] },
                  },
                  required: ["job_id", "name", "phone"],
                },
              },
            },
          },
          responses: {
            201: { description: "접수 결과 (lead_id, connect, message)" },
            400: { description: "이름/연락처 오류, 최저임금 차단" },
            404: { description: "없는 공고" },
            409: { description: "내려간 공고" },
          },
        },
      },
      "/api/v1/leads": {
        post: {
          operationId: "logLead", summary: "전화·원문·MCP 연결 리드 기록",
          requestBody: {
            required: true,
            content: {
              "application/json": {
                schema: {
                  type: "object",
                  properties: {
                    job_id: { type: "string" },
                    kind: { type: "string", enum: ["call", "link", "apply", "mcp"] },
                    surface: { type: "string" },
                  },
                  required: ["kind"],
                },
              },
            },
          },
          responses: { 200: { description: "기록 결과" } },
        },
      },
      "/api/v1/dashboard": {
        get: {
          operationId: "getDashboard", summary: "소장 공고 수·실시간 지원 수·리드 수·과금 스위치",
          parameters: [{ name: "token", in: "query", schema: { type: "string" }, description: "운영자 토큰(최근 지원자까지 보려면)" }],
          responses: { 200: { description: "집계" } },
        },
      },
      "/api/v1/sources": {
        get: { operationId: "listSources", summary: "수집 출처·라이선스·최근 수집 로그", responses: { 200: { description: "출처" } } },
      },
      "/mcp": {
        post: {
          operationId: "mcpRpc", summary: "MCP JSON-RPC (initialize / tools/list / tools/call)", responses: { 200: { description: "JSON-RPC 응답" } },
        },
      },
    },
    "x-crewpass": {
      min_wage_2026: 10320,
      billing_enabled: false,
      price: PRICE,
      note: "실업급여 수급 기간에는 과금·청구가 발생하지 않는다(BILLING_ENABLED=false).",
    },
  };
}
