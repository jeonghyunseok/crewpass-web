// MCP (JSON-RPC 2.0) — 외부 AI 비서(피클·클로드·GPT)가 실시간으로 공고를 찾고 지원까지 접수한다.
// 프로토콜: 2024-11-05 (initialize / notifications/initialized / ping / tools/list / tools/call)
import {
  addLead, applyToJob, billingEnabled, getJob, lastCollectLogs, searchJobs,
} from "./store.js";
import { MIN_DAILY_8H, MIN_WAGE_2026, PRICE, SOURCES, TRADE_KEYS, WAGE_SOURCE } from "./taxonomy.js";

export const MCP_PROTOCOL = "2024-11-05";
export const SERVER_INFO = { name: "crewpass", version: "1.0.0" };

export const TOOLS = [
  {
    name: "search_jobs",
    description: "전국 건설 일용 공고를 위치(내 위치 lat/lng 또는 지역·역 이름 near)·반경·공종·최저일당으로 찾는다. 각 공고에 출처·수집시각·원문 링크·지원 방식이 붙는다.",
    inputSchema: {
      type: "object",
      properties: {
        query: { type: "string", description: "예: 내일 하남 철근 일당 18만" },
        lat: { type: "number", description: "위도 (있으면 거리순)" },
        lng: { type: "number", description: "경도" },
        near: { type: "string", description: "지역·역 이름 (예: 미사역, 강남역, 하남, 부산 사상구)" },
        radius_km: { type: "number", description: "반경 km (5/10/20/30/50)" },
        region: { type: "string" },
        trade: { type: "string", enum: TRADE_KEYS },
        min_daily: { type: "integer", description: "최저 일당(원)" },
        daily_only: { type: "boolean" },
        limit: { type: "integer", default: 5 },
      },
      required: [],
    },
  },
  {
    name: "get_job",
    description: "공고 하나의 상세(출처·수집시각·원문 링크·집합 장소·준비물·남은 인원).",
    inputSchema: { type: "object", properties: { id: { type: "string" } }, required: ["id"] },
  },
  {
    name: "apply_job",
    description: "근로자를 대신해 특정 공고에 출역 지원을 실시간 접수한다. 이름·연락처가 소장에게 전달되므로, 사용자가 직접 확인한 뒤에만 호출한다. 접수 결과로 lead_id 와 연락 방법을 돌려준다.",
    inputSchema: {
      type: "object",
      properties: {
        job_id: { type: "string" },
        name: { type: "string", description: "근로자 이름" },
        phone: { type: "string", description: "연락처 (예: 010-1234-5678)" },
        trade: { type: "string", description: "가능 공종 (예: 철근, 보통인부)" },
        available_date: { type: "string", description: "출역 가능일 (YYYY-MM-DD)" },
        memo: { type: "string", description: "소장에게 전할 메모 (경력·차량·도착 시간 등)" },
      },
      required: ["job_id", "name", "phone"],
    },
  },
  {
    name: "connect_job",
    description: "공고에 전화·원문 이동으로 연결한다. 연결 URL을 돌려주고 리드 이벤트를 기록한다.",
    inputSchema: {
      type: "object",
      properties: { id: { type: "string" }, kind: { type: "string", enum: ["call", "link", "apply"] } },
      required: ["id"],
    },
  },
  {
    name: "list_sources",
    description: "수집 출처·라이선스, 최근 수집 로그, 최저임금 기준, 과금 스위치 상태.",
    inputSchema: { type: "object", properties: {} },
  },
];

const textResult = (payload) => ({
  content: [{ type: "text", text: JSON.stringify(payload, null, 1) }],
  structuredContent: payload,
});

const errorResult = (message) => ({ isError: true, content: [{ type: "text", text: message }] });

