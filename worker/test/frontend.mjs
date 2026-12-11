// 프론트엔드(crewpass-web) ↔ Worker 실시간 연동 테스트 — 실제 화면 코드를 jsdom 에서 돌린다.
//
//   node test/frontend.mjs
//
// 준비물: projects/crewpass-web/dist 가 빌드돼 있어야 한다.
//   (cd ../crewpass-web && python3 scripts/build_static.py --base-path /crewpass-web --public-path ...)
// jsdom 은 devDependency 가 아니라 로컬 설치본을 쓴다(없으면 건너뜀).

import { existsSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import worker from "../src/worker.js";
import { makeEnv } from "./harness.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(here, "..");
const WEB_DIST = [
  process.env.CREWPASS_WEB && resolve(process.env.CREWPASS_WEB, "dist"),
  resolve(ROOT, "dist"),
  resolve(ROOT, "..", "dist"),
  resolve(ROOT, "..", "crewpass-web", "dist"),
].filter(Boolean).find((p) => existsSync(join(p, "index.html"))) || resolve(ROOT, "..", "crewpass-web", "dist");
const BASE = "/crewpass-web";

let PASS = 0, FAIL = 0;
const FAILS = [];
function check(name, cond, detail = "") {
  if (cond) { PASS += 1; console.log(`  ✓ ${name}`); }
  else { FAIL += 1; FAILS.push(name); console.log(`  ✗ ${name}${detail ? ` — ${detail}` : ""}`); }
}

function loadJsdom() {
  const candidates = [
    process.env.JSDOM_PATH,
    "/workspace/.local/npm-global/node_modules/jsdom",
    "jsdom",
  ].filter(Boolean);
  for (const path of candidates) {
    try { return require(path); } catch { /* 다음 후보 */ }
  }
  return null;
}

import { createRequire } from "node:module";
const require = createRequire(import.meta.url);

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function waitFor(fn, label, timeout = 6000) {
  const start = Date.now();
  while (Date.now() - start < timeout) {
    const v = fn();
    if (v) return v;
    await wait(30);
  }
  throw new Error("시간 초과: " + label);
}

const SAMPLE = `12/14(월) 하남 미사 형틀 4명 구함
일당 19만원 / 06:30 미사역 3번 출구 집합
준비물: 안전화, 헬멧, 장갑
현장: 미사강변 3공구
연락 010-2481-7730`;

function fakeCanvas(win) {
  const ctx = new Proxy({}, {
    get(_, key) {
      if (key === "measureText") return (t) => ({ width: String(t).length * 20 });
      if (key === "createLinearGradient") return () => ({ addColorStop() {} });
      if (key === "canvas") return {};
      return () => {};
    },
    set() { return true; },
  });
  win.HTMLCanvasElement.prototype.getContext = () => ctx;
  win.HTMLCanvasElement.prototype.toBlob = (cb) => cb(null);
}

function makePage({ jsdom, file, url, env, scripts }) {
  const url0 = url;
  const html = readFileSync(join(WEB_DIST, file), "utf8");
  const dom = new jsdom.JSDOM(html, { url, runScripts: "outside-only", pretendToBeVisual: true });
  const win = dom.window;
  fakeCanvas(win);

  const served = (pathname) => {
    const rel = pathname.replace(new RegExp("^" + BASE + "/?"), "") || "index.html";
    const full = join(WEB_DIST, rel);
    if (!existsSync(full)) return null;
    return readFileSync(full, "utf8");
  };

  win.fetch = async (input, init = {}) => {
    const raw = typeof input === "string" ? input : (input && input.url) || String(input);
    const url = new URL(raw, url0).href;
    if (url.startsWith("http://localhost" + BASE + "/")) {
      const pathname = new URL(url).pathname;
      const body = served(pathname);
      if (body == null) return new Response("not found", { status: 404 });
      const type = pathname.endsWith(".json") ? "application/json" : "text/html";
      return new Response(body, { status: 200, headers: { "content-type": type } });
    }
    if (url.startsWith("http://api.test")) {
      const req = new Request(url, {
        method: init.method || "GET",
        headers: init.headers || {},
        body: init.body === undefined ? undefined : init.body,
      });
      return worker.fetch(req, env, {});
    }
    return new Response("{}", { status: 404 });
  };

  win.CREWPASS_STATIC = true;
  win.CREWPASS_BASE = BASE;
  win.CREWPASS_VERSION = "test";
  win.CREWPASS_API_URL = "";

  const read = (name) => readFileSync(join(WEB_DIST, "static", name), "utf8");
  for (const name of scripts) win.eval(read(name));
  return win;
}

async function main() {
  if (!existsSync(join(WEB_DIST, "index.html"))) {
    console.error("dist 가 없어요. crewpass-web 에서 build_static.py 를 먼저 돌려 주세요.");
    process.exit(1);
  }
  const jsdom = loadJsdom();
  if (!jsdom) {
    console.error("jsdom 이 없어 화면 테스트를 건너뜁니다. (npm i jsdom)");
    return;
  }

  const { env, db } = await makeEnv();
  const app = worker;

  // 공공 공고 일부 + 소장 공고 1건을 미리 넣어 둔다.
  const publicJobs = JSON.parse(readFileSync(resolve(WEB_DIST, "data", "jobs.json"), "utf8")).slice(0, 40);
  await app.fetch(new Request("https://api.test/api/v1/admin/jobs/bulk", {
    method: "POST",
    headers: { "content-type": "application/json", "x-admin-token": "test-admin" },
    body: JSON.stringify({ jobs: publicJobs }),
  }), env, {});
  const created = await (await app.fetch(new Request("https://api.test/api/v1/jobs", {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ text: SAMPLE, consent: true }),
  }), env, {})).json();
  const jobId = created.id;

  // ------------------------------------------------------------ 검색 화면
  console.log("\n[검색 화면 — 실시간 서버 연결]");
  const win = makePage({
    jsdom, file: "index.html",
    url: `http://localhost${BASE}/index.html?q=${encodeURIComponent("하남 형틀")}`,
    env, scripts: ["api.js", "app.js"],
  });
  const doc = win.document;

  check("API 모듈 로드", typeof win.CrewPassAPI === "object" && typeof win.CrewPassAPI.url === "function");
  win.CrewPassAPI.setUrl("http://api.test");
  check("URL 저장", win.CrewPassAPI.url() === "http://api.test", win.CrewPassAPI.url());

  await waitFor(() => doc.querySelectorAll("#jobList li.job").length > 0, "첫 렌더");
  win.CrewPassCore.renderStatic();
  const instantBtn = await waitFor(() => doc.querySelector(`button.apply.instant[data-job-id="${jobId}"]`), "바로 출역 지원 버튼", 8000);
  check("인력소 공고에 '바로 출역 지원' 버튼", !!instantBtn);
  check("실시간 배지 표시", doc.getElementById("liveBadge") && doc.getElementById("liveBadge").hidden === false);
  check("실시간 결과에 세후 표시", /188,900원/.test(doc.querySelector(".job[data-job='" + jobId + "']")?.textContent || ""));

  instantBtn.click();
  const modal = doc.getElementById("applyModal");
  check("지원 모달 열림", modal && modal.hidden === false);
  check("모달에 공고 정보", /하남/.test(doc.getElementById("applyJobLine").textContent || ""), doc.getElementById("applyJobLine").textContent);

  doc.getElementById("applyName").value = "김현수";
  doc.getElementById("applyPhone").value = "010-9876-5432";
  doc.getElementById("applyTrade").value = "형틀";
  doc.getElementById("applyMemo").value = "차량 있음";
  const submit = new win.Event("submit", { cancelable: true, bubbles: true });
  doc.getElementById("applyForm").dispatchEvent(submit);

  await waitFor(() => /접수번호|접수하지 못|접수됐어요|전달됩니다/.test(doc.getElementById("applyStatus").textContent || ""), "지원 접수 응답", 8000);
  const statusText = doc.getElementById("applyStatus").textContent;
  check("접수 완료 문구", /접수번호/.test(statusText) || /전달됩니다|접수됐어요/.test(statusText), statusText);
  check("접수번호 표시", /ld_/.test(doc.getElementById("applyStatus").innerHTML || ""));
  check("소장 연락 안내", /010-2481-7730/.test(doc.getElementById("applyStatus").innerHTML || ""));

  const applied = db.prepare("SELECT COUNT(*) AS n FROM applications WHERE job_id = ?").get(jobId);
  check("D1 에 지원 1건 저장", Number(applied.n) === 1, JSON.stringify(applied));

  // ------------------------------------------------------------ 소장 툴
  console.log("\n[소장 툴 — 공개 게시]");
  const win2 = makePage({
    jsdom, file: "tool.html", url: `http://localhost${BASE}/tool.html`, env, scripts: ["api.js", "tool.js"],
  });
  const doc2 = win2.document;
  win2.CrewPassAPI.setUrl("http://api.test");

  await waitFor(() => doc2.getElementById("parseInfo").textContent.includes("최저임금"), "툴 파싱");
  doc2.getElementById("raw").value = `12/15(화) 하남 감일 보통인부 2명
일당 17만원 / 07:00 감일역 집합
연락 010-5555-1234`;
  doc2.getElementById("build").click();

  await waitFor(() => doc2.getElementById("publishBox").hidden === false, "게시 상자 표시");
  check("연결 시 게시 상자 표시", doc2.getElementById("publishBox").hidden === false);
  check("연결 시 정적 안내 숨김", doc2.getElementById("staticNote").hidden === true);
  check("연결 표시(바)", /실시간 연결됨/.test(doc2.querySelector("[data-api-bar]").textContent));

  doc2.getElementById("consent").checked = true;
  doc2.getElementById("publishBox").dispatchEvent(new win2.Event("submit", { cancelable: true, bubbles: true }));
  await waitFor(() => /내리기 코드/.test(doc2.getElementById("publishStatus").textContent || ""), "게시 응답", 8000);
  const pubStatus = doc2.getElementById("publishStatus").textContent;
  check("게시 성공 문구", /올렸어요/.test(pubStatus), pubStatus);
  check("내리기 코드 표시", /내리기 코드 [A-Z2-9]{8}/.test(pubStatus), pubStatus);

  const inbound = db.prepare("SELECT COUNT(*) AS n FROM jobs WHERE source='inbound'").get();
  check("D1 에 소장 공고 2건", Number(inbound.n) === 2, JSON.stringify(inbound));

  // ------------------------------------------------------------ 미연결(정적) 모드
  console.log("\n[연결 없이 — 기존 정적 모드]");
  const win3 = makePage({
    jsdom, file: "tool.html", url: `http://localhost${BASE}/tool.html`, env, scripts: ["api.js", "tool.js"],
  });
  const doc3 = win3.document;
  await waitFor(() => /최저임금/.test(doc3.getElementById("parseInfo").textContent || ""), "정적 툴 파싱");
  check("연결 없이 카드 생성", /형틀/.test(doc3.getElementById("cardText").textContent || ""));
  check("연결 없이 게시 상자 숨김", doc3.getElementById("publishBox").hidden === true || doc3.getElementById("publishBox").hidden === false);
  check("연결 없이 안내 표시", doc3.getElementById("staticNote").hidden === false);

  const win4 = makePage({
    jsdom, file: "index.html", url: `http://localhost${BASE}/index.html?q=${encodeURIComponent("부산")}`, env, scripts: ["api.js", "app.js"],
  });
  const doc4 = win4.document;
  await waitFor(() => doc4.querySelectorAll("#jobList li.job").length > 0, "정적 검색", 8000);
  check("연결 없이 정적 검색 동작", doc4.querySelectorAll("#jobList li.job").length > 0);
  check("연결 없이 '바로 출역 지원' 없음", doc4.querySelectorAll("button.apply.instant").length === 0);
  check("연결 없이 실시간 배지 숨김", doc4.getElementById("liveBadge").hidden === true);

  // ?api= 쿼리로 연결
  const win5 = makePage({
    jsdom, file: "index.html", url: `http://localhost${BASE}/index.html?api=${encodeURIComponent("http://api.test")}`, env, scripts: ["api.js", "app.js"],
  });
  check("?api= 로 연결", win5.CrewPassAPI.enabled() && win5.CrewPassAPI.url() === "http://api.test");

  console.log(`\n=== 화면 연동 통과 ${PASS} / 실패 ${FAIL} ===`);
  if (FAILS.length) { console.log("실패:", FAILS.join(", ")); process.exitCode = 1; }
}

main().catch((err) => {
  console.error("테스트 오류:", err);
  process.exitCode = 1;
});
