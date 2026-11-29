"""Preserve event chronology within one second on MySQL without removing history."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TIMESTAMPS = {
    "projects": ["created_at"],
    "approvals": ["created_at"],
    "runs": ["created_at", "updated_at"],
    "events": ["created_at"],
    "provider_calls": ["created_at"],
}


def upgrade():
    if op.get_bind().dialect.name == "mysql":
        for table, columns in TIMESTAMPS.items():
            for column in columns:
                op.alter_column(
                    table,
                    column,
                    type_=mysql.DATETIME(fsp=6),
                    existing_type=sa.DateTime(),
                    existing_nullable=False,
                )


def downgrade():
    if op.get_bind().dialect.name == "mysql":
        for table, columns in TIMESTAMPS.items():
            for column in columns:
                op.alter_column(
                    table,
                    column,
                    type_=sa.DateTime(),
                    existing_type=mysql.DATETIME(fsp=6),
                    existing_nullable=False,
                )
