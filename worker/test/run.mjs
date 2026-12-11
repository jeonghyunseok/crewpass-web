// 크루패스 Worker 전체 경로 로컬 테스트
//   node test/run.mjs
// D1 대역은 node:sqlite 로 만들고, worker.fetch 에 실제 Request 를 넣어 확인한다.
// 배포 없이 스키마·라우팅·검색·등록·지원·리드·대시보드·MCP·OpenAPI 전부를 검사한다.

import { existsSync, readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import worker from "../src/worker.js";
import { call, makeEnv } from "./harness.mjs";

const here = dirname(fileURLToPath(import.meta.url));
// worker 가 crewpass-web/worker 일 수도, 형제 폴더일 수도 있다.
const WEB = [
  process.env.CREWPASS_WEB,
  resolve(here, ".."),
  resolve(here, "..", ".."),
  resolve(here, "..", "..", "crewpass-web"),
].filter(Boolean).find((p) => existsSync(resolve(p, "dist", "data", "jobs.json")))
  || resolve(here, "..", "..", "crewpass-web");

let PASS = 0, FAIL = 0;
const FAILS = [];

function check(name, cond, detail = "") {
  if (cond) {
    PASS += 1;
    console.log(`  ✓ ${name}`);
  } else {
    FAIL += 1;
    FAILS.push(`${name}${detail ? ` — ${detail}` : ""}`);
    console.log(`  ✗ ${name}${detail ? ` — ${detail}` : ""}`);
  }
}

function eq(name, actual, expected) {
  check(name, JSON.stringify(actual) === JSON.stringify(expected), `기대 ${JSON.stringify(expected)} / 실제 ${JSON.stringify(actual)}`);
}

function section(title) {
  console.log(`\n[${title}]`);
}

const SAMPLE_TEXT = `12/14(월) 하남 미사 형틀 4명 구함
일당 19만원 / 06:30 미사역 3번 출구 집합
준비물: 안전화, 헬멧, 장갑
현장: 미사강변 3공구
연락 010-2481-7730`;

const BUSAN_TEXT = `부산 사상구 철근 3명
일당 21만원
07:00 사상역 1번 출구 집합
준비물: 안전화
연락 010-1234-5678`;

async function main() {
  const { env } = await makeEnv();

  // ---------------------------------------------------------------- 기본
  section("기본 · 상태");
  let r = await call(worker, env, "/");
  eq("GET / 상태", r.status, 200);
  check("서비스 이름", r.data.service === "crewpass", r.raw.slice(0, 120));
  check("엔드포인트 목록", Array.isArray(r.data.endpoints) && r.data.endpoints.includes("POST /api/v1/apply"));

  r = await call(worker, env, "/api/v1/health");
  eq("health 200", r.status, 200);
  check("DB 연결", r.data.db.ok === true, JSON.stringify(r.data.db));

  // ---------------------------------------------------------------- 공공 공고 적재
  section("공공 공고 일괄 적재 (운영자)");
  const publicJobs = JSON.parse(readFileSync(resolve(WEB, "dist", "data", "jobs.json"), "utf8")).slice(0, 60);
  r = await call(worker, env, "/api/v1/admin/jobs/bulk", {
    method: "POST", body: { jobs: publicJobs }, headers: { "x-admin-token": "test-admin" },
  });
  eq("bulk 200", r.status, 200);
  eq("bulk 건수", r.data.upserted, publicJobs.length);

  r = await call(worker, env, "/api/v1/admin/jobs/bulk", { method: "POST", body: { jobs: publicJobs } });
  eq("토큰 없이 bulk 차단", r.status, 403);

  r = await call(worker, env, "/api/v1/admin/jobs/bulk", {
    method: "POST", body: { jobs: publicJobs }, headers: { "x-admin-token": "test-admin" },
  });
  eq("같은 공고 다시 적재(멱등)", r.data.public_jobs, publicJobs.length);

  // ---------------------------------------------------------------- 검색
  section("검색 · 위치");
  r = await call(worker, env, "/api/v1/jobs?limit=5");
  eq("기본 검색 200", r.status, 200);
  eq("limit 5", r.data.jobs.length, 5);
  const first = r.data.jobs[0];
  check("출처 필드", !!first.source_name && !!first.source_url, JSON.stringify({ s: first.source_name, u: first.source_url }));
  check("수집 시각", /^\d{4}-\d{2}-\d{2}T/.test(first.collected_at || ""), first.collected_at);
  check("공종 표기", !!first.trade_label, first.trade);
  check("최저임금 필드", first.minwage_ok === true);

  r = await call(worker, env, "/api/v1/jobs?near=" + encodeURIComponent("부산역") + "&radius_km=30&limit=100");
  eq("near 검색 200", r.status, 200);
  check("anchor 반경", r.data.anchor && r.data.radius_km === 30, JSON.stringify({ a: r.data.anchor, r: r.data.radius_km }));
  check("거리 계산", r.data.jobs.every((j) => j.distance_km == null || j.distance_km <= 30), "30km 초과 포함");
  check("가까운 순", r.data.jobs.every((j, i, arr) => i === 0 || (arr[i - 1].distance_km ?? 0) <= (j.distance_km ?? 0) || !!j.sponsored));

  // ---------------------------------------------------------------- 공고 등록 검증
  section("공고 등록 · 검증");
  r = await call(worker, env, "/api/v1/jobs", { method: "POST", body: { text: SAMPLE_TEXT } });
  eq("동의 없음 400", r.status, 400);
  eq("동의 없음 코드", r.data.error, "consent_required");

  r = await call(worker, env, "/api/v1/jobs", { method: "POST", body: { text: "하남 형틀 2명 일당 19만", consent: true } });
  eq("연락처 없음 400", r.status, 400);
  eq("연락처 없음 코드", r.data.error, "contact_required");

  r = await call(worker, env, "/api/v1/jobs", {
    method: "POST",
    body: { text: "하남 형틀 2명 일당 8만원 연락 010-1111-2222", consent: true },
  });
  eq("최저임금 미달 400", r.status, 400);
  eq("최저임금 코드", r.data.error, "below_minimum_wage");
  eq("최저임금 기준", r.data.min_wage.daily_8h, 82560);

  r = await call(worker, env, "/api/v1/jobs", { method: "POST", body: { text: SAMPLE_TEXT, consent: true } });
  eq("등록 201", r.status, 201);
  const jobA = r.data.job;
  const codeA = r.data.manage_code;
  check("아이디", /^inbound:[0-9a-f]{12}$/.test(jobA.id), jobA.id);
  check("내리기 코드 8자", /^[A-Z2-9]{8}$/.test(codeA), codeA);
  eq("형틀 공종", jobA.trade, "형틀");
  eq("하남 지역", jobA.region, "경기 하남시");
  eq("인원 4명", jobA.headcount, 4);
  eq("일당", jobA.pay_min, 190000);
  eq("세후 실수령", jobA.net_daily, 188900);
  eq("지원 방식", jobA.apply_mode, "instant");
  eq("연락처", jobA.contact, "010-2481-7730");
  check("좌표", typeof jobA.lat === "number" && typeof jobA.lng === "number", JSON.stringify([jobA.lat, jobA.lng]));
  check("내리기 안내", r.data.withdraw && r.data.withdraw.method === "DELETE");

  r = await call(worker, env, "/api/v1/jobs", { method: "POST", body: { text: BUSAN_TEXT, consent: true } });
  eq("부산 공고 등록", r.status, 201);
  const jobB = r.data.job;

  r = await call(worker, env, `/api/v1/jobs/${encodeURIComponent(jobA.id)}`);
  eq("상세 200", r.status, 200);
  eq("상세 일당", r.data.job.pay_text, "190,000원");

  // ---------------------------------------------------------------- 검색 반영
  section("검색 반영");
  r = await call(worker, env, "/api/v1/jobs?q=" + encodeURIComponent("하남 형틀") + "&limit=10");
  check("하남 검색에 등록 공고", r.data.jobs.some((j) => j.id === jobA.id), JSON.stringify(r.data.jobs.map((j) => j.id).slice(0, 3)));
  eq("하남 검색 1순위", r.data.jobs[0].id, jobA.id);

  r = await call(worker, env, "/api/v1/jobs?near=" + encodeURIComponent("미사역") + "&radius_km=10&limit=50");
  check("미사역 10km 에 하남 공고", r.data.jobs.some((j) => j.id === jobA.id));
  check("미사역 10km 에 부산 공고 없음", !r.data.jobs.some((j) => j.id === jobB.id));

  r = await call(worker, env, "/api/v1/jobs?near=" + encodeURIComponent("사상역") + "&radius_km=10&limit=50");
  check("사상역 10km 에 부산 공고", r.data.jobs.some((j) => j.id === jobB.id));
  check("사상역 10km 에 하남 공고 없음", !r.data.jobs.some((j) => j.id === jobA.id));

  r = await call(worker, env, "/api/v1/jobs?q=" + encodeURIComponent("하남") + "&min_daily=200000&limit=20");
  check("일당 20만 이상에서 19만 공고 제외", !r.data.jobs.some((j) => j.id === jobA.id));

  r = await call(worker, env, "/api/v1/jobs?kind=" + encodeURIComponent("상용") + "&limit=50");
  check("상용만 검색에서 일용 제외", !r.data.jobs.some((j) => j.id === jobA.id));

  r = await call(worker, env, "/api/v1/jobs?q=" + encodeURIComponent("없는지역명없음") + "&region=" + encodeURIComponent("세종"));
  check("빈 결과도 200", r.status === 200);

  // ---------------------------------------------------------------- 실시간 지원
  section("실시간 출역 지원");
  r = await call(worker, env, "/api/v1/apply", {
    method: "POST", body: { job_id: jobA.id, name: "김현수", phone: "010-9876-5432", trade: "형틀", memo: "차량 있음, 6시 도착" },
  });
  eq("지원 201", r.status, 201);
  check("리드 아이디", /^ld_[0-9a-f]{12}$/.test(r.data.lead_id || ""), r.data.lead_id);
  eq("접수 상태", r.data.status_label, "접수 완료");
  eq("연결 방식", r.data.connect.type, "phone");
  eq("연결 연락처", r.data.connect.contact, "010-2481-7730");
  check("과금 없음", r.data.billing_enabled === false && r.data.billed_krw === 0);
  check("지원자 정보 보존", r.data.worker.name === "김현수" && r.data.worker.trade === "형틀");

  r = await call(worker, env, "/api/v1/apply", {
    method: "POST", body: { job_id: jobA.id, name: "김현수", phone: "01098765432" },
  });
  eq("같은 번호 1시간 내 중복", r.data.duplicate, true);
  eq("중복도 200", r.status, 200);

  r = await call(worker, env, "/api/v1/apply", { method: "POST", body: { job_id: jobA.id, phone: "010-9876-5432" } });
  eq("이름 없음 400", r.status, 400);
  eq("이름 없음 코드", r.data.error, "name_required");

  r = await call(worker, env, "/api/v1/apply", { method: "POST", body: { job_id: jobA.id, name: "홍길동", phone: "1234" } });
  eq("연락처 오류 400", r.status, 400);
  eq("연락처 오류 코드", r.data.error, "phone_required");

  r = await call(worker, env, "/api/v1/apply", { method: "POST", body: { job_id: "inbound:nope", name: "홍길동", phone: "010-1111-2222" } });
  eq("없는 공고 404", r.status, 404);

  const publicId = publicJobs.find((j) => j.minwage_ok !== false && !j.contact)?.id || publicJobs[0].id;
  r = await call(worker, env, "/api/v1/apply", {
    method: "POST", body: { job_id: publicId, name: "박일용", phone: "010-2222-3333", trade: "보통인부" },
  });
  eq("공공 공고 지원 201", r.status, 201);
  eq("공공 공고 연결 방식", r.data.connect.type, "link");
  check("공공 공고 원문 링크", /^https?:\/\//.test(r.data.connect.url || ""), r.data.connect.url);

  // ---------------------------------------------------------------- 스폰서 · 정렬
  section("상단 추천 · 정렬");
  r = await call(worker, env, `/api/v1/jobs/${encodeURIComponent(jobA.id)}/sponsor`, {
    method: "POST", body: { manage_code: codeA, days: 7 },
  });
  eq("스폰서 200", r.status, 200);
  eq("스폰서 무료", r.data.price_krw, 0);

  r = await call(worker, env, "/api/v1/jobs?q=" + encodeURIComponent("하남") + "&limit=10");
  eq("추천 공고 1순위", r.data.jobs[0].id, jobA.id);
  eq("추천 표시", r.data.jobs[0].sponsored, 1);

  // ---------------------------------------------------------------- 소장 화면
  section("소장 지원자 명단");
  r = await call(worker, env, `/api/v1/jobs/${encodeURIComponent(jobA.id)}/applications?manage_code=WRONGCOD`);
  eq("잘못된 코드 403", r.status, 403);

  r = await call(worker, env, `/api/v1/jobs/${encodeURIComponent(jobA.id)}/applications?manage_code=${codeA}`);
  eq("명단 200", r.status, 200);
  eq("명단 1명", r.data.count, 1);
  eq("명단 이름", r.data.applications[0].name, "김현수");
  eq("명단 연락처", r.data.applications[0].phone, "010-9876-5432");

  // ---------------------------------------------------------------- 리드 · 대시보드
  section("리드 · 대시보드");
  r = await call(worker, env, "/api/v1/leads", { method: "POST", body: { job_id: jobA.id, kind: "call", surface: "web" } });
  eq("리드 200", r.status, 200);
  check("리드 아이디", /^ld_/.test(r.data.lead_id || ""));
  eq("리드 연락 URL", r.data.url, "tel:01024817730");

  r = await call(worker, env, "/api/v1/leads", { method: "POST", body: { job_id: jobA.id, kind: "hack" } });
  eq("잘못된 리드 종류 400", r.status, 400);

  r = await call(worker, env, "/api/v1/leads");
  eq("리드 요약 토큰 없이 403", r.status, 403);

  r = await call(worker, env, "/api/v1/dashboard");
  eq("대시보드 200", r.status, 200);
  eq("등록 공고 수", r.data.jobs.inbound, 2);
  eq("공공 공고 수", r.data.jobs.public_collected, publicJobs.length);
  eq("지원 2건", r.data.applications.total, 2);
  eq("리드 집계(apply)", r.data.leads.by_kind.apply, 2);
  check("리드 call 기록", (r.data.leads.by_kind.call || 0) >= 1);
  eq("과금 스위치 OFF", r.data.billing.enabled, false);
  check("대시보드에 지원자 이름 없음", JSON.stringify(r.data).indexOf("김현수") < 0);

  r = await call(worker, env, "/api/v1/dashboard?token=test-admin");
  check("토큰이면 최근 지원자", Array.isArray(r.data.recent_applications) && r.data.recent_applications.length >= 1);

  // ---------------------------------------------------------------- MCP
  section("MCP (AI 비서 실시간 지원)");
  r = await call(worker, env, "/mcp", { method: "POST", body: { jsonrpc: "2.0", id: 1, method: "initialize", params: {} } });
  eq("initialize 200", r.status, 200);
  eq("프로토콜", r.data.result.protocolVersion, "2024-11-05");
  eq("서버 이름", r.data.result.serverInfo.name, "crewpass");
  check("안내 문구", /apply_job/.test(r.data.result.instructions));

  r = await call(worker, env, "/mcp", { method: "POST", body: { jsonrpc: "2.0", method: "notifications/initialized" } });
  eq("알림은 204", r.status, 204);

  r = await call(worker, env, "/mcp", { method: "POST", body: { jsonrpc: "2.0", id: 2, method: "tools/list" } });
  const toolNames = r.data.result.tools.map((t) => t.name);
  check("툴 5종", ["search_jobs", "get_job", "apply_job", "connect_job", "list_sources"].every((n) => toolNames.includes(n)), JSON.stringify(toolNames));

  r = await call(worker, env, "/mcp", {
    method: "POST",
    body: { jsonrpc: "2.0", id: 3, method: "tools/call", params: { name: "search_jobs", arguments: { near: "미사역", radius_km: 10, limit: 5 } } },
  });
  check("MCP search_jobs", r.data.result.structuredContent.jobs.length >= 1);
  eq("MCP search 1순위", r.data.result.structuredContent.jobs[0].id, jobA.id);

  r = await call(worker, env, "/mcp", {
    method: "POST",
    body: { jsonrpc: "2.0", id: 4, method: "tools/call", params: { name: "get_job", arguments: { id: jobB.id } } },
  });
  eq("MCP get_job", r.data.result.structuredContent.id, jobB.id);

  r = await call(worker, env, "/mcp", {
    method: "POST",
    body: {
      jsonrpc: "2.0", id: 5, method: "tools/call",
      params: { name: "apply_job", arguments: { job_id: jobB.id, name: "이철근", phone: "010-5555-6666", trade: "철근", memo: "차량 있음" } },
    },
  });
  eq("MCP apply_job 접수", r.data.result.structuredContent.status_label, "접수 완료");
  check("MCP apply_job lead_id", /^ld_/.test(r.data.result.structuredContent.lead_id || ""));
  eq("MCP apply_job 연결", r.data.result.structuredContent.connect.type, "phone");

  r = await call(worker, env, "/mcp", {
    method: "POST",
    body: { jsonrpc: "2.0", id: 6, method: "tools/call", params: { name: "apply_job", arguments: { job_id: jobB.id, name: "이철근", phone: "11" } } },
  });
  eq("MCP apply_job 오류", r.data.result.isError, true);

  r = await call(worker, env, "/mcp", {
    method: "POST",
    body: { jsonrpc: "2.0", id: 7, method: "tools/call", params: { name: "connect_job", arguments: { id: jobB.id, kind: "call" } } },
  });
  eq("MCP connect_job", r.data.result.structuredContent.kind, "call");

  r = await call(worker, env, "/mcp", {
    method: "POST",
    body: [
      { jsonrpc: "2.0", id: 8, method: "tools/list" },
      { jsonrpc: "2.0", id: 9, method: "tools/call", params: { name: "list_sources", arguments: {} } },
    ],
  });
  eq("MCP 배치 2건", r.data.length, 2);
  check("MCP list_sources 최저임금", r.data[1].result.structuredContent.min_wage_2026 === 10320);

  r = await call(worker, env, "/mcp", { method: "POST", body: { jsonrpc: "2.0", id: 10, method: "nope" } });
  eq("알 수 없는 메서드", r.data.error.code, -32601);

  // ---------------------------------------------------------------- 문서 · CORS
  section("문서 · CORS");
  r = await call(worker, env, "/openapi.json");
  eq("openapi 200", r.status, 200);
  check("openapi apply 경로", !!r.data.paths["/api/v1/apply"]);
  check("openapi 서버", /^https:\/\//.test(r.data.servers[0].url));

  r = await call(worker, env, "/mcp.json");
  eq("mcp.json 툴 수", r.data.tools.length, 5);

  r = await call(worker, env, "/llms.txt");
  check("llms.txt 에 실시간 지원 안내", /apply_job|api\/v1\/apply/.test(r.raw));

  r = await call(worker, env, "/api/v1/jobs?limit=1", { method: "OPTIONS" });
  eq("OPTIONS 204", r.status, 204);
  eq("CORS 허용", r.headers.get("access-control-allow-origin"), "*");

  r = await call(worker, env, "/api/v1/jobs?limit=1");
  eq("일반 응답 CORS", r.headers.get("access-control-allow-origin"), "*");

  r = await call(worker, env, "/api/v1/없는주소");
  eq("없는 경로 404", r.status, 404);

  // ---------------------------------------------------------------- 내리기
  section("내리기 · 마감");
  r = await call(worker, env, `/api/v1/jobs/${encodeURIComponent(jobA.id)}`, { method: "DELETE", body: { manage_code: "WRONGCOD" } });
  eq("잘못된 코드 403", r.status, 403);

  r = await call(worker, env, `/api/v1/jobs/${encodeURIComponent(jobA.id)}`, { method: "DELETE", body: { manage_code: codeA } });
  eq("내리기 200", r.status, 200);
  eq("상태 closed", r.data.status, "closed");

  r = await call(worker, env, "/api/v1/jobs?q=" + encodeURIComponent("하남") + "&limit=20");
  check("내린 공고 검색 제외", !r.data.jobs.some((j) => j.id === jobA.id));

  r = await call(worker, env, "/api/v1/apply", { method: "POST", body: { job_id: jobA.id, name: "늦은사람", phone: "010-7777-8888" } });
  eq("내린 공고 지원 409", r.status, 409);

  r = await call(worker, env, `/api/v1/jobs/${encodeURIComponent(publicId)}`, { method: "DELETE", body: { manage_code: "ANY" } });
  eq("공공 공고 내리기 403", r.status, 403);

  r = await call(worker, env, `/api/v1/jobs/${encodeURIComponent(jobA.id)}/close`, { method: "POST", body: { manage_code: codeA } });
  eq("같은 동작 close 200", r.status, 200);

  // ---------------------------------------------------------------- 지원 도배 방지
  section("지원 도배 방지");
  {
    const spammerIp = "198.51.100.7";
    for (let i = 0; i < 30; i += 1) {
      await call(worker, env, "/api/v1/apply", {
        method: "POST",
        headers: { "cf-connecting-ip": spammerIp },
        body: { job_id: jobB.id, name: `지원자${i}`, phone: `010-8765-${String(1000 + i).slice(-4)}` },
      });
    }
    const blocked = await call(worker, env, "/api/v1/apply", {
      method: "POST",
      headers: { "cf-connecting-ip": spammerIp },
      body: { job_id: jobB.id, name: "지원자X", phone: "010-9999-0000" },
    });
    eq("한 시간 30건 초과 429", blocked.status, 429);
    eq("지원 도배 코드", blocked.data.error, "rate_limited");
  }

  // ---------------------------------------------------------------- 도배 방지
  section("도배 방지 · 빈 DB");
  {
    const fresh = await makeEnv();

    const health = await call(worker, fresh.env, "/api/v1/health");
    eq("빈 DB health", health.data.db.ok, true);
    const empty = await call(worker, fresh.env, "/api/v1/jobs?near=" + encodeURIComponent("하남"));
    eq("빈 DB 검색 200", empty.status, 200);
    eq("빈 DB 결과 0", empty.data.count, 0);

    let last = null;
    for (let i = 0; i < 21; i += 1) {
      last = await call(worker, fresh.env, "/api/v1/jobs", {
        method: "POST",
        headers: { "cf-connecting-ip": "203.0.113.9", "user-agent": "spam-test" },
        body: {
          title: `하남 보통인부 1명 ${i}`, region: "경기 하남시", trade: "보통인부",
          pay: 150000, contact: "010-0000-0000", consent: true,
        },
      });
    }
    eq("1시간 20건 초과 429", last.status, 429);
    eq("도배 코드", last.data.error, "rate_limited");

    const after = await call(worker, fresh.env, "/api/v1/jobs?near=" + encodeURIComponent("하남") + "&limit=100");
    eq("도배 방지로 20건만 등록", after.data.count, 20);
  }

  console.log(`\n=== 통과 ${PASS} / 실패 ${FAIL} ===`);
  if (FAILS.length) {
    console.log("실패 목록:");
    FAILS.forEach((f) => console.log(" - " + f));
    process.exitCode = 1;
  }
}

main().catch((err) => {
  console.error("테스트 실행 오류:", err);
  process.exitCode = 1;
});
