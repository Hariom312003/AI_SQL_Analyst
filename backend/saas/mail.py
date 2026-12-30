"""Outgoing email over SMTP."""
from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage

from loguru import logger

from backend.saas.config import get_settings


def enabled() -> bool:
    settings = get_settings()
    return bool(settings.smtp_host and settings.public_url)


def reset_link(token: str) -> str:
    # The token sits in the fragment, which browsers never send to servers or proxies.
    return f"{get_settings().public_url.rstrip('/')}/reset#{token}"


def send(to: str, subject: str, body: str) -> None:
    """Failures are logged, not raised: the caller's reply must not reveal them."""
    s = get_settings()
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = s.smtp_from or s.smtp_user, to, subject
    message.set_content(body)
    try:
        context = ssl.create_default_context()
        if s.smtp_port == 465:
            server: smtplib.SMTP = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=15, context=context)
        else:
            server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15)
        with server:
            if s.smtp_port != 465 and s.smtp_starttls:
                server.starttls(context=context)
            if s.smtp_user:
                server.login(s.smtp_user, s.smtp_password)
            server.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        logger.error("Could not send email: {}", type(exc).__name__)
