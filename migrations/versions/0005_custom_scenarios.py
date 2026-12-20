"""Add versioned custom bucket scenarios and calculated curve results.

Revision ID: 0005_custom_scenarios
Revises: 0004_raw_processed_curves
"""

from pathlib import Path

from alembic import op

revision = "0005_custom_scenarios"
down_revision = "0004_raw_processed_curves"
branch_labels = None
depends_on = None


def _execute_file(name: str) -> None:
    sql = (Path(__file__).resolve().parents[1] / "sql" / name).read_text(encoding="utf-8")
    for statement in sql.split("-- statement-break"):
        if statement.strip():
            op.execute(statement.strip())


def upgrade() -> None:
    _execute_file("0005_up.sql")


def downgrade() -> None:
    _execute_file("0005_down.sql")
