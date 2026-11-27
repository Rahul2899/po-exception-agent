-- Per-visitor uploaded attachment storage (size-capped <= 2 MB, cleaned up with 24h session TTL).

CREATE TABLE IF NOT EXISTS session_files (
  sid TEXT NOT NULL,
  doc_id TEXT NOT NULL,
  filename TEXT NOT NULL,
  content_type TEXT NOT NULL,
  body_b64 TEXT NOT NULL,
  PRIMARY KEY (sid, doc_id),
  FOREIGN KEY (sid) REFERENCES sessions(sid) ON DELETE CASCADE
);
