"""Alembic environment for the platform's `saas` schema only.

Tenant schemas are created at run time and are never part of a migration.
Run through `python -m backend.saas.db`, which passes in its own connection.
"""
from alembic import context

from backend.saas.db import Base

context.configure(
    connection=context.config.attributes["connection"],
    target_metadata=Base.metadata,
    version_table_schema="saas",
    include_schemas=True,
    include_name=lambda name, kind, parents: kind != "schema" or name == "saas",
)
with context.begin_transaction():
    context.run_migrations()
