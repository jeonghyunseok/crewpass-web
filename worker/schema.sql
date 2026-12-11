-- 크루패스 D1 스키마 (SQLite)
--   wrangler d1 execute crewpass-db --remote --file=./schema.sql
-- 공고(jobs)에는 공공 수집 공고(source='eum')와 소장 직접 등록(source='inbound')이 함께 들어간다.

CREATE TABLE IF NOT EXISTS jobs (
  id              TEXT PRIMARY KEY,
  source          TEXT NOT NULL DEFAULT 'inbound',   -- 'eum'(공공 수집) | 'inbound'(소장 등록)
  source_name     TEXT,
  source_url      TEXT,
  title           TEXT NOT NULL,
  company         TEXT,
  region          TEXT,
  sido            TEXT,
  region_label    TEXT,
  region_group    INTEGER DEFAULT 0,
  trade           TEXT,
  employment_type TEXT,
  work_kind       TEXT,                              -- 일용 | 단기 | 상용
  headcount       INTEGER DEFAULT 1,
  filled          INTEGER DEFAULT 0,
  work_date       TEXT,                              -- YYYY-MM-DD (출역일)
  pay_type        TEXT,                              -- 일급 | 시급 | 월급
  pay             INTEGER,
  pay_min         INTEGER,
  pay_max         INTEGER,
  pay_text        TEXT,
  hourly_equiv    INTEGER,
  minwage_ok      INTEGER DEFAULT 1,                 -- 0이면 노출·게시 제외
  contact         TEXT,
  meeting         TEXT,                              -- 집합 장소
  supplies        TEXT,                              -- 준비물
  description     TEXT,
  lat             REAL,
  lng             REAL,
  geo_label       TEXT,
  geo_precision   TEXT,
  posted_at       TEXT,
  deadline        TEXT,
  collected_at    TEXT,
  created_at      TEXT NOT NULL,
  status          TEXT NOT NULL DEFAULT 'open',      -- open | closed
  manage_hash     TEXT,                              -- 내리기 코드 SHA-256 (inbound만)
  ip_hash         TEXT,
  sponsored       INTEGER DEFAULT 0,
  sponsored_until TEXT,
  applications    INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_jobs_source ON jobs(source);
CREATE INDEX IF NOT EXISTS idx_jobs_region ON jobs(region);
CREATE INDEX IF NOT EXISTS idx_jobs_created ON jobs(created_at);

-- 실시간 출역 지원 (근로자 → 소장)
CREATE TABLE IF NOT EXISTS applications (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  lead_id        TEXT UNIQUE,
  job_id         TEXT NOT NULL,
  name           TEXT NOT NULL,
  phone          TEXT NOT NULL,
  trade          TEXT,
  available_date TEXT,
  memo           TEXT,
  surface        TEXT DEFAULT 'web',                  -- web | mcp | api
  channel        TEXT,
  created_at     TEXT NOT NULL,
  ip_hash        TEXT,
  ua             TEXT
);
CREATE INDEX IF NOT EXISTS idx_apps_job ON applications(job_id);
CREATE INDEX IF NOT EXISTS idx_apps_created ON applications(created_at);
CREATE INDEX IF NOT EXISTS idx_apps_phone ON applications(phone);

-- 지원·전화·원문·MCP 연결 리드 (과금 스위치가 켜지면 billed/amount가 채워진다)
CREATE TABLE IF NOT EXISTS leads (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  lead_id    TEXT UNIQUE,
  created_at TEXT NOT NULL,
  job_id     TEXT,
  kind       TEXT NOT NULL,                           -- call | link | apply | mcp
  surface    TEXT,
  name       TEXT,
  phone      TEXT,
  sponsored  INTEGER DEFAULT 0,
  billed     INTEGER DEFAULT 0,
  amount_krw INTEGER DEFAULT 0,
  ua         TEXT,
  ip_hash    TEXT,
  meta       TEXT
);
CREATE INDEX IF NOT EXISTS idx_leads_job ON leads(job_id);
CREATE INDEX IF NOT EXISTS idx_leads_created ON leads(created_at);
CREATE INDEX IF NOT EXISTS idx_leads_kind ON leads(kind);

-- 상단 추천(스폰서). 베타 기간에는 price_krw=0, billed=0
CREATE TABLE IF NOT EXISTS sponsors (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id     TEXT NOT NULL,
  started_at TEXT NOT NULL,
  until_at   TEXT NOT NULL,
  days       INTEGER,
  price_krw  INTEGER DEFAULT 0,
  billed     INTEGER DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sponsors_job ON sponsors(job_id);
CREATE INDEX IF NOT EXISTS idx_sponsors_until ON sponsors(until_at);

-- 수집·등록·내리기 로그
CREATE TABLE IF NOT EXISTS collect_logs (
  id     INTEGER PRIMARY KEY AUTOINCREMENT,
  ran_at TEXT NOT NULL,
  source TEXT,
  ok     INTEGER,
  count  INTEGER,
  detail TEXT
);
