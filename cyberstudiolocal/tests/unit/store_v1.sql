-- 实验库第 1 版的表（M1 之前的程序）。冻结在这里给迁移的测试用，不改。
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS algorithms (
  algo_ref TEXT PRIMARY KEY, algorithm_id TEXT NOT NULL, version TEXT NOT NULL, owner TEXT, namespace TEXT,
  stage TEXT, manifest_json TEXT NOT NULL, manifest_sha TEXT NOT NULL, code_digest TEXT,
  registered_at TEXT, registered_by TEXT, status TEXT DEFAULT 'active');
CREATE TABLE IF NOT EXISTS artifacts (
  artifact_id TEXT PRIMARY KEY, kind TEXT NOT NULL, content_schema TEXT, run_id TEXT, attempt INTEGER,
  node TEXT, output_name TEXT, sha256 TEXT NOT NULL, byte_length INTEGER NOT NULL, uri TEXT NOT NULL,
  media_type TEXT, evidence_kind TEXT NOT NULL, visibility TEXT NOT NULL DEFAULT 'public',
  provenance_json TEXT NOT NULL, summary_json TEXT, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS artifacts_run ON artifacts(run_id);
CREATE INDEX IF NOT EXISTS artifacts_kind ON artifacts(kind);
CREATE TABLE IF NOT EXISTS lineage (child TEXT NOT NULL, parent TEXT NOT NULL, role TEXT NOT NULL DEFAULT '',
  PRIMARY KEY(child, parent, role));
CREATE INDEX IF NOT EXISTS lineage_parent ON lineage(parent);
CREATE TABLE IF NOT EXISTS refs (name TEXT PRIMARY KEY, artifact_id TEXT NOT NULL, version INTEGER NOT NULL,
  updated_at TEXT, updated_by TEXT);
CREATE TABLE IF NOT EXISTS ref_log (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, version INTEGER,
  artifact_id TEXT, previous TEXT, at TEXT, by TEXT, reason TEXT, evidence_json TEXT);
CREATE TABLE IF NOT EXISTS invalidations (artifact_id TEXT PRIMARY KEY, reason TEXT, by TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS experiments (experiment_id TEXT PRIMARY KEY, title TEXT, kind TEXT, spec_json TEXT,
  spec_sha TEXT, created_at TEXT, created_by TEXT, session TEXT, status TEXT, summary_json TEXT,
  report_artifact TEXT);
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY, experiment_id TEXT, arm TEXT, seed INTEGER, title TEXT, pipeline TEXT, mode TEXT,
  status TEXT NOT NULL, spec_json TEXT NOT NULL, spec_sha TEXT NOT NULL, plan_json TEXT, lock_json TEXT,
  base_run TEXT, idempotency_key TEXT UNIQUE, principal TEXT, role TEXT, session TEXT, created_at TEXT,
  started_at TEXT, ended_at TEXT, current_attempt INTEGER DEFAULT 1, cancel_requested INTEGER DEFAULT 0,
  progress REAL DEFAULT 0, current_node TEXT, result_json TEXT, evidence_kind TEXT);
CREATE INDEX IF NOT EXISTS runs_exp ON runs(experiment_id);
CREATE TABLE IF NOT EXISTS attempts (run_id TEXT, attempt INTEGER, status TEXT, started_at TEXT, ended_at TEXT,
  heartbeat_at TEXT, worker_pid INTEGER, host TEXT, error TEXT, PRIMARY KEY(run_id, attempt));
CREATE TABLE IF NOT EXISTS node_runs (run_id TEXT, attempt INTEGER, node TEXT, status TEXT, op TEXT,
  cache_key TEXT, cache_hit INTEGER DEFAULT 0, reused_from TEXT, started_at TEXT, ended_at TEXT,
  outputs_json TEXT, metrics_json TEXT, error_json TEXT, PRIMARY KEY(run_id, attempt, node));
CREATE TABLE IF NOT EXISTS events (gseq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE, run_id TEXT,
  attempt INTEGER, seq INTEGER, node TEXT, ts TEXT, type TEXT, payload_json TEXT, dedupe_key TEXT UNIQUE,
  UNIQUE(run_id, attempt, seq));
CREATE TABLE IF NOT EXISTS cache (cache_key TEXT PRIMARY KEY, op TEXT, node TEXT, outputs_json TEXT, run_id TEXT,
  created_at TEXT);
CREATE TABLE IF NOT EXISTS ledgers (ledger_id TEXT PRIMARY KEY, scope TEXT, resource TEXT, granted REAL,
  used REAL DEFAULT 0, created_at TEXT, created_by TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS ledger_entries (entry_id INTEGER PRIMARY KEY AUTOINCREMENT, ledger_id TEXT, run_id TEXT,
  node TEXT, amount REAL, kind TEXT, reason TEXT, principal TEXT, ts TEXT, idem TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS evaluations (eval_id TEXT PRIMARY KEY, run_id TEXT, node TEXT, task_id TEXT,
  task_version INTEGER, task_status TEXT, domain TEXT, split TEXT, controller TEXT, twin TEXT, n_valid INTEGER,
  n_success INTEGER, success_rate REAL, metrics_json TEXT, evidence_kind TEXT, report_artifact TEXT,
  created_at TEXT);
CREATE TABLE IF NOT EXISTS comparisons (comparison_id TEXT PRIMARY KEY, experiment_id TEXT, runs_json TEXT,
  valid INTEGER, report_artifact TEXT, summary_json TEXT, created_at TEXT, created_by TEXT);
CREATE TABLE IF NOT EXISTS memory_items (item_id TEXT PRIMARY KEY, kind TEXT, title TEXT, body TEXT, status TEXT,
  links_json TEXT, tags_json TEXT, session TEXT, principal TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS memory_log (id INTEGER PRIMARY KEY AUTOINCREMENT, item_id TEXT, at TEXT, by TEXT,
  change_json TEXT);
CREATE TABLE IF NOT EXISTS access_log (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, principal TEXT, role TEXT,
  session TEXT, action TEXT, resource TEXT, allowed INTEGER, reason TEXT);
CREATE TABLE IF NOT EXISTS targets (target_id TEXT PRIMARY KEY, role TEXT, template TEXT, status TEXT,
  commitment TEXT, capabilities_json TEXT, created_at TEXT, notes TEXT);
CREATE TABLE IF NOT EXISTS tasks (task_id TEXT, version INTEGER, status TEXT, spec_json TEXT, digest TEXT,
  created_at TEXT, frozen_at TEXT, frozen_by TEXT, PRIMARY KEY(task_id, version));
CREATE TABLE IF NOT EXISTS feedback (feedback_id TEXT PRIMARY KEY, run_id TEXT, to_owner TEXT, artifact_id TEXT,
  created_at TEXT, created_by TEXT);
