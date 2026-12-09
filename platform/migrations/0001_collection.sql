CREATE TABLE sources (
  id TEXT PRIMARY KEY,
  enabled INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'pending',
  checked_at TEXT,
  succeeded_at TEXT,
  item_count INTEGER NOT NULL DEFAULT 0,
  retry_at TEXT,
  failures INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE articles (
  id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL REFERENCES sources(id),
  original_guid TEXT,
  title TEXT NOT NULL,
  summary TEXT NOT NULL,
  link TEXT NOT NULL,
  published_at TEXT,
  state TEXT NOT NULL CHECK (state IN ('published','suppressed','review')),
  collected_at TEXT NOT NULL
);
CREATE INDEX articles_feed ON articles(state, published_at DESC);
CREATE TABLE administrators (email TEXT PRIMARY KEY);
CREATE TABLE activity (
  id INTEGER PRIMARY KEY,
  at TEXT NOT NULL,
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  target TEXT NOT NULL
);
CREATE TABLE collector_lease (id INTEGER PRIMARY KEY CHECK (id = 1), owner TEXT, expires TEXT);
INSERT INTO collector_lease (id) VALUES (1);
