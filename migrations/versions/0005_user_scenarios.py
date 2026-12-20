"""Store immutable versions of user stress scenarios."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005_user_scenarios"
down_revision = "0004_raw_processed_curves"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_scenario_versions",
        sa.Column("scenario_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("curve_date", sa.Date(), nullable=False),
        sa.Column("buckets", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("scenario_id", "version"),
        sa.CheckConstraint("version > 0", name="ck_user_scenario_version_positive"),
    )


def downgrade() -> None:
    op.drop_table("user_scenario_versions")
