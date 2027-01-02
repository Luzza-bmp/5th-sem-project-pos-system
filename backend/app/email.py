"""SMTP email delivery helpers with console fallback for local development."""

import logging
import smtplib
from email.message import EmailMessage

from fastapi import HTTPException, status

from app.config import get_settings

logger = logging.getLogger("pasaley.email")


def send_email(to_email: str, subject: str, body: str) -> None:
    """Send an email via SMTP, or log it to console when SMTP_HOST is unset."""
    settings = get_settings()
    if not settings.smtp_host:
        logger.warning(
            "[DEV EMAIL] SMTP_HOST not configured. To=%s | Subject=%s | Body=%s",
            to_email,
            subject,
            body,
        )
        return

    msg = EmailMessage()
    msg["From"] = settings.smtp_from_email
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)

    try:
        if settings.smtp_port == 465:
            with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=15) as server:
                if settings.smtp_user and settings.smtp_password:
                    server.login(settings.smtp_user, settings.smtp_password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as server:
                if settings.smtp_use_tls:
                    server.starttls()
                if settings.smtp_user and settings.smtp_password:
                    server.login(settings.smtp_user, settings.smtp_password)
                server.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        logger.exception("SMTP delivery failed for %s", to_email)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to send verification email. Please check SMTP configuration.",
        ) from exc


def send_verification_email(to_email: str, otp: str) -> None:
    """Deliver account email verification OTP."""
    settings = get_settings()
    send_email(
        to_email=to_email,
        subject="Verify your Pasaley account",
        body=(
            "Welcome to Pasaley!\n\n"
            f"Use this 6-digit verification OTP: {otp}\n\n"
            f"This token expires in {settings.email_verify_expire_minutes} minutes."
        ),
    )


def send_password_reset_email(to_email: str, token: str) -> None:
    """Deliver password reset token."""
    settings = get_settings()
    send_email(
        to_email=to_email,
        subject="Reset your Pasaley password",
        body=(
            "We received a request to reset your password.\n\n"
            f"Use this reset token in POST {settings.api_prefix}/auth/reset-password: {token}\n\n"
            f"This token expires in {settings.password_reset_expire_minutes} minutes. "
            "If you did not request this, you can ignore this email."
        ),
    )
