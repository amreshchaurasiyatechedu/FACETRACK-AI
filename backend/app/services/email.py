import smtplib
from email.message import EmailMessage

from app.core.config import settings


def send_password_reset_email(email: str, token: str) -> None:
    if not settings.smtp_host or not settings.smtp_from_email:
        raise RuntimeError("Password reset email delivery is not configured")
    message = EmailMessage()
    message["Subject"] = "Reset your FaceTrack AI password"
    message["From"] = settings.smtp_from_email
    message["To"] = email
    message.set_content(
        "A password reset was requested for your FaceTrack AI account.\n\n"
        f"Use this one-time link within 30 minutes:\n"
        f"{settings.frontend_base_url.rstrip('/')}/reset-password?token={token}\n\n"
        "If you did not request this, you can ignore this message."
    )
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as server:
        server.starttls()
        if settings.smtp_username:
            server.login(settings.smtp_username, settings.smtp_password or "")
        server.send_message(message)
