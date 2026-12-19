"""Email the daily PDF summary.

Needs three environment variables (GitHub repository secrets):
  SMTP_USER        the Gmail address that sends the email
  SMTP_PASSWORD    a Gmail *app password* (not the normal password)
  REPORT_EMAIL_TO  where to send it (comma-separated for several people)
Without them, emailing is skipped.
"""

from __future__ import annotations

import logging
import os
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path

log = logging.getLogger(__name__)


def configured() -> bool:
    return all(os.getenv(k) for k in ("SMTP_USER", "SMTP_PASSWORD", "REPORT_EMAIL_TO"))


def build_message(subject: str, body: str, pdf_path: Path, sender: str, to: str) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to
    msg.set_content(body)
    msg.add_attachment(pdf_path.read_bytes(), maintype="application", subtype="pdf", filename=pdf_path.name)
    return msg


def send(subject: str, body: str, pdf_path: Path, host: str = "smtp.gmail.com", port: int = 465) -> bool:
    if not configured():
        log.info("Email not configured (SMTP_USER / SMTP_PASSWORD / REPORT_EMAIL_TO); skipping.")
        return False
    user, password, to = os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"], os.environ["REPORT_EMAIL_TO"]
    msg = build_message(subject, body, pdf_path, user, to)
    try:
        with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=60) as s:
            s.login(user, password)
            s.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        log.error("Sending the email failed: %s", exc)
        return False
    log.info("Emailed %s to %s", pdf_path.name, to)
    return True


def summary_text(payload: dict) -> str:
    lines = [f"Your demand report for {payload['date']} is attached.", "", "Top 10 today:"]
    for i, t in enumerate(payload.get("top", [])[:10], 1):
        vol = t.get("total_monthly_searches")
        vol_txt = f", ~{vol:,} searches/month" if vol else ""
        lines.append(f"{i}. {t['topic']} (score {t['score']:.0f}{vol_txt})")
    found = payload.get("new_problems", [])[:5]
    if found:
        lines += ["", "New problems found:"] + [f"- {t['topic']}" for t in found]
    lines += ["", "Pick the topics you want validated and tell Claude in your PDF Sales project."]
    return "\n".join(lines)
