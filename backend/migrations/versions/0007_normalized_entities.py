"""Normalize roles, face profiles, geofences and supporting records."""
from alembic import context, op
import sqlalchemy as sa

revision = "0007_normalized_entities"
down_revision = "0006_phase3_integrity"
branch_labels = None
depends_on = None


_ROLE_NAMES = ("admin", "manager", "employee", "student")
_ROLE_LABELS = {
    "admin": "Administrator",
    "manager": "Manager",
    "employee": "Employee",
    "student": "Student",
}


def _insert_roles() -> None:
    roles = sa.table(
        "roles",
        sa.column("name", sa.String(20)),
        sa.column("display_name", sa.String(40)),
    )
    op.bulk_insert(
        roles,
        [{"name": role, "display_name": _ROLE_LABELS[role]} for role in _ROLE_NAMES],
    )


def _add_site_coordinates() -> None:
    with op.batch_alter_table("sites") as batch:
        batch.add_column(sa.Column("latitude", sa.Float(), nullable=True))
        batch.add_column(sa.Column("longitude", sa.Float(), nullable=True))
        batch.add_column(sa.Column("radius_meters", sa.Float(), nullable=True))
    op.execute(
        sa.text(
            "UPDATE sites SET latitude = (SELECT latitude FROM geofences "
            "WHERE geofences.site_id = sites.id), "
            "longitude = (SELECT longitude FROM geofences "
            "WHERE geofences.site_id = sites.id), "
            "radius_meters = (SELECT radius_meters FROM geofences "
            "WHERE geofences.site_id = sites.id)"
        )
    )
    if context.get_context().dialect.name == "sqlite":
        with op.batch_alter_table("sites") as batch:
            batch.alter_column("latitude", existing_type=sa.Float(), nullable=False)
            batch.alter_column("longitude", existing_type=sa.Float(), nullable=False)
            batch.alter_column("radius_meters", existing_type=sa.Float(), nullable=False)
    else:
        op.alter_column("sites", "latitude", existing_type=sa.Float(), nullable=False)
        op.alter_column("sites", "longitude", existing_type=sa.Float(), nullable=False)
        op.alter_column("sites", "radius_meters", existing_type=sa.Float(), nullable=False)


