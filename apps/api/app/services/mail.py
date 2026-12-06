"""메일 어댑터: MAIL_PROVIDER=console(개발: 로그에 링크) | smtp. 수신 주소는 로그에 해시로만."""

import asyncio
import hashlib
import logging
import smtplib
from email.message import EmailMessage

from app.settings import get_settings

log = logging.getLogger("alss.mail")


def _h(addr: str) -> str:
    return hashlib.sha256(addr.lower().encode()).hexdigest()[:12]


async def send(to: str, subject: str, body: str, link: str | None = None) -> None:
    s = get_settings()
    if s.MAIL_PROVIDER == "smtp":

        def run() -> None:
            msg = EmailMessage()
            msg["From"], msg["To"], msg["Subject"] = s.SMTP_FROM, to, subject
            msg.set_content(body)
            with smtplib.SMTP(s.SMTP_HOST, s.SMTP_PORT, timeout=10) as smtp:
                smtp.starttls()
                if s.SMTP_USER:
                    smtp.login(s.SMTP_USER, s.SMTP_PASSWORD)
                smtp.send_message(msg)

        await asyncio.to_thread(run)
        log.info('{"event": "mail", "provider": "smtp", "to": "%s"}', _h(to))
        return
    # console: 개발용 — 링크만 남긴다
    log.info(
        '{"event": "mail", "provider": "console", "to": "%s", "subject": "%s", "link": "%s"}',
        _h(to),
        subject,
        link or "",
    )
