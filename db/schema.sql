-- job-agent SQLite schema, v1 (DESIGN.md section 5). Starting point: adjust during phase 1 and record changes in DESIGN.md.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS jobs (
  id               TEXT PRIMARY KEY,          -- md5(source + url), same algorithm as v1, stable across days
  source           TEXT NOT NULL,             -- simplify_intern | simplify_newgrad | vanshb03_intern | greenhouse | lever | ashby | workday | manual
  ats              TEXT,                      -- greenhouse | lever | ashby | workday | other
  company          TEXT NOT NULL,
  title            TEXT NOT NULL,
  url              TEXT NOT NULL,
  location         TEXT,
  direction        TEXT,                      -- DE | DA | DS | AI_E | PM | ML | NULL
  job_type         TEXT,                      -- intern | new_grad
  posted_at        TEXT,
  first_seen       TEXT NOT NULL,
  last_seen        TEXT NOT NULL,
  is_open          INTEGER NOT NULL DEFAULT 1,
  closed_at        TEXT,
  jd_text          TEXT,
  pay_min          REAL, pay_max REAL, pay_unit TEXT,   -- hour | week | month | year
  sponsorship_flag TEXT,                      -- offers | none_stated | explicitly_no | citizenship_required (D23)
  h1b_summary      TEXT,                      -- JSON
  score            REAL,
  score_reasons    TEXT,                      -- JSON {pros, cons, skills, skip, components}; pros/cons items are {zh, en} (collect/score.py)
  dismissed        INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_jobs_first_seen ON jobs(first_seen);
CREATE INDEX IF NOT EXISTS idx_jobs_direction ON jobs(direction, is_open);

CREATE TABLE IF NOT EXISTS applications (
  id                TEXT PRIMARY KEY,
  job_id            TEXT NOT NULL UNIQUE REFERENCES jobs(id),
  status            TEXT NOT NULL,            -- preparing | needs_answer | needs_takeover | ready | submitted | assessment | interview | offer | rejected | dismissed
  resume_variant    TEXT,
  review_level      TEXT,                     -- direct | look
  content_hash      TEXT,                     -- hash of everything that will be submitted
  prepared_at       TEXT,
  submitted_at      TEXT,
  last_event        TEXT,
  last_event_at     TEXT,
  last_event_source TEXT,                     -- agent | user | email
  takeover_reason   TEXT
);
CREATE INDEX IF NOT EXISTS idx_app_status ON applications(status);

CREATE TABLE IF NOT EXISTS form_answers (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  application_id TEXT NOT NULL REFERENCES applications(id),
  page           INTEGER,
  question_text  TEXT NOT NULL,
  field_type     TEXT,                        -- text | textarea | select | radio | checkbox | file
  options        TEXT,                        -- JSON
  answer         TEXT,
  source         TEXT,                        -- kb_exact | kb_semantic | generated | user_new
  kb_id          INTEGER REFERENCES kb_entries(id),
  sensitive      INTEGER NOT NULL DEFAULT 0,
  confidence     REAL
);

CREATE TABLE IF NOT EXISTS approvals (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  application_id TEXT NOT NULL REFERENCES applications(id),
  content_hash   TEXT NOT NULL,               -- must equal applications.content_hash at submit time
  channel        TEXT NOT NULL,               -- dashboard | discord
  approved_at    TEXT NOT NULL,
  consumed_at    TEXT                         -- set when the submit succeeds; never reused
);

CREATE TABLE IF NOT EXISTS kb_entries (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  category    TEXT NOT NULL,                  -- fixed | standard | company
  company     TEXT,                           -- only for category = company
  question    TEXT NOT NULL,
  description TEXT,                           -- the form's explanation of the question, when it had one
  answer      TEXT NOT NULL,
  sensitive   INTEGER NOT NULL DEFAULT 0,     -- sponsorship, work authorization, salary, background check, EEO ...
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL,
  use_count   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS kb_pending (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  application_id TEXT REFERENCES applications(id),
  question_text  TEXT NOT NULL,
  description    TEXT,                     -- the form's explanation of the question
  section        TEXT,                     -- the part of the form it is in (Education ...)
  field_type     TEXT,
  options        TEXT,
  asked_at       TEXT NOT NULL,
  answered_at    TEXT,
  kb_id          INTEGER REFERENCES kb_entries(id),
  suggestion     TEXT                      -- D65: the recommended answers to pick from (JSON, apply/suggest.py)
);

-- D65: another wording of a question that knowledge-base entries answer, confirmed by the user once.
-- The answer follows its entries: it is used as it is only while every entry in `basis` still says what it
-- said when the user confirmed it; after an edit the question is worked out again.
CREATE TABLE IF NOT EXISTS kb_aliases (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  kb_id       INTEGER NOT NULL REFERENCES kb_entries(id) ON DELETE CASCADE,   -- the main entry it came from
  company     TEXT,                        -- set when the user kept it for this company only
  question    TEXT NOT NULL,
  description TEXT,
  section     TEXT,
  answer      TEXT NOT NULL,               -- the answer the user confirmed for this wording
  basis       TEXT NOT NULL,               -- JSON {entry id: that entry's answer when confirmed}
  created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  application_id TEXT REFERENCES applications(id),
  kind           TEXT NOT NULL,               -- cover_letter | resume | screenshot | confirmation
  path           TEXT NOT NULL,
  version        INTEGER NOT NULL DEFAULT 1,
  created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS emails (
  gmail_id       TEXT PRIMARY KEY,
  thread_id      TEXT,
  received_at    TEXT,
  sender         TEXT,
  subject        TEXT,
  category       TEXT,                        -- received | rejection | assessment | interview | request_info | offer | suspicious | other | linkedin_accept | linkedin_export_ready
  company        TEXT,
  role           TEXT,
  application_id TEXT REFERENCES applications(id),
  confidence     REAL,
  user_override  TEXT,
  processed_at   TEXT,
  summary        TEXT,                        -- JSON {zh, en}: one sentence for the dashboard
  deadline       TEXT,                        -- YYYY-MM-DD the email says to act by (assessment, request_info ...)
  classified_by  TEXT                         -- rule | model | user
);

CREATE TABLE IF NOT EXISTS contacts (
  linkedin_url  TEXT PRIMARY KEY,
  first_name    TEXT, last_name TEXT,
  company       TEXT, position TEXT,
  connected_on  TEXT,
  grp           TEXT,                         -- classmate | uiuc_alumni | uchicago_staff | industry | ...
  prev_company  TEXT,
  imported_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS outreach (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  linkedin_url    TEXT NOT NULL UNIQUE,
  name            TEXT, company TEXT, title TEXT,
  reason          TEXT,
  status          TEXT NOT NULL,              -- want | invited | connected | talked | referred
  wave            INTEGER,
  note_draft      TEXT,                       -- invitation note, <= 300 chars
  followup_draft  TEXT,                       -- message after acceptance
  updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS accounts (
  ats        TEXT NOT NULL,
  company    TEXT NOT NULL,
  username   TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (ats, company)                  -- passwords live only in personal/accounts.yaml (D9)
);

CREATE TABLE IF NOT EXISTS action_log (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  ts              TEXT NOT NULL,
  actor           TEXT NOT NULL,              -- agent | user
  action          TEXT NOT NULL,              -- submit | label | archive | register_account | approve | pause | ...
  application_id  TEXT,
  detail          TEXT,                       -- JSON; never contains passwords
  screenshot_path TEXT
);

CREATE TABLE IF NOT EXISTS runs (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  task        TEXT NOT NULL,                  -- collect | prepare | email | contacts_import | summary
  started_at  TEXT NOT NULL,
  finished_at TEXT,
  ok          INTEGER,
  summary     TEXT,                           -- JSON counts
  error       TEXT
);

CREATE TABLE IF NOT EXISTS llm_usage (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  ts         TEXT NOT NULL,
  task       TEXT NOT NULL,
  model      TEXT NOT NULL,
  tokens_in  INTEGER, tokens_out INTEGER
);

CREATE TABLE IF NOT EXISTS settings (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL                         -- e.g. paused, dry_run_override
);
