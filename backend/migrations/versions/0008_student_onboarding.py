"""Add student profiles and approval requests."""
from alembic import op
import sqlalchemy as sa

revision = "0008_student_onboarding"
down_revision = "0007_normalized_entities"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "student_profiles",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("phone_number", sa.String(length=32), nullable=True),
        sa.Column("course", sa.String(length=120), nullable=True),
        sa.Column("class_division", sa.String(length=80), nullable=True),
        sa.Column("academic_year", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_table(
        "student_registration_requests",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewer_id", sa.Integer(), nullable=True),
        sa.Column("review_reason", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="ck_student_registration_status",
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"]),
        sa.ForeignKeyConstraint(["reviewer_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", name="uq_student_registration_user"),
    )
    op.create_index(
        "ix_student_registration_org_status_submitted",
        "student_registration_requests",
        ["organization_id", "status", "submitted_at"],
    )
    op.create_index(
        "ix_student_registration_requests_organization_id",
        "student_registration_requests",
        ["organization_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_student_registration_requests_organization_id",
        table_name="student_registration_requests",
    )
    op.drop_index(
        "ix_student_registration_org_status_submitted",
        table_name="student_registration_requests",
    )
    op.drop_table("student_registration_requests")
    op.drop_table("student_profiles")
