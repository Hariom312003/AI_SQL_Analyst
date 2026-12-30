from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text


def differences(engine, metadata):
    with engine.connect() as conn:
        context = MigrationContext.configure(conn, opts={
            "include_schemas": True, "version_table_schema": "saas",
            "include_name": lambda name, kind, parents: kind != "schema" or name == "saas"})
        return compare_metadata(context, metadata)


def test_migrations_match_the_models(client):
    from backend.saas.db import Base, engine

    assert differences(engine, Base.metadata) == []


def test_database_from_before_migrations_is_upgraded_in_place(client, make_org):
    from backend.saas.db import Base, engine, init_db

    org = make_org()
    with engine.begin() as conn:  # what create_all used to leave behind
        conn.execute(text("DROP TABLE saas.password_resets, saas.alembic_version"))
    init_db()
    init_db()
    assert inspect(engine).has_table("password_resets", schema="saas")
    assert differences(engine, Base.metadata) == []
    assert org.get("/auth/me").status_code == 200
