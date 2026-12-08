import smtplib
from email.message import EmailMessage

from jobtracker.config import Settings

settings = Settings()

message = EmailMessage()
message["Subject"] = "jobtracker test email"
message["From"] = settings.smtp_user
message["To"] = settings.email_to
message.set_content("If you can read this, sending email from jobtracker works.")

with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=30) as smtp:
    smtp.login(settings.smtp_user, settings.smtp_password)
    smtp.send_message(message)

print(f"Sent a test email from {settings.smtp_user} to {settings.email_to}")