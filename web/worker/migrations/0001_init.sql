-- Per-visitor isolated demo state on Cloudflare D1 (SQLite).
-- Base 25 docs and 429 orders come from the real Python pipeline export;
-- D1 stores only per-session mutations, custom orders, uploads, and audit entries.

CREATE TABLE IF NOT EXISTS sessions (
  sid TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  feed_running INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS session_docs (
  sid TEXT NOT NULL,
  doc_id TEXT NOT NULL,
  received_at TEXT NOT NULL,
  status TEXT NOT NULL,
  po_number TEXT,
  supplier TEXT,
  detail_json TEXT NOT NULL,
  PRIMARY KEY (sid, doc_id),
  FOREIGN KEY (sid) REFERENCES sessions(sid) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS session_orders (
  sid TEXT NOT NULL,
  po_number TEXT NOT NULL,
  supplier TEXT NOT NULL,
  detail_json TEXT NOT NULL,
  PRIMARY KEY (sid, po_number),
  FOREIGN KEY (sid) REFERENCES sessions(sid) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS session_audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sid TEXT NOT NULL,
  at TEXT NOT NULL,
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  po_number TEXT,
  doc_id TEXT,
  detail TEXT NOT NULL,
  FOREIGN KEY (sid) REFERENCES sessions(sid) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_sessions_last_seen ON sessions(last_seen_at);
CREATE INDEX IF NOT EXISTS idx_session_docs_sid_time ON session_docs(sid, received_at DESC);
CREATE INDEX IF NOT EXISTS idx_session_orders_sid ON session_orders(sid, po_number);
CREATE INDEX IF NOT EXISTS idx_session_audit_sid ON session_audit(sid, at DESC);
