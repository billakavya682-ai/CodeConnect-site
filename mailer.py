"""Outgoing email for CodeConnect.

Configure SMTP with environment variables:

    SMTP_HOST, SMTP_PORT (587), SMTP_USER, SMTP_PASSWORD, SMTP_FROM, SMTP_SSL (0/1)

Every message is recorded in the ``emails`` table with its delivery status, so the
mentor can see what was sent (or what would have been sent when SMTP is not set up).
Delivery happens on a background thread and never blocks a request.
"""
import os
import smtplib
import threading
from email.message import EmailMessage

SMTP_HOST = os.environ.get('SMTP_HOST', '')
SMTP_PORT = int(os.environ.get('SMTP_PORT', '587') or 587)
SMTP_USER = os.environ.get('SMTP_USER', '')
SMTP_PASSWORD = os.environ.get('SMTP_PASSWORD', '')
SMTP_FROM = os.environ.get('SMTP_FROM', '') or SMTP_USER or 'CodeConnect <no-reply@codeconnect.local>'
SMTP_SSL = os.environ.get('SMTP_SSL', '0') == '1'


def configured():
    return bool(SMTP_HOST)


def _deliver(to, subject, body):
    msg = EmailMessage()
    msg['From'], msg['To'], msg['Subject'] = SMTP_FROM, to, subject
    msg.set_content(body)
    if SMTP_SSL:
        server = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=20)
    else:
        server = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20)
        server.starttls()
    with server:
        if SMTP_USER:
            server.login(SMTP_USER, SMTP_PASSWORD)
        server.send_message(msg)


def send(conn_factory, now, to, subject, body):
    """Record the email and deliver it in the background. Returns the email log id."""
    if not to:
        return None
    status = 'queued' if configured() else 'not sent (SMTP not configured)'
    with conn_factory() as c:
        email_id = c.execute('INSERT INTO emails(recipient,subject,body,status,created) VALUES(?,?,?,?,?)',
                             (to, subject, body, status, now())).lastrowid
    if configured():
        def work():
            try:
                _deliver(to, subject, body)
                result = 'sent'
            except Exception as exc:  # noqa: BLE001 - record any delivery failure
                result = 'failed: ' + str(exc)[:200]
            with conn_factory() as c:
                c.execute('UPDATE emails SET status=? WHERE id=?', (result, email_id))
        threading.Thread(target=work, daemon=True).start()
    return email_id
