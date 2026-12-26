"""Administrator review of origin-wide staging permissions."""
import os
import smtplib
import ssl
from email.message import EmailMessage
from time import monotonic

from nicegui import ui

SCOPES = {"functional": "Offline functional checks",
          "multi": "Offline functional checks + concurrent reads (2–5 sessions)"}


def notify_admin(site, scope):
    """Opt-in delivery only to the operator-configured mailbox."""
    if os.getenv("TESTPILOT_EMAIL_ALERTS") != "1":
        return "Dashboard only"
    try:
        sender = os.environ["TESTPILOT_SMTP_USER"]
        msg = EmailMessage()
        msg["From"] = sender
        msg["To"] = os.environ["TESTPILOT_ADMIN_EMAIL"]
        msg["Subject"] = "TestPilot AI - pending authorization"
        msg.set_content(f"Origin: {site}\nRequested access: {SCOPES[scope]}\n"
                        "Open your private TestPilot Admin Dashboard to verify authority and decide.")
        with smtplib.SMTP_SSL(os.environ["TESTPILOT_SMTP_HOST"], 465, timeout=8,
                              context=ssl.create_default_context()) as smtp:
            smtp.login(sender, os.environ["TESTPILOT_SMTP_PASSWORD"])
            smtp.send_message(msg)
        return "Email submitted"
    except (KeyError, ValueError, OSError, smtplib.SMTPException):
        return "Email unavailable. Request saved in dashboard."


def dashboard(store):
    ui.dark_mode(True)
    secret, expiry, shown = "", 0, None

    def lock():
        nonlocal secret, shown
        secret, shown = "", None
        inbox.clear()
        login.set_visibility(True)
        logout.set_visibility(False)
        feedback.set_text("Locked")

    def decide(request_id, decision, check):
        if monotonic() >= expiry:
            lock()
            return
        try:
            store.decide_access(secret, request_id, decision, verified=check.value)
        except ValueError as exc:
            ui.notify(str(exc), type="warning")
        else:
            ui.notify("Request " + decision)
        refresh()

    def refresh():
        nonlocal shown
        if not secret:
            return
        if monotonic() >= expiry:
            lock()
            return
        try:
            rows = store.access_inbox(secret)
        except ValueError:
            lock()
            return
        ids = [item["id"] for item in rows]
        if ids == shown:
            return
        if shown is not None and set(ids) - set(shown):
            ui.notify("New authorization request", type="info")
        shown = ids
        feedback.set_text(f"{len(ids)} pending requests")
        inbox.clear()
        with inbox:
            for row in rows:
                with ui.card().classes("w-full p-4 gap-3"):
                    ui.label(row["origin"]).classes("text-lg font-bold break-all")
                    ui.label(SCOPES[row["scope"]]).classes("text-blue-3")
                    ui.label(row["created"]).classes("text-xs")
                    check = ui.checkbox("I verified permission for this test environment and scope")
                    with ui.row():
                        ui.button("Approve", on_click=lambda i=row["id"], c=check: decide(i, "approved", c))
                        ui.button("Reject", color="negative",
                                  on_click=lambda i=row["id"], c=check: decide(i, "rejected", c)).props("outline")

    def unlock():
        nonlocal secret, expiry
        candidate = key.value or ""
        key.set_value("")
        try:
            store.access_inbox(candidate)
        except ValueError as exc:
            feedback.set_text(str(exc))
            return
        secret, expiry = candidate, monotonic() + 600
        login.set_visibility(False)
        logout.set_visibility(True)
        refresh()

    with ui.column().classes("w-full max-w-xl mx-auto gap-4 p-4"):
        ui.label("Admin Dashboard").classes("text-2xl font-bold")
        ui.label("Approval applies to the entire origin for all workspace users until revoked in Settings. "
                 "Verify authorization independently. Each mission still requires consent.")
        with ui.card().classes("w-full") as login:
            key = ui.input("Administrator key", password=True).props("outlined autocomplete=off").classes("w-full")
            ui.button("Unlock for 10 minutes", on_click=unlock)
        logout = ui.button("Lock dashboard", on_click=lock).props("outline")
        logout.set_visibility(False)
        feedback = ui.label("Locked")
        inbox = ui.column().classes("w-full gap-4")
    ui.timer(3, refresh)

