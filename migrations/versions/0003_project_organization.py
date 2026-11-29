"""Add reversible project organization without changing approved plans or removing history."""

from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("projects", sa.Column("display_name", sa.String(160), nullable=True))
    op.add_column("projects", sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_index("ix_projects_archived", "projects", ["archived"])


def downgrade():
    op.drop_index("ix_projects_archived", table_name="projects")
    op.drop_column("projects", "archived")
    op.drop_column("projects", "display_name")
