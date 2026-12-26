import logging
import smtplib
from email.message import EmailMessage

from fastapi import HTTPException, status

from app.config import settings

logger = logging.getLogger("pasaley.email")


def send_email(to_email: str, subject: str, body: str) -> None:
    """Send an email via SMTP when configured, or print it to the terminal."""
    if not (settings.SMTP_HOST and settings.SMTP_USER and settings.SMTP_PASSWORD):
        print(
            f"\n========== EMAIL (DEV TERMINAL) ==========\n"
            f"To: {to_email}\n"
            f"Subject: {subject}\n"
            f"{body}\n"
            f"==========================================\n",
            flush=True,
        )
        return

    msg = EmailMessage()
    msg["From"] = settings.SMTP_FROM_EMAIL or settings.SMTP_USER
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)

    try:
        if settings.SMTP_PORT == 465:
            with smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as server:
                server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
                server.send_message(msg)
        else:
            with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as server:
                if settings.SMTP_USE_TLS:
                    server.starttls()
                server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
                server.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        logger.exception("SMTP delivery failed for %s", to_email)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to send verification email. Please check SMTP configuration.",
        ) from exc


def send_verification_email(to_email: str, otp: str) -> None:
    send_email(
        to_email=to_email,
        subject="Your Pasaley verification OTP",
        body=(
            f"Welcome to Pasaley!\n\n"
            f"Your 6-digit verification OTP is: {otp}\n\n"
            f"This code expires in {settings.EMAIL_VERIFY_EXPIRE_MINUTES} minutes."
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
