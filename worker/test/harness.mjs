// 로컬 테스트용 D1 대역 — node:sqlite (Node 22+) 로 D1 API 를 흉내 낸다.
// 실제 배포는 Cloudflare D1 을 쓰고, 여기서는 같은 SQL 이 그대로 도는지 확인한다.

import { DatabaseSync } from "node:sqlite";

function normParam(value) {
  if (value === undefined || value === null) return null;
  if (typeof value === "boolean") return value ? 1 : 0;
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (value instanceof Date) return value.toISOString();
  if (typeof value === "object") return JSON.stringify(value);
  return value;
}

function makeStmt(db, sql, params = []) {
  const clean = sql.replace(/\s+/g, " ").trim();
  return {
    _sql: clean,
    _params: params,
    bind(...args) {
      return makeStmt(db, sql, args.map(normParam));
    },
    async first(column) {
      const row = db.prepare(sql).get(...params);
      if (!row) return null;
      return column ? row[column] : row;
    },
    async all() {
      const rows = db.prepare(sql).all(...params);
      return { results: rows, success: true, meta: { changes: 0, last_row_id: 0 } };
    },
    async run() {
      const info = db.prepare(sql).run(...params);
      return {
        success: true,
        meta: {
          changes: Number(info.changes || 0),
          last_row_id: Number(info.lastInsertRowid || 0),
          duration: 0,
        },
        results: [],
      };
    },
  };
}

export function createDatabase(path = ":memory:") {
  return new DatabaseSync(path);
}

export function createD1(db) {
  return {
    prepare(sql) {
      return makeStmt(db, sql);
    },
    async batch(statements) {
      const out = [];
      db.exec("BEGIN");
      try {
        for (const stmt of statements) out.push(await stmt.run());
        db.exec("COMMIT");
      } catch (err) {
        db.exec("ROLLBACK");
        throw err;
      }
      return out;
    },
    async exec(sql) {
      db.exec(sql);
      return { count: 0, duration: 0 };
    },
  };
}

// 테스트 한 벌(DB + worker env)을 만든다.
export async function makeEnv({ seedSqlPath = null } = {}) {
  const { readFileSync } = await import("node:fs");
  const { fileURLToPath } = await import("node:url");
  const { dirname, resolve } = await import("node:path");
  const here = dirname(fileURLToPath(import.meta.url));
  const db = createDatabase(":memory:");
  const schema = readFileSync(resolve(here, "..", "schema.sql"), "utf8");
  db.exec(schema);
  if (seedSqlPath) db.exec(readFileSync(seedSqlPath, "utf8"));
  const env = {
    DB: createD1(db),
    BILLING_ENABLED: "false",
    ADMIN_TOKEN: "test-admin",
    CORS_ORIGIN: "*",
    PUBLIC_BASE: "https://jeonghyunseok.github.io/crewpass-web",
  };
  return { db, env };
}

export async function call(worker, env, path, { method = "GET", body, headers = {}, origin = "https://crewpass-api.example.workers.dev" } = {}) {
  const init = { method, headers: { ...headers } };
  if (body !== undefined) {
    init.headers["content-type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  const request = new Request(origin + path, init);
  const response = await worker.fetch(request, env, {});
  const raw = await response.text();
  let data = null;
  if (raw) {
    try { data = JSON.parse(raw); } catch { data = raw; }
  }
  return { status: response.status, headers: response.headers, data, raw };
}
