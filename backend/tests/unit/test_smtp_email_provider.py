"""SMTP provider unit tests with a fake transport; no network is used."""

from app.communication.providers.smtp import SMTPEmailProvider
from app.communication.schemas import EmailMessage
from app.core.config import settings
from app.utils.enums import CommunicationStatus


class FakeSMTP:
    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        self.started_tls = False
        self.logged_in = False
        self.sent_message = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def ehlo(self):
        return None

    def starttls(self, context=None):
        self.started_tls = True

    def login(self, username, password):
        self.logged_in = True

    def send_message(self, message):
        self.sent_message = message
        return {}


def test_smtp_provider_sends_over_starttls(monkeypatch) -> None:
    fake = FakeSMTP()
    monkeypatch.setattr(
        "app.communication.providers.smtp.smtplib.SMTP",
        lambda *args, **kwargs: fake,
    )
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.test")
    monkeypatch.setattr(settings, "SMTP_PORT", 587)
    monkeypatch.setattr(settings, "SMTP_USERNAME", "mailer")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "secret")
    monkeypatch.setattr(settings, "SMTP_USE_STARTTLS", True)
    monkeypatch.setattr(settings, "SMTP_USE_SSL", False)
    monkeypatch.setattr(settings, "EMAIL_FROM_ADDRESS", "noreply@example.test")

    result = SMTPEmailProvider().send(
        EmailMessage(
            recipient="person@example.test",
            subject="Reset password",
            body="Use this link to reset your password.",
        )
    )

    assert result.status == CommunicationStatus.SENT
    assert fake.started_tls is True
    assert fake.logged_in is True
    assert fake.sent_message["To"] == "person@example.test"
    assert fake.sent_message["Subject"] == "Reset password"
