from alembic import op

revision = "003_receipts"
down_revision = "002_search"


def upgrade():
    op.execute(
        """create table receipts(rid uuid references exposures,item text references catalog,eid uuid unique not null,primary key(rid,item))"""
    )


def downgrade():
    op.execute("drop table receipts")
