"""Add revocation and listing support for registration invitations."""
from alembic import op
import sqlalchemy as sa

revision = "0010_invitation_management"
down_revision = "0009_manual_attendance_exceptions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("registration_invites") as batch:
        batch.add_column(sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        "ix_registration_invites_org_created",
        "registration_invites",
        ["organization_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_registration_invites_org_created",
        table_name="registration_invites",
    )
    with op.batch_alter_table("registration_invites") as batch:
        batch.drop_column("revoked_at")
