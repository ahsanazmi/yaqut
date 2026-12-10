"""Transactional email delivery (SMTP, Resend or console) with a simple branded layout."""

import html
import smtplib
from email.message import EmailMessage

import httpx

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)

BRAND = "Qalam"


def render_email(title: str, paragraphs: list[str], cta: tuple[str, str] | None = None) -> tuple[str, str]:
    """Return (html, text). Paragraph strings are escaped; never pass raw user HTML."""
    body_html = "".join(f'<p style="margin:0 0 14px">{html.escape(p)}</p>' for p in paragraphs)
    button = ""
    if cta:
        label, url = cta
        button = (
            f'<p style="margin:24px 0"><a href="{html.escape(url, quote=True)}" '
            'style="background:#0f4c3a;color:#fbfaf7;padding:12px 22px;border-radius:999px;'
            f'text-decoration:none;display:inline-block">{html.escape(label)}</a></p>'
        )
    doc = f"""<!doctype html><html><body style="margin:0;background:#f5f2ec;font-family:Helvetica,Arial,sans-serif;color:#1f1a17">
<table width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:32px 12px">
<table width="560" cellpadding="0" cellspacing="0" style="background:#fbfaf7;border:1px solid #e4ddd1">
<tr><td style="padding:28px 32px;border-bottom:1px solid #e4ddd1;font-family:Georgia,serif;font-size:26px;letter-spacing:2px">{BRAND}</td></tr>
<tr><td style="padding:28px 32px;font-size:15px;line-height:1.6">
<h1 style="font-family:Georgia,serif;font-weight:normal;font-size:24px;margin:0 0 18px">{html.escape(title)}</h1>
{body_html}{button}
</td></tr>
<tr><td style="padding:18px 32px;border-top:1px solid #e4ddd1;font-size:12px;color:#6f655d">You are receiving this because of activity on your {BRAND} account.</td></tr>
</table></td></tr></table></body></html>"""
    text = "\n\n".join([title, *paragraphs] + ([f"{cta[0]}: {cta[1]}"] if cta else []))
    return doc, text


def send_email(to: str, subject: str, html_body: str, text_body: str) -> str | None:
    """Send synchronously (called from workers). Returns provider message id when available."""
    if settings.email_backend == "console" or settings.environment == "test":
        log.info("email_console", extra={"to": to, "subject": subject})
        return None
    if settings.email_backend == "resend":
        if not settings.resend_api_key:
            raise RuntimeError("RESEND_API_KEY is not configured")
        r = httpx.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {settings.resend_api_key.get_secret_value()}"},
            json={
                "from": settings.email_from,
                "to": [to],
                "subject": subject,
                "html": html_body,
                "text": text_body,
            },
            timeout=15,
        )
        r.raise_for_status()
        return r.json().get("id")
    msg = EmailMessage()
    msg["From"] = settings.email_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
        if settings.smtp_tls:
            smtp.starttls()
        if settings.smtp_user and settings.smtp_password:
            smtp.login(settings.smtp_user, settings.smtp_password.get_secret_value())
        smtp.send_message(msg)
    return None
