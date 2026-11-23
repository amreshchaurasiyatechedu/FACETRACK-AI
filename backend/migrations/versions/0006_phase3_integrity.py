"""Add mutable-row timestamps and directory/auth query indexes."""
from alembic import context, op
import sqlalchemy as sa

revision = "0006_phase3_integrity"
down_revision = "0005_retention_index"
branch_labels = None
depends_on = None


_UPDATED_AT_TABLES = (
    "organizations",
    "users",
    "departments",
    "registration_invites",
    "sites",
    "attendance_records",
    "attendance_correction_requests",
)


_CREATED_AT_BACKFILLS = {
    "departments": "CURRENT_TIMESTAMP",
    "sites": "CURRENT_TIMESTAMP",
    "attendance_records": "checked_in_at",
}


def _make_not_null(table_name: str, column_name: str, column_type: sa.types.TypeEngine) -> None:
    if context.get_context().dialect.name == "sqlite":
        with op.batch_alter_table(table_name) as batch:
            batch.alter_column(
                column_name,
                existing_type=column_type,
                nullable=False,
            )
    else:
        op.alter_column(
            table_name,
            column_name,
            existing_type=column_type,
            nullable=False,
        )


def _add_created_at(table_name: str, source: str) -> None:
    timestamp_type = sa.DateTime(timezone=True)
    op.add_column(table_name, sa.Column("created_at", timestamp_type, nullable=True))
    op.execute(
        sa.text(
            f"UPDATE {table_name} SET created_at = {source} WHERE created_at IS NULL"
        )
    )
    _make_not_null(table_name, "created_at", timestamp_type)


def _add_updated_at(table_name: str) -> None:
    timestamp_type = sa.DateTime(timezone=True)
    op.add_column(table_name, sa.Column("updated_at", timestamp_type, nullable=True))
    op.execute(sa.text(f"UPDATE {table_name} SET updated_at = created_at WHERE updated_at IS NULL"))
    _make_not_null(table_name, "updated_at", timestamp_type)


def upgrade() -> None:
    for table_name, source in _CREATED_AT_BACKFILLS.items():
        _add_created_at(table_name, source)
    for table_name in _UPDATED_AT_TABLES:
        _add_updated_at(table_name)

    op.create_index("ix_departments_manager_id", "departments", ["manager_id"])
    op.create_index(
        "ix_users_org_role_department",
        "users",
        ["organization_id", "role", "department_id"],
    )
    op.create_index("ix_users_org_active", "users", ["organization_id", "is_active"])
    op.create_index(
        "uq_auth_sessions_refresh_hash",
        "auth_sessions",
        ["refresh_token_hash"],
        unique=True,
    )
    op.create_index(
        "ix_auth_sessions_user_active_expiry",
        "auth_sessions",
        ["user_id", "revoked_at", "expires_at"],
    )
    op.create_index(
        "ix_login_events_rate_window",
        "login_events",
        ["event_type", "success", "created_at"],
    )
    op.create_index(
        "ix_registration_invites_org_email_expiry",
        "registration_invites",
        ["organization_id", "email", "expires_at", "used_at"],
    )
    op.create_index(
        "ix_attendance_records_org_work_date",
        "attendance_records",
        ["organization_id", "work_date"],
    )
    op.create_index(
        "ix_correction_org_status_created",
        "attendance_correction_requests",
        ["organization_id", "status", "created_at"],
    )
    with op.batch_alter_table("users") as batch:
        batch.create_check_constraint(
            "ck_users_role",
            "role IN ('admin', 'manager', 'employee', 'student')",
        )
        batch.create_check_constraint(
            "ck_users_role_identifier",
            "(role = 'employee' AND student_number IS NULL) OR "
            "(role = 'student' AND employee_number IS NULL) OR "
            "(role IN ('admin', 'manager') AND employee_number IS NULL AND student_number IS NULL)",
        )
    with op.batch_alter_table("registration_invites") as batch:
        batch.create_check_constraint(
            "ck_registration_invites_role",
            "role IN ('admin', 'manager', 'employee', 'student')",
        )
        batch.create_check_constraint(
            "ck_registration_invites_role_identifier",
            "(role = 'employee' AND student_number IS NULL) OR "
            "(role = 'student' AND employee_number IS NULL) OR "
            "(role IN ('admin', 'manager') AND employee_number IS NULL AND student_number IS NULL)",
        )
    with op.batch_alter_table("sites") as batch:
        batch.create_check_constraint("ck_sites_latitude", "latitude >= -90 AND latitude <= 90")
        batch.create_check_constraint("ck_sites_longitude", "longitude >= -180 AND longitude <= 180")
        batch.create_check_constraint("ck_sites_radius", "radius_meters > 0 AND radius_meters <= 5000")
    with op.batch_alter_table("attendance_policies") as batch:
        batch.create_check_constraint(
            "ck_policy_face_threshold",
            "face_distance_threshold > 0 AND face_distance_threshold <= 1",
        )
        batch.create_check_constraint("ck_policy_max_gps_accuracy", "max_gps_accuracy_meters > 0")
        batch.create_check_constraint("ck_policy_grace_period", "grace_period_minutes >= 0")
        batch.create_check_constraint(
            "ck_policy_minimum_working_hours",
            "minimum_working_hours > 0 AND minimum_working_hours <= 24",
        )
        batch.create_check_constraint(
            "ck_policy_schedule_order",
            "office_closing_time > office_start_time",
        )
    with op.batch_alter_table("attendance_correction_requests") as batch:
        batch.create_check_constraint(
            "ck_correction_status",
            "status IN ('pending', 'approved', 'rejected')",
        )


