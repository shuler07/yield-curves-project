"""Add immutable calculations and lifecycle to existing scenario versions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006_custom_scenario_curves"
down_revision = "0005_user_scenarios"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_scenarios",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
    )
    op.execute(
        "INSERT INTO user_scenarios (id) SELECT DISTINCT scenario_id FROM user_scenario_versions"
    )
    op.add_column("user_scenario_versions", sa.Column("description", sa.Text()))
    op.add_column(
        "user_scenario_versions",
        sa.Column("legacy_grid", sa.Boolean(), server_default=sa.true(), nullable=False),
    )
    op.alter_column("user_scenario_versions", "legacy_grid", server_default=sa.false())
    op.execute("""
        CREATE FUNCTION valid_user_scenario_grid(grid jsonb) RETURNS boolean
        LANGUAGE sql IMMUTABLE STRICT AS $$
            SELECT CASE WHEN jsonb_typeof(grid) = 'array' THEN
                jsonb_array_length(grid) BETWEEN 1 AND 100
                    AND NOT EXISTS (
                        SELECT 1
                        FROM (
                            SELECT (bucket->>'lower_years')::numeric AS lower_years,
                                   (bucket->>'upper_years')::numeric AS upper_years,
                                   lag((bucket->>'upper_years')::numeric) OVER (ORDER BY idx) AS previous_upper
                            FROM jsonb_array_elements(grid) WITH ORDINALITY AS items(bucket, idx)
                        ) AS bounds
                        WHERE lower_years IS DISTINCT FROM coalesce(previous_upper, 0)
                           OR upper_years IS NULL OR upper_years <= lower_years OR upper_years > 100
                    )
                ELSE false END
        $$;
    """)
    op.create_check_constraint(
        "ck_user_scenario_version_grid", "user_scenario_versions",
        "legacy_grid OR valid_user_scenario_grid(buckets)",
    )
    op.create_foreign_key(
        "fk_user_scenario_version_scenario",
        "user_scenario_versions",
        "user_scenarios",
        ["scenario_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_table(
        "user_scenario_curves",
        sa.Column("scenario_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("curve_date", sa.Date(), nullable=False),
        sa.Column("quote_time", sa.Time(), nullable=False),
        sa.Column("methodology_version", sa.String(64), nullable=False),
        sa.Column("points", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("scenario_id", "version", "curve_date", "quote_time"),
        sa.ForeignKeyConstraint(
            ["scenario_id", "version"],
            ["user_scenario_versions.scenario_id", "user_scenario_versions.version"],
            name="fk_user_scenario_curve_version",
            ondelete="RESTRICT",
        ),
    )


def downgrade() -> None:
    # Older deployments have no place to retain snapshots, descriptions or archive state.
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM user_scenario_curves)
                OR EXISTS (SELECT 1 FROM user_scenario_versions WHERE description IS NOT NULL OR NOT legacy_grid)
                OR EXISTS (SELECT 1 FROM user_scenarios WHERE NOT is_active) THEN
                RAISE EXCEPTION 'Cannot downgrade: custom scenario calculations or metadata would be lost';
            END IF;
        END $$;
    """)
    op.drop_table("user_scenario_curves")
    op.drop_constraint(
        "fk_user_scenario_version_scenario",
        "user_scenario_versions",
        type_="foreignkey",
    )
    op.drop_constraint("ck_user_scenario_version_grid", "user_scenario_versions", type_="check")
    op.execute("DROP FUNCTION valid_user_scenario_grid(jsonb)")
    op.drop_column("user_scenario_versions", "legacy_grid")
    op.drop_column("user_scenario_versions", "description")
    op.drop_table("user_scenarios")
