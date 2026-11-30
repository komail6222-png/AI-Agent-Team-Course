"""Record hosted project ownership while preserving existing local projects."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "project_owners",
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id"), primary_key=True),
        sa.Column("owner_key", sa.String(64), nullable=False),
    )
    op.create_index("ix_project_owners_owner_key", "project_owners", ["owner_key"])


def downgrade():
    # Dropping populated ownership would make previously scoped projects local.
    owners = sa.table("project_owners", sa.column("project_id", sa.String(36)))
    owned_project = op.get_bind().execute(sa.select(owners.c.project_id).limit(1)).first()
    if owned_project:
        raise RuntimeError("Remove owned projects from this deployment before downgrading the ownership schema")
    op.drop_index("ix_project_owners_owner_key", table_name="project_owners")
    op.drop_table("project_owners")