def downgrade() -> None:
    with op.batch_alter_table("attendance_correction_requests") as batch:
        batch.drop_constraint("ck_correction_status", type_="check")
    with op.batch_alter_table("attendance_policies") as batch:
        batch.drop_constraint("ck_policy_schedule_order", type_="check")
        batch.drop_constraint("ck_policy_minimum_working_hours", type_="check")
        batch.drop_constraint("ck_policy_grace_period", type_="check")
        batch.drop_constraint("ck_policy_max_gps_accuracy", type_="check")
        batch.drop_constraint("ck_policy_face_threshold", type_="check")
    with op.batch_alter_table("sites") as batch:
        batch.drop_constraint("ck_sites_radius", type_="check")
        batch.drop_constraint("ck_sites_longitude", type_="check")
        batch.drop_constraint("ck_sites_latitude", type_="check")
    with op.batch_alter_table("registration_invites") as batch:
        batch.drop_constraint("ck_registration_invites_role_identifier", type_="check")
        batch.drop_constraint("ck_registration_invites_role", type_="check")
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint("ck_users_role_identifier", type_="check")
        batch.drop_constraint("ck_users_role", type_="check")
    op.drop_index("ix_correction_org_status_created", table_name="attendance_correction_requests")
    op.drop_index("ix_attendance_records_org_work_date", table_name="attendance_records")
    op.drop_index("ix_registration_invites_org_email_expiry", table_name="registration_invites")
    op.drop_index("ix_login_events_rate_window", table_name="login_events")
    op.drop_index("ix_auth_sessions_user_active_expiry", table_name="auth_sessions")
    op.drop_index("uq_auth_sessions_refresh_hash", table_name="auth_sessions")
    op.drop_index("ix_users_org_active", table_name="users")
    op.drop_index("ix_users_org_role_department", table_name="users")
    op.drop_index("ix_departments_manager_id", table_name="departments")
    for table_name in reversed(_UPDATED_AT_TABLES):
        if context.get_context().dialect.name == "sqlite":
            with op.batch_alter_table(table_name) as batch:
                batch.drop_column("updated_at")
        else:
            op.drop_column(table_name, "updated_at")
    for table_name in reversed(tuple(_CREATED_AT_BACKFILLS)):
        if context.get_context().dialect.name == "sqlite":
            with op.batch_alter_table(table_name) as batch:
                batch.drop_column("created_at")
        else:
            op.drop_column(table_name, "created_at")
