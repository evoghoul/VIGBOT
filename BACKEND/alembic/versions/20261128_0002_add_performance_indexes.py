"""Add secondary performance indexes on student_id, conversation_id, status, and date columns.

Revision ID: 20261128_0002
Revises: 20261128_0001
Create Date: 2026-11-28
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

from app.db_indexes import PERFORMANCE_INDEXES

revision: str = "20261128_0002"
down_revision: Union[str, Sequence[str], None] = "20261128_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    existing_tables = set(sa.inspect(bind).get_table_names())
    for idx_name, table_name, cols in PERFORMANCE_INDEXES:
        if table_name not in existing_tables:
            continue
        col_list = ", ".join(cols)
        op.execute(sa.text(f"CREATE INDEX IF NOT EXISTS {idx_name} ON {table_name} ({col_list})"))


def downgrade() -> None:
    for idx_name, _table_name, _cols in reversed(PERFORMANCE_INDEXES):
        op.execute(sa.text(f"DROP INDEX IF EXISTS {idx_name}"))
