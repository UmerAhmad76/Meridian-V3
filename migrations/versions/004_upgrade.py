"""Versioned model deployment, preferences, security and event time."""

from alembic import op

revision = "004_upgrade"
down_revision = "003_receipts"


def upgrade():
    op.execute("""
    ALTER TABLE events ADD COLUMN occurred timestamptz;
    UPDATE events SET occurred=received;
    ALTER TABLE events ALTER COLUMN occurred SET DEFAULT clock_timestamp();
    ALTER TABLE events ALTER COLUMN occurred SET NOT NULL;
    CREATE INDEX events_time ON events(occurred,seq) WHERE processed IS NOT NULL;
    CREATE INDEX cart_pending ON events(seq desc) WHERE kind='cart' AND rid IS NOT NULL;
    CREATE INDEX category_price ON catalog(category,price_cents,id) WHERE active;
    CREATE TABLE saved_items(
        owner text REFERENCES accounts(id) ON DELETE CASCADE,
        item text REFERENCES catalog(id), saved_at timestamptz DEFAULT now(),
        PRIMARY KEY(owner,item));
    CREATE TABLE identity_factors(
        owner text PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
        verified boolean NOT NULL DEFAULT false, verify_digest text UNIQUE, verify_until timestamptz,
        pending text, pending_until timestamptz, otp text, last_step bigint, recovery text[] NOT NULL DEFAULT '{}');
    CREATE TABLE spent_tokens(
        digest text PRIMARY KEY, login_id text NOT NULL REFERENCES login_sessions(id) ON DELETE CASCADE,
        used_at timestamptz NOT NULL DEFAULT now());
    CREATE INDEX spent_login ON spent_tokens(login_id);
    CREATE TABLE worker_status(name text PRIMARY KEY, seen timestamptz NOT NULL, batch integer NOT NULL);
    CREATE TABLE candidates(
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, created timestamptz DEFAULT now(),
        weights jsonb NOT NULL, fingerprint text NOT NULL, report jsonb, run_id text, source_version int NOT NULL);
    CREATE TABLE deployments(
        version integer PRIMARY KEY, candidate bigint REFERENCES candidates,
        deployed timestamptz DEFAULT now(), reason text NOT NULL);
    """)


def downgrade():
    raise RuntimeError(
        "Security state is forward-only. Restore a verified pre-upgrade backup."
    )
