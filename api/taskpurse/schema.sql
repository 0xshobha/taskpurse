CREATE TABLE IF NOT EXISTS purses(
 id uuid PRIMARY KEY,
 tenant text NOT NULL,
 request_id uuid NOT NULL,
 preview boolean NOT NULL,
 book jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (tenant,request_id)
);
CREATE TABLE IF NOT EXISTS purse_events(
 seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 purse uuid NOT NULL REFERENCES purses(id),
 job uuid,
 kind text NOT NULL,
 reference text,
 at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(kind,reference)
);
CREATE INDEX IF NOT EXISTS events_by_purse ON purse_events(purse,seq);
CREATE TABLE IF NOT EXISTS outbox(
 purse uuid NOT NULL REFERENCES purses(id),
 job uuid NOT NULL,
 stage text NOT NULL,
 lease uuid,
 until timestamptz,
 done boolean NOT NULL DEFAULT false,
 PRIMARY KEY (purse,job,stage)
);

-- A live wallet pair belongs to exactly one budget for its lifetime.
CREATE UNIQUE INDEX IF NOT EXISTS treasury_once ON purses ((book->'policy'->>'treasury')) WHERE NOT preview;
CREATE UNIQUE INDEX IF NOT EXISTS destination_once ON purses ((book->'policy'->>'recipient')) WHERE NOT preview;
CREATE INDEX IF NOT EXISTS preview_history ON purses(tenant,created_at DESC) WHERE preview;
CREATE TABLE IF NOT EXISTS redeemed(
 bridge_nonce text PRIMARY KEY,
 purse uuid NOT NULL REFERENCES purses(id),
 job uuid NOT NULL,
 UNIQUE(purse,job)
);