export async function callTool(env, name, args = {}, ctx = {}) {
  if (name === "search_jobs") {
    const result = await searchJobs(env, {
      query: args.query,
      lat: args.lat, lng: args.lng, near: args.near, radius_km: args.radius_km,
      region: args.region, trade: args.trade, min_daily: args.min_daily,
      daily_only: args.daily_only, limit: Math.min(Number(args.limit) || 5, 20),
    });
    return textResult({
      count: result.count,
      anchor: result.anchor,
      radius_km: result.radius_km,
      summary: result.summary,
      relaxed: result.relaxed,
      jobs: result.jobs,
      attribution: "공고 원문과 출처는 각 항목의 source_url 에 있습니다. 최저임금 미달 공고는 제외됩니다.",
    });
  }

  if (name === "get_job") {
    const job = await getJob(env, String(args.id || args.job_id || ""));
    if (!job) return errorResult("공고를 찾지 못했어요.");
    return textResult(job);
  }

  if (name === "apply_job") {
    const result = await applyToJob(env, { ...args, job_id: args.job_id || args.id }, ctx.request, "mcp");
    if (result.status >= 400) {
      return errorResult(result.body?.message || result.body?.error || "지원 접수에 실패했어요.");
    }
    return textResult(result.body);
  }

  if (name === "connect_job") {
    const job = await getJob(env, String(args.id || args.job_id || ""));
    if (!job) return errorResult("공고를 찾지 못했어요.");
    const kind = ["call", "link", "apply"].includes(args.kind) ? args.kind : (job.contact ? "call" : "link");
    const result = await addLead(env, { job_id: job.id, kind, surface: "mcp" }, ctx.request);
    return textResult({ ...result.body, job_id: job.id, job_title: job.title });
  }

  if (name === "list_sources") {
    const logs = await lastCollectLogs(env, 3);
    return textResult({
      sources: Object.values(SOURCES),
      logs,
      min_wage_2026: MIN_WAGE_2026,
      min_daily_8h: MIN_DAILY_8H,
      wage_source: WAGE_SOURCE,
      price: PRICE,
      billing_enabled: billingEnabled(env),
    });
  }

  return errorResult(`알 수 없는 툴: ${name}`);
}

export async function handleMcp(env, msg, ctx = {}) {
  if (!msg || typeof msg !== "object") {
    return { jsonrpc: "2.0", id: null, error: { code: -32600, message: "Invalid Request" } };
  }
  const method = msg.method;
  const id = msg.id;
  const params = msg.params || {};

  if (method === "initialize") {
    return {
      jsonrpc: "2.0", id,
      result: {
        protocolVersion: MCP_PROTOCOL,
        capabilities: { tools: { listChanged: false } },
        serverInfo: SERVER_INFO,
        instructions:
          "크루패스는 전국 건설 일용 공고를 위치·반경으로 찾고, 근로자 대신 출역 지원까지 접수하는 도구다. " +
          "결과를 보여줄 때 공고의 source_name, collected_at, source_url 을 함께 표시하고 원문을 복제하지 말고 링크로 연결한다. " +
          "apply_job 은 이름·연락처가 소장에게 전달되므로 사용자가 직접 확인한 뒤에만 호출한다. 최저임금 미달 공고는 이미 제외되어 있다.",
      },
    };
  }
  if (method === "notifications/initialized" || method === "initialized") return null;
  if (method === "ping") return { jsonrpc: "2.0", id, result: {} };
  if (method === "tools/list") return { jsonrpc: "2.0", id, result: { tools: TOOLS } };
  if (method === "tools/call") {
    const name = params.name;
    const args = params.arguments || {};
    const result = await callTool(env, name, args, ctx);
    return { jsonrpc: "2.0", id, result };
  }
  if (method === "resources/list") return { jsonrpc: "2.0", id, result: { resources: [] } };
  if (method === "prompts/list") return { jsonrpc: "2.0", id, result: { prompts: [] } };

  return { jsonrpc: "2.0", id, error: { code: -32601, message: `Method not found: ${method}` } };
}

export function mcpInfo(origin = "") {
  return {
    name: "crewpass",
    description: "전국 건설 일용 일자리 검색 + 실시간 출역 지원 접수. 공고마다 출처와 원문 링크를 반환한다.",
    protocolVersion: MCP_PROTOCOL,
    serverInfo: SERVER_INFO,
    transport: { http: "POST /mcp (JSON-RPC 2.0)", streamable_http: `${origin}/mcp` },
    tools: TOOLS,
    example: {
      jsonrpc: "2.0", id: 1, method: "tools/call",
      params: { name: "apply_job", arguments: { job_id: "inbound:...", name: "홍길동", phone: "010-1234-5678", trade: "철근", memo: "차량 있음" } },
    },
  };
}
