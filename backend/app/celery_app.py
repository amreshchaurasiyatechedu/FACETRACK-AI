from celery import Celery
from celery.schedules import crontab

from app.core.config import settings

celery_app = Celery("facetrack", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    beat_schedule={
        "purge-expired-data-daily": {
            "task": "facetrack.purge_expired_data",
            "schedule": crontab(hour=2, minute=0),
        },
    },
)


@celery_app.task(name="facetrack.health_check")
def health_check() -> str:
    return "ok"


@celery_app.task(name="facetrack.purge_expired_data")
def purge_expired_data() -> dict[str, int]:
    from app.db import SessionLocal
    from app.services.retention import purge_expired_records

    with SessionLocal() as db:
        counts = purge_expired_records(db)
        db.commit()
        return counts
