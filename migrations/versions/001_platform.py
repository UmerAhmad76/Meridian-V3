"""Baseline legacy ranking schema and add accounts."""

from alembic import op

from meridian.accounts import Base
from meridian.engine import ROOT

revision = "001_platform"
down_revision = None


def upgrade():
    con = op.get_bind()
    con.exec_driver_sql((ROOT / "schema.sql").read_text())
    Base.metadata.create_all(con)


def downgrade():
    raise RuntimeError("Forward-only baseline. Restore a verified database backup.")
