"""Add directory identifiers and site department assignments."""
from alembic import op
import sqlalchemy as sa

revision = "0004_directory_sites"
down_revision = "0003_attendance_policy"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("employee_number", sa.String(length=64), nullable=True))
    op.add_column("users", sa.Column("student_number", sa.String(length=64), nullable=True))
    op.create_index(
        "uq_user_org_employee_number",
        "users",
        ["organization_id", "employee_number"],
        unique=True,
    )
    op.create_index(
        "uq_user_org_student_number",
        "users",
        ["organization_id", "student_number"],
        unique=True,
    )
    op.add_column("registration_invites", sa.Column("employee_number", sa.String(length=64), nullable=True))
    op.add_column("registration_invites", sa.Column("student_number", sa.String(length=64), nullable=True))
    op.create_table(
        "site_department_assignments",
        sa.Column("site_id", sa.Integer(), sa.ForeignKey("sites.id"), primary_key=True),
        sa.Column("department_id", sa.Integer(), sa.ForeignKey("departments.id"), primary_key=True),
    )


def downgrade() -> None:
    op.drop_table("site_department_assignments")
    op.drop_column("registration_invites", "student_number")
    op.drop_column("registration_invites", "employee_number")
    op.drop_index("uq_user_org_student_number", table_name="users")
    op.drop_index("uq_user_org_employee_number", table_name="users")
    op.drop_column("users", "student_number")
    op.drop_column("users", "employee_number")
