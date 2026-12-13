"""SMTP email delivery using the standard library."""

import smtplib
import ssl
from email.message import EmailMessage as MIMEEmailMessage

from app.communication.exceptions import (
    CommunicationConfigurationError,
    CommunicationProviderError,
)
from app.communication.providers.base import EmailProvider
from app.communication.schemas import CommunicationProviderResult, EmailMessage
from app.core.config import settings
from app.utils.date_time import utc_now
from app.utils.enums import CommunicationStatus


class SMTPEmailProvider(EmailProvider):
    """Deliver plain-text email over authenticated SMTP with TLS."""

    def send(self, message: EmailMessage) -> CommunicationProviderResult:
        host = settings.SMTP_HOST.strip()
        sender = settings.EMAIL_FROM_ADDRESS.strip()
        if not host or not sender:
            raise CommunicationConfigurationError(
                "SMTP_HOST and EMAIL_FROM_ADDRESS must be configured for SMTP email."
            )
        if settings.SMTP_USE_SSL and settings.SMTP_USE_STARTTLS:
            raise CommunicationConfigurationError(
                "Choose either SMTP SSL or STARTTLS, not both."
            )
        if settings.SMTP_USERNAME and not settings.SMTP_PASSWORD:
            raise CommunicationConfigurationError(
                "SMTP_PASSWORD is required when SMTP_USERNAME is configured."
            )
        if (
            settings.ENVIRONMENT in {"production", "staging"}
            and not settings.SMTP_USE_SSL
            and not settings.SMTP_USE_STARTTLS
        ):
            raise CommunicationConfigurationError(
                "SMTP connections must use SSL or STARTTLS in deployed environments."
            )
        if (
            not message.recipient.strip()
            or not message.subject.strip()
            or not message.body.strip()
        ):
            raise CommunicationProviderError(
                "Email recipient, subject, and body are required."
            )

        email = MIMEEmailMessage()
        email["From"] = sender
        email["To"] = message.recipient.strip()
        email["Subject"] = message.subject.strip()
        email.set_content(message.body)
        context = ssl.create_default_context()

        try:
            if settings.SMTP_USE_SSL:
                smtp: smtplib.SMTP = smtplib.SMTP_SSL(
                    host,
                    settings.SMTP_PORT,
                    timeout=settings.SMTP_TIMEOUT_SECONDS,
                    context=context,
                )
            else:
                smtp = smtplib.SMTP(
                    host,
                    settings.SMTP_PORT,
                    timeout=settings.SMTP_TIMEOUT_SECONDS,
                )
            with smtp as client:
                if settings.SMTP_USE_STARTTLS and not settings.SMTP_USE_SSL:
                    client.ehlo()
                    client.starttls(context=context)
                    client.ehlo()
                if settings.SMTP_USERNAME:
                    client.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
                refused = client.send_message(email)
                if refused:
                    raise CommunicationProviderError(
                        "SMTP server refused one or more email recipients."
                    )
        except CommunicationProviderError:
            raise
        except (OSError, smtplib.SMTPException, ValueError) as exc:
            raise CommunicationProviderError("SMTP email delivery failed.") from exc

        return CommunicationProviderResult(
            status=CommunicationStatus.SENT,
            sent_at=utc_now(),
        )
