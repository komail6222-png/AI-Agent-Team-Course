"""Persist explicit web application profiles while retaining existing collection projects."""

from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "projects", sa.Column("web_profile", sa.String(20), nullable=False, server_default="collection")
    )


def downgrade():
    op.drop_column("projects", "web_profile")
