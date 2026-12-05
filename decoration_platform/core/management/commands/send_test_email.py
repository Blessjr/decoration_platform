"""`python manage.py send_test_email --to you@example.com`

Sends one real message through the configured backend so the SMTP relay,
credentials and sender domain can be verified without going through the
password-reset flow. It prints what it used (never the password) and reports the
backend's answer; any failure is raised as a CommandError with the underlying
SMTP error, so an exit code of 0 means the server accepted the message.
"""
from django.conf import settings
from django.core.mail import EmailMessage, get_connection
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone


class Command(BaseCommand):
    help = "Send a test email through the configured email backend and report whether it was accepted."

    def add_arguments(self, parser):
        parser.add_argument("--to", required=True, help="Recipient address (use one you can check)")
        parser.add_argument("--subject", default=None, help="Override the subject line")

    def handle(self, *args, **options):
        backend = settings.EMAIL_BACKEND
        recipient = options["to"]
        site_name = getattr(settings, "SITE_NAME", None) or "Decoration Platform"
        subject = options["subject"] or f"Test email from {site_name}"

        self.stdout.write(f"Backend:  {backend}")
        self.stdout.write(f"Host:     {settings.EMAIL_HOST or '-'}:{settings.EMAIL_PORT}")
        self.stdout.write(f"Security: STARTTLS={settings.EMAIL_USE_TLS} SSL={settings.EMAIL_USE_SSL}")
        self.stdout.write(f"From:     {settings.DEFAULT_FROM_EMAIL}")
        self.stdout.write(f"To:       {recipient}")
        self.stdout.write(f"Timeout:  {settings.EMAIL_TIMEOUT}s")

        if backend.endswith(("console.EmailBackend", "locmem.EmailBackend", "dummy.EmailBackend")):
            self.stdout.write(self.style.WARNING(
                "This backend does not send anything. Set EMAIL_BACKEND to "
                "django.core.mail.backends.smtp.EmailBackend (and EMAIL_HOST etc.) "
                "to test real delivery."
            ))

        body = (
            "This is a test message from your Decoration Platform deployment.\n\n"
            f"Sent at: {timezone.now().isoformat()}\n"
            f"Backend: {backend}\n"
            f"From:    {settings.DEFAULT_FROM_EMAIL}\n\n"
            "If you can read this, the SMTP credentials, TLS settings and sender "
            "domain are working, so password-reset and email-verification "
            "messages will be delivered the same way.\n"
        )

        try:
            connection = get_connection(fail_silently=False)
            message = EmailMessage(
                subject=subject,
                body=body,
                from_email=None,
                to=[recipient],
                connection=connection,
            )
            accepted = message.send()
        except Exception as exc:  # surface SMTP auth/DNS/TLS errors verbatim
            raise CommandError(f"Email was not accepted: {type(exc).__name__}: {exc}")

        if accepted != 1:
            raise CommandError(f"The backend reported {accepted} message(s) sent; expected 1.")

        self.stdout.write(self.style.SUCCESS(
            f"Accepted for delivery to {recipient}. Check that inbox (and spam) to confirm."
        ))
