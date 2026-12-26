import pytest

from testpilot.approvals import notify_admin
from testpilot.store import Store


def test_queue_scope_and_revocation(tmp_path, monkeypatch):
    site = "https://demo.example.test"
    store = Store(tmp_path / "db.sqlite")
    key = store.issue_admin_key()
    monkeypatch.delenv("TESTPILOT_EMAIL_ALERTS", raising=False)
    assert notify_admin(site, "multi") == "Dashboard only"
    for scope in ("chaos", "benchmark", "unknown"):
        with pytest.raises(ValueError):
            store.request_access(site, scope, confirmed=True)
    with pytest.raises(ValueError):
        store.request_access(site, "functional")
    ticket = store.request_access(site, "multi", confirmed=True)
    assert site not in store.staging_grants()
    with pytest.raises(ValueError):
        store.request_access(site, "multi", confirmed=True)
    with pytest.raises(ValueError):
        store.decide_access("bad", ticket, "approved", verified=True)
    with pytest.raises(ValueError):
        store.decide_access(key, ticket, "approved")
    assert store.access_inbox(key)[0]["id"] == ticket
    store.decide_access(key, ticket, "rejected")
    assert site not in store.staging_grants()
    with pytest.raises(ValueError):
        store.decide_access(key, ticket, "approved", verified=True)
    f = store.request_access(site, "functional", confirmed=True)
    m = store.request_access(site, "multi", confirmed=True)
    store.decide_access(key, f, "approved", verified=True)
    assert not store.staging_grants()[site].startswith("multi:")
    store.manage_staging(key, "remove", site, confirmed=True)
    assert store.access_status(m) == "superseded"
    with pytest.raises(ValueError):
        store.decide_access(key, m, "approved", verified=True)
    with pytest.raises(ValueError):
        store.access_inbox("bad")



