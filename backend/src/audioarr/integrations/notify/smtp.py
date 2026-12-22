"""E-mail over SMTP, with the standard library in a worker thread.

Port 587 with STARTTLS, port 465 with TLS from the start, or without encryption for a mail
server in the own network. Certificates are checked against the system's CA store.
"""

import asyncio
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from audioarr.integrations.base import (
    ConnectionTestResult,
    IntegrationAuthError,
    IntegrationError,
    IntegrationResponseError,
    IntegrationUnavailableError,
)
from audioarr.integrations.notify.base import Mailer, Notification
from audioarr.logging import register_secret

TIMEOUT_SECONDS = 30.0
_SYSTEM = "E-mail"


class SmtpMailer:
    """Implements ``Mailer``. Opens one connection per mail; there are few of them."""

    def __init__(
        self,
        host: str,
        port: int,
        *,
        security: str,
        sender: str,
        username: str = "",
        password: str | None = None,
        timeout: float = TIMEOUT_SECONDS,
    ) -> None:
        if password:
            register_secret(password)
        self.host = host
        self.port = port
        self.security = security
        self.sender = sender
        self._username = username
        self._password = password
        self._timeout = timeout

    async def send_mail(self, to: list[str], subject: str, body: str) -> None:
        message = EmailMessage()
        message["From"] = self.sender
        message["To"] = ", ".join(to)
        message["Subject"] = subject
        message["Date"] = formatdate(localtime=False)
        message["Message-ID"] = make_msgid(domain=self.sender.rpartition("@")[2] or None)
        message.set_content(body)
        await asyncio.to_thread(self._deliver, message)

    async def test(self) -> ConnectionTestResult:
        """Connect and log in, without sending anything."""
        try:
            await asyncio.to_thread(self._deliver, None)
        except IntegrationError as exc:
            return ConnectionTestResult(ok=False, message=str(exc))
        return ConnectionTestResult(
            ok=True, message=f"{_SYSTEM}: {self.host} nimmt die Anmeldung an"
        )

    def _deliver(self, message: EmailMessage | None) -> None:
        context = ssl.create_default_context()
        try:
            smtp: smtplib.SMTP
            if self.security == "tls":
                smtp = smtplib.SMTP_SSL(
                    self.host, self.port, timeout=self._timeout, context=context
                )
            else:
                smtp = smtplib.SMTP(self.host, self.port, timeout=self._timeout)
            with smtp:
                if self.security == "starttls":
                    smtp.starttls(context=context)
                if self._username and self._password is not None:
                    smtp.login(self._username, self._password)
                if message is not None:
                    smtp.send_message(message)
        except smtplib.SMTPAuthenticationError as exc:
            raise IntegrationAuthError(
                f"{_SYSTEM}: der Server hat die Anmeldung abgelehnt"
            ) from exc
        except smtplib.SMTPRecipientsRefused as exc:
            raise IntegrationResponseError(
                f"{_SYSTEM}: der Server hat einen Empfänger abgelehnt"
            ) from exc
        except smtplib.SMTPSenderRefused as exc:
            raise IntegrationResponseError(
                f"{_SYSTEM}: der Server hat den Absender abgelehnt"
            ) from exc
        except smtplib.SMTPNotSupportedError as exc:
            raise IntegrationResponseError(
                f"{_SYSTEM}: der Server unterstützt das nicht (STARTTLS oder Anmeldung)"
            ) from exc
        except ssl.SSLError as exc:
            raise IntegrationUnavailableError(
                f"{_SYSTEM}: TLS fehlgeschlagen ({exc.reason})"
            ) from exc
        except smtplib.SMTPResponseException as exc:
            raise IntegrationResponseError(
                f"{_SYSTEM}: der Server antwortet mit {exc.smtp_code}"
            ) from exc
        except (smtplib.SMTPException, OSError) as exc:
            raise IntegrationUnavailableError(f"{_SYSTEM}: {self.host} nicht erreichbar") from exc


class EmailNotifier:
    """The admin channel: every message as a mail to the admin addresses."""

    name = "E-mail"

    def __init__(self, mailer: Mailer, to: list[str]) -> None:
        self._mailer = mailer
        self._to = to

    async def send(self, notification: Notification) -> None:
        body = notification.message
        if notification.link:
            body += f"\n\n{notification.link}"
        await self._mailer.send_mail(self._to, f"AudioARR: {notification.title}", body)

    async def aclose(self) -> None:
        return None
