import logging
import smtplib
from email.message import EmailMessage

from app.config import settings

logger = logging.getLogger("pasaley.email")


def send_email(to_email: str, subject: str, body: str) -> None:
    """Send an email via SMTP, or log it to console when SMTP_HOST is unset."""
    if not settings.SMTP_HOST:
        logger.warning(
            "[DEV EMAIL] SMTP_HOST not configured. To=%s | Subject=%s | Body=%s",
            to_email,
            subject,
            body,
        )
        return

    msg = EmailMessage()
    msg["From"] = settings.SMTP_FROM_EMAIL
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)

    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as server:
        if settings.SMTP_USE_TLS:
            server.starttls()
        if settings.SMTP_USER and settings.SMTP_PASSWORD:
            server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        server.send_message(msg)


def send_verification_email(to_email: str, token: str) -> None:
    verify_url = f"{settings.APP_BASE_URL}/auth/verify-email?token={token}"
    send_email(
        to_email=to_email,
        subject="Verify your Pasaley account",
        body=(
            f"Welcome to Pasaley!\n\n"
            f"Use this verification token: {token}\n"
            f"Or verify via: {verify_url}\n\n"
            f"This token expires in {settings.EMAIL_VERIFY_EXPIRE_MINUTES} minutes."
        ),
    )


def send_password_reset_email(to_email: str, token: str) -> None:
    send_email(
        to_email=to_email,
        subject="Reset your Pasaley password",
        body=(
            f"We received a request to reset your password.\n\n"
            f"Use this reset token in POST /auth/reset-password: {token}\n\n"
            f"This token expires in {settings.PASSWORD_RESET_EXPIRE_MINUTES} minutes. "
            f"If you did not request this, you can ignore this email."
        ),
    )