def test_mobile_review(tmp_path):
    import os
    import re
    import subprocess
    import sys
    import time
    from playwright.sync_api import sync_playwright, expect
    from tests.test_ui import spare_ports

    port, demo = spare_ports()
    env = dict(os.environ, TESTPILOT_PORT=str(port), TESTPILOT_DEMO_PORT=str(demo),
               TESTPILOT_DATA=str(tmp_path), TESTPILOT_EMAIL_ALERTS="0")
    env.pop("PYTEST_CURRENT_TEST", None)
    store = Store(tmp_path / "testpilot.sqlite")
    key = store.issue_admin_key()
    site = "https://review.example.test"
    url = f"http://127.0.0.1:{port}"
    log = tmp_path / "ui.log"
    with log.open("wb") as output:
        server = subprocess.Popen([sys.executable, "-m", "testpilot.ui"], env=env,
                                  stdout=output, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 55
            while "NiceGUI ready" not in log.read_text(errors="replace"):
                assert server.poll() is None and time.monotonic() < deadline, log.read_text(errors="replace")
                time.sleep(.25)
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                user = browser.new_page(viewport={"width": 1340, "height": 900})
                admin = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True)
                user.goto(url)
                user.get_by_role("button", name="New mission").click()
                user.get_by_role("radio", name="Custom Testing").click()
                user.get_by_role("textbox", name="Website URL").fill(site)
                multi = user.get_by_role("checkbox", name="Multi-User Testing", exact=True)
                expect(multi).to_be_disabled()
                user.get_by_text("Request additional access", exact=True).click()
                user.get_by_role("combobox", name="Requested access").click()
                user.get_by_role("option", name="concurrent reads").click()
                admin.goto(url + "/admin")
                admin.get_by_label("Administrator key").fill(key)
                admin.get_by_role("button", name="Unlock for 10 minutes").click()
                expect(admin.get_by_text("0 pending requests")).to_be_visible(timeout=15000)
                for decision in ("Reject", "Approve"):
                    user.get_by_role("checkbox", name="I am permitted to request").click()
                    user.get_by_role("button", name="Request Authorization").click()
                    expect(user.get_by_text("Request pending", exact=False)).to_be_visible(timeout=10000)
                    expect(admin.get_by_text(site, exact=True)).to_be_visible(timeout=15000)
                    if decision == "Approve":
                        admin.get_by_role("checkbox", name="I verified permission").click()
                    admin.get_by_role("button", name=decision, exact=True).click()
                    expect(admin.get_by_text("0 pending requests")).to_be_visible()
                    if decision == "Reject":
                        expect(user.get_by_text("Request rejected", exact=False)).to_be_visible(timeout=10000)
                        expect(multi).to_be_disabled()
                expect(multi).to_be_enabled(timeout=15000)
                expect(user.get_by_role("checkbox", name="Chaos Testing", exact=True)).to_be_disabled()
                expect(user.get_by_role("checkbox", name="I have permission to inspect")).not_to_be_checked()
                user.get_by_role("radio", name="Automatic Testing").click()
                expect(user.get_by_role("button", name="Authorize and start")).to_be_visible()
                expect(user.get_by_text("Mission plan - Passive Inspection / Site Mapping", exact=True)).to_be_visible()
                user.get_by_role("combobox", name="Testing mode").click()
                user.get_by_role("option", name="Functional Testing").click()
                expect(user.get_by_role("checkbox", name="I authorize safe interactions and functional")).to_be_visible()
                combined = user.get_by_role("checkbox", name="I authorize safe interactions and functional")
                expect(combined).to_have_accessible_name(re.compile("including Multi-User read-only sessions"))
                expect(user.get_by_role("checkbox", name="I authorize concurrent")).to_be_hidden()
                expect(user.get_by_text("Mission plan -", exact=False)).to_contain_text("Multi-User Testing")
                launch = user.get_by_role("button", name="Authorize and start")
                expect(launch).to_be_disabled()
                combined.click()
                expect(launch).to_be_enabled()
                store.manage_staging(key, "disable_multi", site, confirmed=True)
                expect(user.get_by_text("Mission plan -", exact=False)).not_to_contain_text("Multi-User Testing")
                expect(combined).not_to_be_checked()
                expect(launch).to_be_disabled()
                user.get_by_role("textbox", name="Website URL").fill("other.example.test")
                expect(user.get_by_text("Mission plan - Passive Inspection / Site Mapping", exact=True)).to_be_visible()
                user.get_by_role("combobox", name="Testing mode").click()
                expect(user.get_by_role("option", name="Safe Interactive Exploration")).to_be_visible()
                expect(user.get_by_role("option", name="Functional Testing")).to_have_count(0)
                user.keyboard.press("Escape")
                expect(user.get_by_role("checkbox", name="I authorize concurrent")).to_be_hidden()
                expect(user.get_by_text("I confirm I have permission", exact=False)).to_contain_text("https://other.example.test")
                expect(user.get_by_label("Administrator key")).to_have_count(0)
                assert not store.runs()
                assert key not in log.read_text(errors="replace")
                browser.close()
        finally:
            server.terminate()
            server.wait(timeout=15)


def test_private_listener_and_mail(monkeypatch):
    from testpilot.mobile import private_address
    import smtplib
    for address in ("0.0.0.0", "8.8.8.8", "::", "127.0.0.1.example.test"):
        with pytest.raises(ValueError):
            private_address(address)
    assert private_address("192.168.10.2") == "192.168.10.2"
    from unittest.mock import MagicMock
    smtp = MagicMock()
    monkeypatch.setattr(smtplib, "SMTP_SSL", smtp)
    monkeypatch.setenv("TESTPILOT_EMAIL_ALERTS", "1")
    monkeypatch.setenv("TESTPILOT_SMTP_HOST", "mail.example.test")
    monkeypatch.setenv("TESTPILOT_SMTP_USER", "service@example.test")
    monkeypatch.setenv("TESTPILOT_SMTP_PASSWORD", "temporary-secret")
    monkeypatch.setenv("TESTPILOT_ADMIN_EMAIL", "admin@example.test")
    assert notify_admin("https://demo.example.test", "multi") == "Email submitted"
    msg = smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
    assert msg["To"] == "admin@example.test"
    assert "concurrent reads" in msg.get_content()
    assert "temporary-secret" not in str(msg)
    smtp.side_effect = OSError("unavailable")
    assert "unavailable" in notify_admin("https://demo.example.test", "multi")
