import os
import re
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

from testpilot.controller import ROOT
from testpilot.store import Store

from tests.test_interactions import application


def spare_ports():
    with socket.socket() as first, socket.socket() as second:
        for listener in first, second:
            listener.bind(("127.0.0.1", 0))
        return tuple(listener.getsockname()[1] for listener in (first, second))


def test_nicegui_mission_to_report(tmp_path):
    port, demo = spare_ports()
    database = tmp_path / "testpilot.sqlite"
    env = {**os.environ, "TESTPILOT_PORT": str(port), "TESTPILOT_DEMO_PORT": str(demo), "TESTPILOT_DATA": str(tmp_path)}
    env.pop("PYTEST_CURRENT_TEST", None)
    target = f"http://127.0.0.1:{port}/"
    with application() as (app_url, writes), (tmp_path / "ui.log").open("wb") as log:
        process = subprocess.Popen([sys.executable, "-m", "testpilot.ui"], cwd=ROOT, env=env, stdout=log,
                                   stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 40
            while True:
                try:
                    with urlopen(target, timeout=1):
                        break
                except (OSError, URLError):
                    if process.poll() is not None or time.monotonic() >= deadline:
                        raise AssertionError((tmp_path / "ui.log").read_text(encoding="utf-8", errors="replace"))
                    time.sleep(0.3)
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch()
                try:
                    page = browser.new_page(viewport={"width": 1380, "height": 900}, accept_downloads=True)
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto(target)
                    page.wait_for_function("window.did_handshake === true", timeout=25000)
                    expect(page.get_by_text("Recent test outcomes")).to_be_visible(timeout=15000)
                    page.get_by_role("button", name="New mission").click()
                    expect(page.get_by_text("Launch a testing mission")).to_be_visible()
                    scan_mode = page.get_by_role("combobox", name="Scan mode")
                    scan_mode.click()
                    page.get_by_role("option", name="Quick Scan").click()
                    expect(page.get_by_role("spinbutton", name="Scenario budget")).to_have_value("8")
                    expect(page.get_by_role("spinbutton", name="Time limit (seconds)")).to_have_value("35")
                    scan_mode.click()
                    page.get_by_role("option", name="Smart Scan").click()
                    journal = Store(database)
                    site = f"http://127.0.0.1:{demo}"
                    journal.save("app", {"authorized": True, "allowed_origin": site})
                    url = page.get_by_role("textbox", name="Website URL")
                    permission = page.get_by_role("checkbox", name="I have permission to inspect this origin")
                    start = page.get_by_role("button", name="Start mission")
                    url.fill("example.com")
                    expect(page.get_by_text("Enter a website URL beginning with http:// or https://.")).to_be_visible()
                    expect(permission).to_be_disabled()
                    url.fill(site + "/catalog")
                    expect(page.get_by_text(f"Mission scope · {site} · Passive Inspection")).to_be_visible()
                    start.click()
                    expect(page.get_by_text("Confirm you have permission to inspect the displayed origin.")).to_be_visible()
                    assert not journal.runs()
                    permission.click()
                    expect(permission).to_be_checked()
                    url.fill(target)
                    expect(permission).not_to_be_checked()
                    url.fill(site + "/catalog")
                    expect(page.get_by_text(f"Mission scope · {site} · Passive Inspection")).to_be_visible()
                    permission.click()
                    start.click()
                    expect(permission).not_to_be_checked()

                    def completed_run():
                        deadline = time.monotonic() + 180
                        while True:
                            runs = journal.runs()
                            if runs and runs[0]["status"] not in {"queued", "running"}:
                                return runs[0]
                            assert time.monotonic() < deadline, (tmp_path / "ui.log").read_text(errors="replace")
                            page.wait_for_timeout(500)

                    website = completed_run()
                    assert website["status"] == "complete", website
                    assert website["config"]["allowed_origin"] == site
                    assert website["config"]["authorized"] is True
                    assert website["config"]["mission"] == website["config"]["requirements"] == ""
                    assert website["config"]["fixture"] is False
                    events = journal.events(website["id"])
                    assert any(event["kind"] == "mission_plan" for event in events)
                    assert len([event for event in events if event["kind"] == "result"]) > 1
                    assert all(event["kind"] not in {"fault", "participant"} for event in events)
                    expect(page.get_by_text("Mission progress")).to_be_visible()
                    expect(page.get_by_text("Elapsed", exact=False)).to_be_visible()
                    expect(page.get_by_text("All discovered in-scope routes checked", exact=True)).to_be_visible()
                    expect(page.get_by_text("Discovered forms and functionality")).to_be_visible()
                    assert any(control["label"] == "Add to cart"
                               for event in events if event["kind"] == "result"
                               for control in event["data"].get("controls", []))

                    testing_mode = page.get_by_role("combobox", name="Testing mode")
                    testing_mode.click()
                    page.get_by_role("option", name="Safe Interactive Exploration").click()
                    interaction = page.get_by_role("checkbox", name="Authorize read-only interactions on this origin")
                    expect(interaction).not_to_be_checked()
                    external_url = app_url.replace("127.0.0.1", "localhost")
                    scope = external_url.rstrip("/")
                    url.fill(external_url)
                    expect(page.get_by_text(f"Mission scope · {scope} · Safe Interactive Exploration")).to_be_visible()
                    permission.click()
                    start.click()
                    expect(page.get_by_text("Confirm read-only interactions for the displayed origin before starting.")).to_be_visible()
                    assert len(journal.runs()) == 1
                    interaction.click()
                    page.get_by_role("spinbutton", name="Scenario budget").fill("8")
                    start.click()
                    expect(interaction).not_to_be_checked()
                    external = completed_run()
                    assert external["id"] != website["id"] and external["status"] == "complete", external
                    assert external["config"]["allowed_origin"] == scope and external["config"]["testing_mode"] == "interactive"
                    assert not writes
                    expect(page.get_by_text("Application coverage", exact=True)).to_be_visible()
                    expect(page.get_by_text(re.compile(r"^Tested functionalities \("))).to_be_visible()
                    expect(page.get_by_text(re.compile(r"^Skipped functionalities \("))).to_be_visible()
                    testing_mode.click()
                    page.get_by_role("option", name="Passive Inspection").click()
                    page.get_by_role("checkbox", name="Use an isolated Northstar demo fixture").click()
                    expect(url).to_be_hidden()
                    page.get_by_role("spinbutton", name="Scenario budget").fill("25")
                    start.click()
                    expect(page.get_by_text("Session queued")).to_be_visible()
                    latest = completed_run()
                    run = latest["id"]
                    evidence = tmp_path / "evidence" / run
                    assert run != website["id"]
                    assert latest["config"]["fixture"] is True
                    assert latest["status"] == "complete", (evidence / "worker.log").read_text(errors="replace")
                    expect(page.get_by_text("Detected bugs", exact=True)).to_be_visible()
                    expect(page.get_by_text("One order per cart", exact=True).first).to_be_visible(timeout=15000)
                    expect(page.locator("img").first).to_be_visible(timeout=15000)
                    page.screenshot(path=tmp_path / "workspace.png")
                    for section in ("Test Cases", "Bug Center", "Multi-User Lab", "Chaos Lab", "Site Map", "Benchmark",
                                    "Settings", "Reports"):
                        page.locator(".q-drawer").get_by_text(section, exact=True).click()
                        expect(page.locator(".h1")).to_have_text(section, timeout=30000)
                        if section == "Site Map":
                            expect(page.locator(".js-plotly-plot")).to_be_visible(timeout=30000)
                    with page.expect_download() as download:
                        page.get_by_role("button", name="JSON report").click()
                    assert download.value.suggested_filename == "report.json"
                    assert any(file.stat().st_size > 100 for file in evidence.glob("*.webm"))
                    assert (evidence / "report.html").read_text(encoding="utf-8").startswith("<!doctype html>")
                    assert not errors, errors
                    server_log = (tmp_path / "ui.log").read_text(encoding="utf-8", errors="replace")
                    assert "Traceback" not in server_log, server_log
                finally:
                    browser.close()
        finally:
            process.terminate()
            process.wait(timeout=15)
