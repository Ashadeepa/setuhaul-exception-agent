"""Email to operations: a transactional outbox, delivered after commit.

Escalations and confirmed rebookings call `enqueue()` inside the same database work that
records them, so an email exists if and only if its booking or escalation was committed.
`deliver_pending()` runs afterwards (a background loop in the API) and is the only code that
talks to the provider, so a slow or failing email service can never block or undo a booking.

Configuration (all optional; with none set, nothing is sent and rows are marked NOT_SENT):
  RESEND_API_KEY     send through Resend's HTTPS API (https://resend.com)
  EMAIL_FROM         sender, e.g. "SetuHaul <ops@yourdomain.com>" (a domain verified in Resend);
                     defaults to Resend's test sender, which can only reach your own Resend address
  EMAIL_REDIRECT_TO  send every email here instead of the real recipient (demos: the seed's
                     contacts use *.example addresses that cannot receive mail)

Statuses: QUEUED -> SENDING -> SENT, or back to QUEUED after a failure until MAX_ATTEMPTS,
then FAILED. NOT_SENT means delivery was deliberately skipped, with the reason in last_error.
"""
from __future__ import annotations

import json
import os
import sqlite3
import urllib.error
import urllib.request
import uuid
from typing import Protocol

MAX_ATTEMPTS = 3
RESEND_URL = "https://api.resend.com/emails"
DEFAULT_FROM = "SetuHaul <onboarding@resend.dev>"
PLACEHOLDER_DOMAINS = (".example", ".invalid", ".test", ".localhost")


class MailError(Exception):
    pass


class Mailer(Protocol):
    name: str

    def send(self, *, sender: str, to: str, subject: str, text: str) -> str:
        """Send one email and return the provider's message id; raise MailError on failure."""


class ResendMailer:
    name = "resend"

    def __init__(self, api_key: str, timeout: float = 10):
        self.api_key, self.timeout = api_key, timeout

    def send(self, *, sender: str, to: str, subject: str, text: str) -> str:
        import ssl

        import certifi
        body = json.dumps({"from": sender, "to": [to], "subject": subject, "text": text}).encode()
        req = urllib.request.Request(RESEND_URL, data=body, method="POST", headers={
            "Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json",
            "User-Agent": "setuhaul-mailer/1.0"})
        ctx = ssl.create_default_context(cafile=certifi.where())
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=ctx) as resp:
                return json.loads(resp.read()).get("id", "")
        except urllib.error.HTTPError as e:
            raise MailError(f"Resend HTTP {e.code}: {e.read().decode(errors='replace')[:300]}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise MailError(f"Resend unreachable: {e}") from e


def get_mailer() -> Mailer | None:
    key = os.environ.get("RESEND_API_KEY")
    return ResendMailer(key) if key else None


def describe() -> str:
    if not os.environ.get("RESEND_API_KEY"):
        return "off"
    redirect = os.environ.get("EMAIL_REDIRECT_TO")
    return f"resend (redirected to {redirect})" if redirect else "resend"


def enqueue(con: sqlite3.Connection, *, kind: str, source_id: str, to: str | None, subject: str, body: str,
            now: str) -> str:
    """Record an email to send. Call inside the transaction that commits its cause."""
    email_id = "EM-" + uuid.uuid4().hex[:8].upper()
    con.execute("""INSERT INTO email_outbox(email_id, kind, source_id, to_address, subject, body, status,
                       attempts, created_at)
                   VALUES (?,?,?,?,?,?,'QUEUED',0,?)""",
                (email_id, kind, source_id, to or "", subject, body, now))
    return email_id


def _log(con, outcome: str, detail: dict) -> None:
    from . import capacity  # imported here: capacity imports this module to enqueue booking emails
    capacity.log(con, "mailer", "email", None, outcome, detail)


def _is_placeholder(address: str) -> bool:
    domain = address.rsplit("@", 1)[-1].lower().rstrip(">").strip()
    return "@" not in address or domain.endswith(PLACEHOLDER_DOMAINS)


def deliver_pending(con: sqlite3.Connection, now: str, *, mailer: Mailer | None = None, limit: int = 20) -> dict:
    """Send queued emails. Safe to call repeatedly and from one worker at a time per row."""
    mailer = mailer if mailer is not None else get_mailer()
    redirect = os.environ.get("EMAIL_REDIRECT_TO")
    sender = os.environ.get("EMAIL_FROM") or DEFAULT_FROM
    counts = {"sent": 0, "failed": 0, "retry": 0, "not_sent": 0}
    rows = con.execute("""SELECT * FROM email_outbox WHERE status='QUEUED' ORDER BY created_at, rowid LIMIT ?""",
                       (limit,)).fetchall()
    for row in rows:
        # Claim the row so a second worker cannot send it too.
        if con.execute("UPDATE email_outbox SET status='SENDING' WHERE email_id=? AND status='QUEUED'",
                       (row["email_id"],)).rowcount != 1:
            continue
        to = redirect or row["to_address"]
        skip = None
        if mailer is None:
            skip = "email not configured (no RESEND_API_KEY)"
        elif not to:
            skip = "no recipient address"
        elif _is_placeholder(to):
            skip = f"placeholder address {to} cannot receive mail; set EMAIL_REDIRECT_TO for demos"
        if skip:
            con.execute("UPDATE email_outbox SET status='NOT_SENT', last_error=? WHERE email_id=?",
                        (skip, row["email_id"]))
            counts["not_sent"] += 1
            continue
        subject = row["subject"] if not redirect else f"{row['subject']} [for {row['to_address'] or 'nobody'}]"
        try:
            provider_id = mailer.send(sender=sender, to=to, subject=subject, text=row["body"])
        except MailError as e:
            attempts = row["attempts"] + 1
            status = "FAILED" if attempts >= MAX_ATTEMPTS else "QUEUED"
            con.execute("UPDATE email_outbox SET status=?, attempts=?, last_error=? WHERE email_id=?",
                        (status, attempts, str(e)[:500], row["email_id"]))
            counts["failed" if status == "FAILED" else "retry"] += 1
            if status == "FAILED":
                _log(con, "FAILED", {"email_id": row["email_id"], "kind": row["kind"], "source": row["source_id"],
                                     "error": str(e)[:200]})
            continue
        con.execute("""UPDATE email_outbox SET status='SENT', attempts=attempts+1, sent_at=?, sent_to=?,
                           provider_message_id=?, last_error=NULL WHERE email_id=?""",
                    (now, to, provider_id, row["email_id"]))
        _log(con, "SENT", {"email_id": row["email_id"], "kind": row["kind"], "source": row["source_id"], "to": to})
        counts["sent"] += 1
    return counts
