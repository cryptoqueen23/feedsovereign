CREATE TABLE paypal_checkout (
  reference TEXT PRIMARY KEY,
  subscription_id TEXT NOT NULL UNIQUE,
  email TEXT NOT NULL,
  tier TEXT NOT NULL CHECK (tier IN ('professional','premium'))
);
