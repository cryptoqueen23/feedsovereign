ALTER TABLE articles ADD COLUMN available_since TEXT;
UPDATE articles SET available_since = collected_at WHERE state IN ('published', 'suppressed');
CREATE INDEX articles_availability ON articles(state, available_since);
CREATE TABLE subscriptions (
  email TEXT PRIMARY KEY,
  tier TEXT NOT NULL CHECK (tier IN ('professional','premium')),
  expires_at TEXT NOT NULL
);
CREATE TABLE editorial_snapshot (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  received_at INTEGER NOT NULL,
  records_json TEXT NOT NULL
);
CREATE TABLE consumed_checkout (session_id TEXT PRIMARY KEY);
