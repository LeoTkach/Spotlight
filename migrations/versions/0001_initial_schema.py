"""Initial schema: searches, their map data, detections and analyst review actions.

Runs spotlight/db/schema.sql, whose statements are idempotent, so a database created before
migrations existed is brought under Alembic without changes.

Revision ID: 0001
Revises:
Create Date: 2026-11-28
"""

import os

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = os.path.join(os.path.dirname(__file__), "..", "..", "spotlight", "db", "schema.sql")


def upgrade():
    for statement in open(SCHEMA).read().split(";"):
        if statement.strip():
            op.get_bind().exec_driver_sql(statement)


def downgrade():
    for table in ("review_actions", "detections", "search_results", "searches"):
        op.execute(f"DROP TABLE IF EXISTS {table}")
