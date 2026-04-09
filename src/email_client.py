"""
email_client.py — Email sending stub for Virtual TPM.

NOT used in the MVP. Wired here for post-MVP activation.
All functions are stubs that log a warning and return without sending.

Post-MVP: fill in SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS, RECIPIENT_EMAIL
in .env and remove the stub guards.
"""

import logging
import os

logger = logging.getLogger(__name__)

_MVP_STUB = True  # Set to False post-MVP to activate sending


def send_morning_brief(brief_text: str) -> None:
    """
    Send the morning brief to RECIPIENT_EMAIL.

    Stub in MVP — logs and returns without sending.

    Args:
        brief_text: Rendered plain-text or HTML body of the morning brief.
    """
    if _MVP_STUB:
        logger.info("email_client.send_morning_brief: stub — not sending (MVP)")
        return

    _send(
        subject="Virtual TPM — Morning Brief",
        body=brief_text,
    )


def send_evening_brief(brief_text: str) -> None:
    """
    Send the evening brief to RECIPIENT_EMAIL.

    Stub in MVP — logs and returns without sending.

    Args:
        brief_text: Rendered plain-text or HTML body of the evening brief.
    """
    if _MVP_STUB:
        logger.info("email_client.send_evening_brief: stub — not sending (MVP)")
        return

    _send(
        subject="Virtual TPM — Evening Brief",
        body=brief_text,
    )


def send_nudge(topic: str, person: str, blocks: str | None = None) -> None:
    """
    Send a conversation nudge reminder to RECIPIENT_EMAIL.

    Stub in MVP — logs and returns without sending.

    Args:
        topic:  The conversation topic to nudge about.
        person: Who the conversation is with.
        blocks: What this conversation is blocking, if anything.
    """
    if _MVP_STUB:
        logger.info("email_client.send_nudge: stub — not sending (MVP)")
        return

    body = f"Nudge needed: {topic} (with {person})"
    if blocks:
        body += f"\nBlocking: {blocks}"
    _send(subject=f"Virtual TPM — Nudge: {topic}", body=body)


def _send(subject: str, body: str) -> None:
    """
    Internal SMTP send helper.

    Not called in the MVP (all callers are guarded by _MVP_STUB).
    Post-MVP: sends via SMTP using credentials from environment.
    """
    import smtplib
    from email.mime.text import MIMEText

    host = os.getenv("SMTP_HOST", "smtp.gmail.com")
    port = int(os.getenv("SMTP_PORT", "587"))
    user = os.getenv("SMTP_USER")
    password = os.getenv("SMTP_PASS")
    recipient = os.getenv("RECIPIENT_EMAIL")

    if not all([user, password, recipient]):
        logger.error("email_client: SMTP credentials or recipient not configured")
        return

    msg = MIMEText(body)
    msg["Subject"] = subject
    msg["From"] = user
    msg["To"] = recipient

    try:
        with smtplib.SMTP(host, port) as smtp:
            smtp.starttls()
            smtp.login(user, password)
            smtp.sendmail(user, [recipient], msg.as_string())
        logger.info("email_client: sent '%s' to %s", subject, recipient)
    except Exception as exc:
        logger.error("email_client: failed to send '%s': %s", subject, exc)
