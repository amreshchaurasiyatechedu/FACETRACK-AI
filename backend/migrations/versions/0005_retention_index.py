"""Index attendance timestamps for retention cleanup."""
from alembic import op

revision = "0005_retention_index"
down_revision = "0004_directory_sites"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_attendance_records_checked_in_at",
        "attendance_records",
        ["checked_in_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_attendance_records_checked_in_at", table_name="attendance_records")
