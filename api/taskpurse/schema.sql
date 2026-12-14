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

-- Only the opt-in seller writes here. One investigation has one settlement attempt.
CREATE TABLE IF NOT EXISTS research_orders(
 id uuid PRIMARY KEY,
 payer text NOT NULL,
 scope text NOT NULL,
 seller text NOT NULL,
 nonce text UNIQUE NOT NULL,
 terms jsonb NOT NULL,
 digest text NOT NULL,
 report jsonb NOT NULL,
 from_block bigint NOT NULL,
 expires bigint NOT NULL,
 tx text UNIQUE,
 confirmed boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK(NOT confirmed OR tx IS NOT NULL),
 UNIQUE(payer,seller,scope)
);
CREATE TABLE IF NOT EXISTS lookup_challenges(
 digest text PRIMARY KEY,
 job uuid NOT NULL REFERENCES research_orders(id),
 deadline timestamptz NOT NULL DEFAULT clock_timestamp()+interval '3 minutes'
);
CREATE TABLE IF NOT EXISTS deliveries(
 purse uuid NOT NULL REFERENCES purses(id),
 job uuid NOT NULL,
 digest text NOT NULL,
 report jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(purse,job)
);

-- Owner setup happens before a purse has funds. Store only public intent hashes.
CREATE TABLE IF NOT EXISTS trial_intents(
 treasury text NOT NULL,
 run uuid NOT NULL,
 action text NOT NULL CHECK(action IN ('trust','upload','deploy','deposit','dispatch')),
 binding text NOT NULL,
 expires timestamptz NOT NULL,
 tx text UNIQUE NOT NULL,
 max_stroops integer NOT NULL CHECK(max_stroops BETWEEN 100 AND 50000000),
 PRIMARY KEY(treasury,action),
 UNIQUE(run, action)
);
ALTER TABLE trial_intents ADD COLUMN IF NOT EXISTS outcome text NOT NULL
 DEFAULT 'pending' CHECK(outcome IN ('pending','confirmed','failed'));
