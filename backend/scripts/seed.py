from sqlalchemy import select

from app.core.config import settings
from app.core.security import hash_password
from app.db import SessionLocal
from app.models import AttendancePolicy, Organization, Role, RoleDefinition, Site, User


def main() -> None:
    password = settings.bootstrap_admin_password
    if not password or len(password) < 12 or password.lower().startswith("replace-"):
        raise RuntimeError(
            "Set BOOTSTRAP_ADMIN_PASSWORD to a non-placeholder value of at least 12 characters."
        )

    db = SessionLocal()
    try:
        for role, display_name in (
            (Role.ADMIN, "Administrator"),
            (Role.MANAGER, "Manager"),
            (Role.EMPLOYEE, "Employee"),
            (Role.STUDENT, "Student"),
        ):
            if db.get(RoleDefinition, role.value) is None:
                db.add(RoleDefinition(name=role.value, display_name=display_name))
        db.flush()
        organization = db.scalar(select(Organization).where(Organization.name == "FaceTrack Demo"))
        if organization is None:
            organization = Organization(name="FaceTrack Demo")
            db.add(organization)
            db.flush()
        admin = db.scalar(select(User).where(User.email == settings.bootstrap_admin_email.lower()))
        if admin is None:
            db.add(
                User(
                    organization_id=organization.id,
                    email=settings.bootstrap_admin_email.lower(),
                    full_name="Organization Admin",
                    password_hash=hash_password(password),
                    role=Role.ADMIN.value,
                )
            )
        if db.scalar(select(AttendancePolicy).where(AttendancePolicy.organization_id == organization.id)) is None:
            db.add(
                AttendancePolicy(
                    organization_id=organization.id,
                    face_distance_threshold=settings.face_distance_threshold,
                    max_gps_accuracy_meters=settings.max_gps_accuracy_meters,
                )
            )
        if db.scalar(select(Site).where(Site.organization_id == organization.id)) is None:
            db.add(
                Site(
                    organization_id=organization.id,
                    name="Main Campus",
                    latitude=37.4220,
                    longitude=-122.0841,
                    radius_meters=250,
                )
            )
        db.commit()
        print(f"Seeded {organization.name}; admin login: {settings.bootstrap_admin_email}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
