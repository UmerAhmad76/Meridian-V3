CREATE TABLE IF NOT EXISTS model (
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
 version integer NOT NULL, weights jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS catalog (
 id text PRIMARY KEY, title text NOT NULL, category text NOT NULL,
 price_cents integer NOT NULL CHECK(price_cents>0),
 features real[] NOT NULL, embedding real[] NOT NULL, bucket integer NOT NULL,
 popularity integer DEFAULT 0 NOT NULL, created timestamptz DEFAULT clock_timestamp(),
 active boolean NOT NULL DEFAULT true
);
CREATE INDEX IF NOT EXISTS bucket_hits ON catalog(bucket,popularity DESC,id) WHERE active;
CREATE INDEX IF NOT EXISTS popular ON catalog(popularity DESC,id) WHERE active;
CREATE INDEX IF NOT EXISTS recent ON catalog(created DESC,id) WHERE active;
CREATE TABLE IF NOT EXISTS profiles (
 uid text PRIMARY KEY, features real[] NOT NULL, embedding real[] NOT NULL,
 updates bigint NOT NULL, updated timestamptz DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS experiments (
 name text PRIMARY KEY, percent integer NOT NULL CHECK(percent BETWEEN 0 AND 100),
 live boolean DEFAULT true, created timestamptz DEFAULT clock_timestamp()
);
CREATE UNIQUE INDEX IF NOT EXISTS one_live ON experiments(live) WHERE live;
INSERT INTO experiments(name,percent) SELECT 'discovery-1',50 WHERE NOT EXISTS (SELECT FROM experiments) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS exposures (
 rid uuid PRIMARY KEY, uid text NOT NULL, experiment text REFERENCES experiments,
 arm text NOT NULL, items text[] NOT NULL, prices integer[] NOT NULL,
 diversity real NOT NULL, latency_ms real NOT NULL, version integer NOT NULL,
 served timestamptz DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS run_exposures ON exposures(experiment,served);
CREATE TABLE IF NOT EXISTS events (
 seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, eid uuid UNIQUE NOT NULL,
 uid text NOT NULL, item text REFERENCES catalog NOT NULL,
 kind text CHECK(kind IN ('view','click','cart','purchase')) NOT NULL,
 rid uuid REFERENCES exposures, cents integer NOT NULL DEFAULT 0,
 received timestamptz DEFAULT clock_timestamp(), processed timestamptz
);
CREATE INDEX IF NOT EXISTS queue ON events(seq) WHERE processed IS NULL;
CREATE INDEX IF NOT EXISTS history ON events(uid,seq DESC);
CREATE INDEX IF NOT EXISTS outcomes ON events(rid) WHERE rid IS NOT NULL;
