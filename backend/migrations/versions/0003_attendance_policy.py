"""Attendance schedules, timezone, holidays, and location results."""
from alembic import op
import sqlalchemy as sa

revision = "0003_attendance_policy"
down_revision = "0002_auth_liveness"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("attendance_policies") as batch:
        batch.add_column(sa.Column("timezone", sa.String(64), nullable=False, server_default="UTC"))
        batch.add_column(
            sa.Column("office_start_time", sa.Time(), nullable=False, server_default=sa.text("'09:00:00'"))
        )
        batch.add_column(
            sa.Column("office_closing_time", sa.Time(), nullable=False, server_default=sa.text("'17:00:00'"))
        )
        batch.add_column(sa.Column("grace_period_minutes", sa.Integer(), nullable=False, server_default="10"))
        batch.add_column(
            sa.Column("minimum_working_hours", sa.Float(), nullable=False, server_default="8")
        )

    with op.batch_alter_table("attendance_records") as batch:
        batch.add_column(sa.Column("check_in_distance_meters", sa.Float(), nullable=True))
        batch.add_column(sa.Column("check_out_latitude", sa.Float(), nullable=True))
        batch.add_column(sa.Column("check_out_longitude", sa.Float(), nullable=True))
        batch.add_column(sa.Column("check_out_gps_accuracy_meters", sa.Float(), nullable=True))
        batch.add_column(sa.Column("check_out_distance_meters", sa.Float(), nullable=True))
        batch.add_column(
            sa.Column("check_out_location_verified", sa.Boolean(), nullable=False, server_default=sa.false())
        )

    op.create_table(
        "attendance_holidays",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("holiday_date", sa.Date(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.UniqueConstraint("organization_id", "holiday_date", name="uq_attendance_holiday_org_date"),
    )
    op.create_index("ix_attendance_holidays_organization_id", "attendance_holidays", ["organization_id"])


def downgrade() -> None:
    op.drop_index("ix_attendance_holidays_organization_id", table_name="attendance_holidays")
    op.drop_table("attendance_holidays")
    with op.batch_alter_table("attendance_records") as batch:
        batch.drop_column("check_out_location_verified")
        batch.drop_column("check_out_distance_meters")
        batch.drop_column("check_out_gps_accuracy_meters")
        batch.drop_column("check_out_longitude")
        batch.drop_column("check_out_latitude")
        batch.drop_column("check_in_distance_meters")
    with op.batch_alter_table("attendance_policies") as batch:
        batch.drop_column("minimum_working_hours")
        batch.drop_column("grace_period_minutes")
        batch.drop_column("office_closing_time")
        batch.drop_column("office_start_time")
        batch.drop_column("timezone")
