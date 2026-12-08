import smtplib
import sqlite3
from datetime import date, datetime
from email.message import EmailMessage
from html import escape

from jobtracker.config import Settings
from jobtracker.db import DB_PATH

# scripts sends an email to user with NEW relevant jobs and ratings

def main() -> None:
    settings = Settings()
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute("""
        SELECT j.id, j.title, j.employer, j.salary_text, j.url, r.score, r.reason
        FROM job_ratings r JOIN jobs j ON j.id = r.job_id
        WHERE r.stage = 'detail' AND r.relevant = 1 AND r.emailed_at IS NULL
        ORDER BY r.score DESC
    """).fetchall() # r.emailed_at checks whether the job has been emailed before

    if not rows:
        print("No new relevant jobs, no email sent")
        return

    plain = "\n\n".join(    
        f"[{score}] {title} – {employer}\n{salary or 'salary not listed'}\n{reason}\n{url}"
        for _, title, employer, salary, url, score, reason in rows
    ) # apprently helps with spam filters
    html = "".join(
        f'<p><b>[{score}] <a href="{escape(url)}">{escape(title)}</a></b><br>'
        f"{escape(employer or '?')} · {escape(salary or 'salary not listed')}<br>"
        f"<i>{escape(reason)}</i></p>"
        for _, title, employer, salary, url, score, reason in rows
    ) # email msg

    message = EmailMessage()
    message["Subject"] = f"{len(rows)} relevant job(s) on jobs.cz – {date.today():%d.%m.%Y}"
    message["From"] = settings.smtp_user
    message["To"] = settings.email_to
    message.set_content(plain)
    message.add_alternative(f"<html><body>{html}</body></html>", subtype="html")

    # opens a connection to gmail server and sends the massege
    with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port) as smtp:
        smtp.login(settings.smtp_user, settings.smtp_password)
        smtp.send_message(message)

    # records that email was sent inserted into database
    sent_at = datetime.now().isoformat(timespec="seconds")
    with conn:
        conn.executemany(
            "UPDATE job_ratings SET emailed_at = ? WHERE job_id = ? AND stage = 'detail'",
            [(sent_at, row[0]) for row in rows],
        )
    print(f"Emailed {len(rows)} relevant jobs to {settings.email_to}")


if __name__ == "__main__":
    main()