def upgrade() -> None:
    op.create_table(
        "roles",
        sa.Column("name", sa.String(length=20), nullable=False),
        sa.Column("display_name", sa.String(length=40), nullable=False),
        sa.PrimaryKeyConstraint("name"),
        sa.UniqueConstraint("display_name"),
    )
    _insert_roles()

    op.create_table(
        "face_profiles",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("encrypted_embedding", sa.LargeBinary(), nullable=False),
        sa.Column("consent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.execute(
        sa.text(
            "INSERT INTO face_profiles "
            "(user_id, encrypted_embedding, consent_at, created_at, updated_at) "
            "SELECT id, face_embedding, face_consent_at, created_at, updated_at "
            "FROM users WHERE face_embedding IS NOT NULL AND face_consent_at IS NOT NULL"
        )
    )

    op.create_table(
        "geofences",
        sa.Column("site_id", sa.Integer(), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("radius_meters", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("latitude >= -90 AND latitude <= 90", name="ck_geofences_latitude"),
        sa.CheckConstraint("longitude >= -180 AND longitude <= 180", name="ck_geofences_longitude"),
        sa.CheckConstraint("radius_meters > 0 AND radius_meters <= 5000", name="ck_geofences_radius"),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"]),
        sa.PrimaryKeyConstraint("site_id"),
    )
    op.execute(
        sa.text(
            "INSERT INTO geofences "
            "(site_id, latitude, longitude, radius_meters, created_at, updated_at) "
            "SELECT id, latitude, longitude, radius_meters, created_at, updated_at FROM sites"
        )
    )

    op.create_table(
        "location_verifications",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("attendance_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("site_id", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("accuracy_meters", sa.Float(), nullable=True),
        sa.Column("distance_meters", sa.Float(), nullable=True),
        sa.Column("verified", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "action IN ('check_in', 'check_out')",
            name="ck_location_verifications_action",
        ),
        sa.CheckConstraint(
            "latitude IS NULL OR (latitude >= -90 AND latitude <= 90)",
            name="ck_location_verifications_latitude",
        ),
        sa.CheckConstraint(
            "longitude IS NULL OR (longitude >= -180 AND longitude <= 180)",
            name="ck_location_verifications_longitude",
        ),
        sa.CheckConstraint(
            "accuracy_meters IS NULL OR accuracy_meters > 0",
            name="ck_location_verifications_accuracy",
        ),
        sa.CheckConstraint(
            "distance_meters IS NULL OR distance_meters >= 0",
            name="ck_location_verifications_distance",
        ),
        sa.CheckConstraint(
            "verified = 0 OR (latitude IS NOT NULL AND longitude IS NOT NULL "
            "AND accuracy_meters IS NOT NULL AND distance_meters IS NOT NULL)",
            name="ck_location_verifications_verified_data",
        ),
        sa.ForeignKeyConstraint(["attendance_id"], ["attendance_records.id"]),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "attendance_id",
            "action",
            name="uq_location_verification_attendance_action",
        ),
    )
    op.create_index("ix_location_verifications_attendance_id", "location_verifications", ["attendance_id"])
    op.create_index("ix_location_verifications_user_id", "location_verifications", ["user_id"])
    op.create_index("ix_location_verifications_site_id", "location_verifications", ["site_id"])
    op.create_index("ix_location_verifications_created_at", "location_verifications", ["created_at"])
    op.execute(
        sa.text(
            "INSERT INTO location_verifications "
            "(attendance_id, user_id, site_id, action, latitude, longitude, accuracy_meters, "
            "distance_meters, verified, created_at) "
            "SELECT id, user_id, site_id, 'check_in', latitude, longitude, gps_accuracy_meters, "
            "check_in_distance_meters, "
            "CASE WHEN location_verified = 1 AND latitude IS NOT NULL AND longitude IS NOT NULL "
            "AND gps_accuracy_meters > 0 AND check_in_distance_meters >= 0 THEN 1 ELSE 0 END, "
            "checked_in_at FROM attendance_records"
        )
    )
    op.execute(
        sa.text(
            "INSERT INTO location_verifications "
            "(attendance_id, user_id, site_id, action, latitude, longitude, accuracy_meters, "
            "distance_meters, verified, created_at) "
            "SELECT id, user_id, site_id, 'check_out', check_out_latitude, check_out_longitude, "
            "check_out_gps_accuracy_meters, check_out_distance_meters, "
            "CASE WHEN check_out_location_verified = 1 AND check_out_latitude IS NOT NULL "
            "AND check_out_longitude IS NOT NULL AND check_out_gps_accuracy_meters > 0 "
            "AND check_out_distance_meters >= 0 THEN 1 ELSE 0 END, checked_out_at "
            "FROM attendance_records WHERE checked_out_at IS NOT NULL"
        )
    )

    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("notification_type", sa.String(length=40), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_notifications_user_id", "notifications", ["user_id"])
    op.create_index("ix_notifications_created_at", "notifications", ["created_at"])
    op.create_index(
        "ix_notifications_user_read_created",
        "notifications",
        ["user_id", "read_at", "created_at"],
    )

    op.create_table(
        "devices",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("device_identifier_hash", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "device_identifier_hash", name="uq_devices_user_identifier_hash"),
    )
    op.create_index("ix_devices_user_id", "devices", ["user_id"])
    op.create_index("ix_devices_user_revoked", "devices", ["user_id", "revoked_at"])

    with op.batch_alter_table("users") as batch:
        batch.create_foreign_key("fk_users_role_roles", "roles", ["role"], ["name"])
        batch.drop_column("face_embedding")
        batch.drop_column("face_consent_at")
    with op.batch_alter_table("registration_invites") as batch:
        batch.create_foreign_key(
            "fk_registration_invites_role_roles",
            "roles",
            ["role"],
            ["name"],
        )
    with op.batch_alter_table("sites") as batch:
        batch.drop_constraint("ck_sites_radius", type_="check")
        batch.drop_constraint("ck_sites_longitude", type_="check")
        batch.drop_constraint("ck_sites_latitude", type_="check")
        batch.drop_column("radius_meters")
        batch.drop_column("longitude")
        batch.drop_column("latitude")


def downgrade() -> None:
    _add_site_coordinates()
    with op.batch_alter_table("sites") as batch:
        batch.create_check_constraint("ck_sites_latitude", "latitude >= -90 AND latitude <= 90")
        batch.create_check_constraint("ck_sites_longitude", "longitude >= -180 AND longitude <= 180")
        batch.create_check_constraint("ck_sites_radius", "radius_meters > 0 AND radius_meters <= 5000")

    with op.batch_alter_table("users") as batch:
        batch.drop_constraint("fk_users_role_roles", type_="foreignkey")
        batch.add_column(sa.Column("face_embedding", sa.LargeBinary(), nullable=True))
        batch.add_column(sa.Column("face_consent_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(
        sa.text(
            "UPDATE users SET face_embedding = (SELECT encrypted_embedding FROM face_profiles "
            "WHERE face_profiles.user_id = users.id), "
            "face_consent_at = (SELECT consent_at FROM face_profiles "
            "WHERE face_profiles.user_id = users.id)"
        )
    )
    with op.batch_alter_table("registration_invites") as batch:
        batch.drop_constraint("fk_registration_invites_role_roles", type_="foreignkey")

    op.drop_index("ix_devices_user_revoked", table_name="devices")
    op.drop_index("ix_devices_user_id", table_name="devices")
    op.drop_table("devices")
    op.drop_index("ix_notifications_user_read_created", table_name="notifications")
    op.drop_index("ix_notifications_created_at", table_name="notifications")
    op.drop_index("ix_notifications_user_id", table_name="notifications")
    op.drop_table("notifications")
    op.drop_index("ix_location_verifications_created_at", table_name="location_verifications")
    op.drop_index("ix_location_verifications_site_id", table_name="location_verifications")
    op.drop_index("ix_location_verifications_user_id", table_name="location_verifications")
    op.drop_index("ix_location_verifications_attendance_id", table_name="location_verifications")
    op.drop_table("location_verifications")
    op.drop_table("geofences")
    op.drop_table("face_profiles")
    op.drop_table("roles")
