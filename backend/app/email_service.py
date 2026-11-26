"""SMTP email delivery for password reset verification via Mailpit locally."""

import logging
import smtplib
from email.message import EmailMessage

from app.config import get_settings

logger = logging.getLogger(__name__)


def send_password_reset_email(recipient_email: str, reset_url: str, expires_minutes: int) -> bool:
    """Send a password reset email via configured SMTP server (Mailpit in local dev)."""
    settings = get_settings()
    msg = EmailMessage()
    msg["Subject"] = "Ledgerline — Password Reset Request"
    msg["From"] = settings.smtp_from_email
    msg["To"] = recipient_email
    msg.set_content(
        (
            "Hello,\n\n"
            "A password reset was requested for your Ledgerline workspace account.\n"
            f"Use this single-use link within {expires_minutes} minutes to choose a new password:\n\n"
            f"{reset_url}\n\n"
            "If you did not request this reset, you can safely ignore this email.\n"
        )
    )

    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
            if settings.smtp_use_tls:
                smtp.starttls()
            if settings.smtp_username and settings.smtp_password:
                smtp.login(settings.smtp_username, settings.smtp_password)
            smtp.send_message(msg)
        logger.info("Sent password reset email to %s via %s:%s", recipient_email, settings.smtp_host, settings.smtp_port)
        return True
    except Exception as exc:
        logger.warning("Failed to deliver password reset email: %s", exc.__class__.__name__)
        return False
