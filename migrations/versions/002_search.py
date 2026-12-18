from alembic import op

revision = "002_search"
down_revision = "001_platform"


def upgrade():
    op.execute("""create table search_clock(singleton bool primary key check(singleton), revision bigint not null);
    insert into search_clock values(true,0);
    alter table catalog add column vector_id bigint generated always as identity unique;
    alter table catalog add column revision bigint default 0 not null;
    create index catalog_changes on catalog(revision);
    create function mark_changed() returns trigger language plpgsql as $$
    begin
       update search_clock set revision=revision+1 returning revision into new.revision;
       return new;
    end $$;
    create trigger vector_changed before insert or update of embedding,active on catalog for each row execute function mark_changed();
    create index exposure_account on exposures(uid,served desc);
    create table training_runs(version integer primary key, run_id text,loss jsonb,pairs integer,created timestamptz default now());""")


def downgrade():
    op.execute(
        """drop trigger vector_changed on catalog; drop function mark_changed(); drop table search_clock,training_runs; drop index exposure_account; alter table catalog drop column revision,drop column vector_id;"""
    )
