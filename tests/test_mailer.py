"""Ops email: written in the same transaction as its cause, delivered afterwards, never blocking a booking."""
import pytest

from setuhaul import capacity as cap, escalation, mailer


class FakeMailer:
    name = "fake"

    def __init__(self, fail_times: int = 0):
        self.sent, self.fail_times = [], fail_times

    def send(self, *, sender, to, subject, text):
        if self.fail_times:
            self.fail_times -= 1
            raise mailer.MailError("provider down")
        self.sent.append({"sender": sender, "to": to, "subject": subject, "text": text})
        return f"msg-{len(self.sent)}"


@pytest.fixture(autouse=True)
def no_email_env(monkeypatch):
    for k in ("RESEND_API_KEY", "EMAIL_FROM", "EMAIL_REDIRECT_TO"):
        monkeypatch.delenv(k, raising=False)


def outbox(con):
    return [dict(r) for r in con.execute("SELECT * FROM email_outbox ORDER BY created_at, rowid")]


def book(con, now):
    h = cap.hold_slot(con, "SHP1006", "SLOT-JAI-047", now)
    return cap.confirm_booking(con, h["hold_id"], now)


def escalate(con, now):
    return escalation.escalate(con, driver_id="DRV015", shipment_id="SHP1015", thread_id=None,
                               reason_code="NO_FEASIBLE_SLOT", summary="Reefer dock in maintenance",
                               driver_needs="Unload dairy tonight", transcript=[], now=now)


def test_booking_queues_one_email_to_the_coordinator(con, now):
    c = book(con, now)
    [m] = outbox(con)
    assert (m["kind"], m["source_id"], m["status"]) == ("rebooking", c["appointment_id"], "QUEUED")
    assert m["to_address"] == "neha.bansal@setuhaul.example"      # Jaipur warehouse coordinator
    assert "SHP1006" in m["subject"] and "D" in m["subject"]


def test_escalation_emails_the_assigned_contact(con, now):
    r = escalate(con, now)
    [m] = outbox(con)
    assert (m["kind"], m["source_id"]) == ("escalation", r["escalation_id"])
    assert m["to_address"] == "anita.joshi@setuhaul.example"       # shift manager, as routed
    assert "Unload dairy tonight" in m["body"] and "acknowledges" in m["body"]


def test_unreachable_escalation_queues_no_email(con):
    night = "2026-08-04T21:30:00+05:30"
    con.execute("UPDATE facility_contacts SET email=NULL WHERE facility_id='FAC-GGN-01'")
    r = escalation.escalate(con, driver_id="DRV006", shipment_id="SHP1021", thread_id=None,
                            reason_code="DRIVER_REQUEST", summary="s", driver_needs="n", transcript=[], now=night)
    assert r["ok"] is False and outbox(con) == []


def test_rolled_back_booking_leaves_no_email(con, now, monkeypatch):
    h = cap.hold_slot(con, "SHP1006", "SLOT-JAI-047", now)
    real_log = cap.log

    def failing_log(c, actor, action, *a, **kw):
        if action == "confirm_booking":
            raise RuntimeError("crash after the email row was written")
        return real_log(c, actor, action, *a, **kw)

    monkeypatch.setattr(cap, "log", failing_log)
    with pytest.raises(RuntimeError):
        cap.confirm_booking(con, h["hold_id"], now)
    assert outbox(con) == []


def test_delivery_marks_sent_and_logs(con, now, monkeypatch):
    monkeypatch.setenv("EMAIL_REDIRECT_TO", "me@realmail.com")
    book(con, now)
    fake = FakeMailer()
    assert mailer.deliver_pending(con, now, mailer=fake) == {"sent": 1, "failed": 0, "retry": 0, "not_sent": 0}
    [m] = outbox(con)
    assert (m["status"], m["sent_to"], m["provider_message_id"]) == ("SENT", "me@realmail.com", "msg-1")
    assert fake.sent[0]["to"] == "me@realmail.com"
    assert "[for neha.bansal@setuhaul.example]" in fake.sent[0]["subject"]   # redirect keeps the real recipient visible
    assert con.execute("SELECT outcome FROM decision_log WHERE actor='mailer'").fetchone()["outcome"] == "SENT"
    assert mailer.deliver_pending(con, now, mailer=fake)["sent"] == 0       # never sent twice


def test_failures_retry_then_stop(con, now, monkeypatch):
    monkeypatch.setenv("EMAIL_REDIRECT_TO", "me@realmail.com")
    book(con, now)
    fake = FakeMailer(fail_times=99)
    for _ in range(mailer.MAX_ATTEMPTS):
        mailer.deliver_pending(con, now, mailer=fake)
    [m] = outbox(con)
    assert (m["status"], m["attempts"]) == ("FAILED", mailer.MAX_ATTEMPTS) and "provider down" in m["last_error"]
    assert mailer.deliver_pending(con, now, mailer=fake) == {"sent": 0, "failed": 0, "retry": 0, "not_sent": 0}


def test_recovers_after_a_transient_failure(con, now, monkeypatch):
    monkeypatch.setenv("EMAIL_REDIRECT_TO", "me@realmail.com")
    book(con, now)
    fake = FakeMailer(fail_times=1)
    assert mailer.deliver_pending(con, now, mailer=fake)["retry"] == 1
    assert mailer.deliver_pending(con, now, mailer=fake)["sent"] == 1
    assert outbox(con)[0]["status"] == "SENT"


def test_placeholder_addresses_are_never_emailed(con, now):
    book(con, now)
    fake = FakeMailer()
    assert mailer.deliver_pending(con, now, mailer=fake)["not_sent"] == 1
    assert fake.sent == [] and "placeholder address" in outbox(con)[0]["last_error"]


def test_without_a_provider_nothing_is_sent(con, now):
    escalate(con, now)
    assert mailer.deliver_pending(con, now)["not_sent"] == 1            # no RESEND_API_KEY in the env
    m = outbox(con)[0]
    assert m["status"] == "NOT_SENT" and "not configured" in m["last_error"]


def test_escalation_is_still_open_after_its_email_is_sent(con, now, monkeypatch):
    monkeypatch.setenv("EMAIL_REDIRECT_TO", "me@realmail.com")
    escalate(con, now)
    mailer.deliver_pending(con, now, mailer=FakeMailer())
    assert con.execute("SELECT delivery_status FROM escalations").fetchone()[0] == "QUEUED"   # a person must still ack
