"""Add auditable manual attendance exception requests."""
from alembic import op
import sqlalchemy as sa

revision = "0009_manual_attendance_exceptions"
down_revision = "0008_student_onboarding"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("attendance_correction_requests") as batch:
        batch.alter_column(
            "attendance_id",
            existing_type=sa.Integer(),
            nullable=True,
        )
        batch.add_column(
            sa.Column(
                "request_type",
                sa.String(length=24),
                nullable=False,
                server_default="correction",
            )
        )
        batch.add_column(sa.Column("requested_work_date", sa.Date(), nullable=True))
        batch.add_column(sa.Column("requested_site_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_correction_requested_site",
            "sites",
            ["requested_site_id"],
            ["id"],
        )
        batch.create_check_constraint(
            "ck_correction_request_type",
            "request_type IN ('correction', 'manual_exception')",
        )
        batch.create_check_constraint(
            "ck_correction_request_shape",
            "(request_type = 'correction' AND attendance_id IS NOT NULL) OR "
            "(request_type = 'manual_exception' AND requested_work_date IS NOT NULL "
            "AND requested_site_id IS NOT NULL AND requested_check_in IS NOT NULL)",
        )
    op.create_index(
        "ix_manual_exception_user_date_status",
        "attendance_correction_requests",
        ["user_id", "request_type", "requested_work_date", "status"],
    )
    with op.batch_alter_table("attendance_records") as batch:
        batch.add_column(
            sa.Column(
                "record_source",
                sa.String(length=24),
                nullable=False,
                server_default="standard",
            )
        )
        batch.create_check_constraint(
            "ck_attendance_record_source",
            "record_source IN ('standard', 'manual_exception')",
        )


def downgrade() -> None:
    connection = op.get_bind()
    manual_requests = connection.execute(
        sa.text(
            "SELECT COUNT(*) FROM attendance_correction_requests "
            "WHERE request_type = 'manual_exception'"
        )
    ).scalar_one()
    manual_records = connection.execute(
        sa.text(
            "SELECT COUNT(*) FROM attendance_records "
            "WHERE record_source = 'manual_exception'"
        )
    ).scalar_one()
    if manual_requests or manual_records:
        raise RuntimeError(
            "Cannot downgrade while manual attendance exception requests or records exist."
        )

    op.drop_index(
        "ix_manual_exception_user_date_status",
        table_name="attendance_correction_requests",
    )
    with op.batch_alter_table("attendance_correction_requests") as batch:
        batch.drop_constraint("ck_correction_request_shape", type_="check")
        batch.drop_constraint("ck_correction_request_type", type_="check")
        batch.drop_constraint("fk_correction_requested_site", type_="foreignkey")
        batch.drop_column("requested_site_id")
        batch.drop_column("requested_work_date")
        batch.drop_column("request_type")
        batch.alter_column(
            "attendance_id",
            existing_type=sa.Integer(),
            nullable=False,
        )
    with op.batch_alter_table("attendance_records") as batch:
        batch.drop_constraint("ck_attendance_record_source", type_="check")
        batch.drop_column("record_source")
