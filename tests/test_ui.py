import os
import re
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen

import pytest
from playwright.sync_api import expect, sync_playwright

from testpilot.controller import ROOT
from testpilot.store import Store

from tests.test_interactions import application


def spare_ports():
    with socket.socket() as first, socket.socket() as second:
        for listener in first, second:
            listener.bind(("127.0.0.1", 0))
        return tuple(listener.getsockname()[1] for listener in (first, second))


@pytest.mark.parametrize("preset", ["custom", "hackathon"])
def test_nicegui_mission_to_report(tmp_path, preset):
    port, demo = spare_ports()
    database = tmp_path / "testpilot.sqlite"
    env = {**os.environ, "TESTPILOT_PORT": str(port), "TESTPILOT_DEMO_PORT": str(demo), "TESTPILOT_DATA": str(tmp_path)}
    env.pop("PYTEST_CURRENT_TEST", None)
    env["TESTPILOT_STAGING_ORIGINS"] = "https://preview.staging.test"
    target = f"http://127.0.0.1:{port}/"
    with application() as (app_url, writes), (tmp_path / "ui.log").open("wb") as log:
        process = subprocess.Popen([sys.executable, "-m", "testpilot.ui"], cwd=ROOT, env=env, stdout=log,
                                   stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 40
            while True:
                try:
                    with urlopen(target, timeout=5) as response:
                        response.read()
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
                    expect(page.get_by_role("radio", name="Automatic Testing")).to_be_checked()
                    page.get_by_role("radio", name="Custom Testing").click()
                    expect(page.get_by_role("spinbutton", name="Scenario budget")).to_be_hidden()
                    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_hidden()
                    page.get_by_text("Advanced settings", exact=True).click()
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
                    functional = page.get_by_role("checkbox", name="Functional Testing", exact=True)
                    url.fill("https://preview.staging.test/")
                    functional.click()
                    expect(page.get_by_role("checkbox", name="Multi-User Testing")).to_be_disabled()
                    approval = page.get_by_role("checkbox", name=re.compile("I authorize offline functional testing"))
                    help_title = page.get_by_text("Functional Testing blocked for", exact=False)
                    expect(functional).to_be_enabled()
                    expect(help_title).to_be_hidden()
                    expect(page.get_by_role("textbox", name="Functional workflows (JSON)")).to_be_hidden()
                    permission.click()
                    start.click()
                    expect(page.get_by_text("Allowlist the exact staging origin and confirm offline functional testing.")).to_be_visible()
                    approval.click()
                    url.fill("https://preview.staging.test:8443/")
                    expect(functional).to_be_disabled()
                    expect(help_title).to_be_visible()
                    expect(page.get_by_text("Functional Testing blocked for https://preview.staging.test:8443. "
                                            "This origin is missing from the server allowlist.")).to_be_visible()
                    admin = browser.new_page(viewport={"width": 1380, "height": 900})
                    admin.goto(target)
                    admin.locator(".q-drawer").get_by_text("Settings", exact=True).click()
                    expect(admin.get_by_text("Authorized Testing Environments", exact=True)).to_be_visible()
                    field = admin.get_by_label("Staging administrator key")
                    site_field = admin.get_by_role("textbox", name="Staging origin")
                    consent = admin.get_by_role("checkbox", name="I am authorized to change staging access")
                    register = admin.get_by_role("button", name="Register origin")
                    origin = "https://preview.staging.test:8443"
                    site_field.fill(origin)
                    field.fill("invalid")
                    consent.click()
                    register.click()
                    expect(admin.get_by_text("Invalid administrator key", exact=False)).to_be_visible()
                    expect(functional).to_be_disabled()
                    key = journal.issue_admin_key()
                    field.fill(key)
                    consent.click()
                    register.click()
                    expect(admin.get_by_text("Registered " + origin, exact=True)).to_be_visible()
                    expect(field).to_have_value("")
                    expect(functional).to_be_enabled()
                    expect(help_title).to_be_hidden()
                    multi = page.get_by_role("checkbox", name="Multi-User Testing", exact=True)
                    expect(multi).to_be_disabled()
                    site_field.fill(origin)
                    field.fill(key)
                    consent.click()
                    admin.get_by_role("button", name="Allow concurrent reads").click()
                    expect(multi).to_be_enabled()
                    expect(page.get_by_role("checkbox", name="Chaos Testing", exact=True)).to_be_disabled()
                    multi.click()
                    concurrent = page.get_by_role("checkbox", name=re.compile("I authorize concurrent read-only sessions"))
                    expect(concurrent).not_to_be_checked()
                    permission.click()
                    start.click()
                    expect(page.get_by_text("Confirm lab permission for this origin.")).to_be_visible()
                    concurrent.click()
                    site_field.fill(origin)
                    field.fill(key)
                    consent.click()
                    admin.get_by_role("button", name="Disable concurrent reads").click()
                    expect(multi).to_be_disabled()
                    expect(permission).not_to_be_checked()
                    functional.click()
                    permission.click()
                    approval.click()
                    admin.get_by_role("button", name="Select", exact=True).last.click()
                    expect(site_field).to_have_value(origin)
                    field.fill(key)
                    consent.click()
                    admin.get_by_role("button", name="Remove origin").click()
                    expect(admin.get_by_text("Removed " + origin, exact=True)).to_be_visible()
                    expect(functional).to_be_disabled()
                    expect(help_title).to_be_visible()
                    # Keep the administrator client connected through the mission.
                    # Closing it mid-refresh can reset the Windows websocket transport.
                    expect(functional).not_to_be_checked()
                    expect(permission).not_to_be_checked()
                    expect(page.get_by_label("Staging administrator key")).to_have_count(0)
                    expect(page.get_by_text("Request additional access", exact=True)).to_be_visible()
                    expect(page.get_by_role("combobox", name="Requested access")).to_be_hidden()
                    assert origin not in journal.staging_grants()
                    assert not journal.runs()
                    url.fill("example.com")
                    expect(page.get_by_text("Mission scope · https://example.com · Passive Inspection")).to_be_visible()
                    expect(permission).to_be_enabled()
                    url.fill("ftp://example.com")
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

                    page.get_by_role("button", name="Pause", exact=True).click()
                    expect(page.get_by_text("Requested pause")).to_be_visible()
                    page.get_by_role("button", name="Resume", exact=True).click()
                    expect(page.get_by_text("Requested resume")).to_be_visible()

                    def completed_run():
                        deadline = time.monotonic() + 520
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

                    testing_mode = page.get_by_role("checkbox", name="Safe Interactive Exploration", exact=True)
                    testing_mode.click()
                    page.get_by_role("checkbox", name="Site Mapping").click()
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
                    assert external["id"] != website["id"] and external["status"] == "partial", external
                    expect(page.get_by_text("Scenario budget used 100% (partial coverage)")).to_be_visible()
                    assert external["config"]["allowed_origin"] == scope and external["config"]["testing_mode"] == "interactive"
                    assert not writes
                    expect(page.get_by_text("Application coverage", exact=True)).to_be_visible()
                    expect(page.get_by_text(re.compile(r"^Tested functionalities \("))).to_be_visible()
                    expect(page.get_by_text(re.compile(r"^Skipped functionalities \("))).to_be_visible()

                    if preset == "hackathon":
                        url.fill("https://other.example.test/ignored")
                        button = page.get_by_role("button", name="Run Hackathon Demo")
                        button.click()
                        expect(button).to_be_disabled()
                    else:
                        page.get_by_role("checkbox", name="Use an isolated Northstar demo fixture").click()
                        expect(url).to_be_hidden()
                        functional.click()
                        for label in ("Multi-User Testing", "Chaos Testing", "Benchmark"):
                            page.get_by_role("checkbox", name=label, exact=True).click()
                        page.get_by_role("spinbutton", name="Scenario budget").fill("50")
                        page.get_by_role("spinbutton", name="Request budget").fill("800")
                        page.get_by_role("spinbutton", name="Time limit (seconds)").fill("500")
                        start.click()
                    expect(page.get_by_text("Session queued")).to_be_visible()
                    latest = completed_run()
                    run = latest["id"]
                    evidence = tmp_path / "evidence" / run
                    assert run != website["id"]
                    assert latest["config"]["fixture"] is True
                    if preset == "hackathon":
                        assert latest["config"]["url"] == f"http://127.0.0.1:{demo}/"
                        assert latest["config"]["strategy"] == "automatic"
                        assert not latest["config"]["staging_approval"]
                        expect(button).to_be_enabled()
                    assert len(latest["config"]["capabilities"]) == 7
                    mission_events = journal.events(run)
                    assert len([e for e in mission_events if e["kind"] == "benchmark"]) == 6
                    assert len([e for e in mission_events if e["kind"] == "summary"]) == 1
                    assert {e["data"]["phase"] for e in mission_events if e["kind"] == "bug"} >= {"multi", "chaos", "contracts"}
                    shots = [e["data"]["file"] for e in mission_events if e["kind"] == "evidence" and e["data"]["type"] == "screenshot"]
                    assert len(set(shots)) == len(shots) and all((evidence / shot).is_file() for shot in shots)
                    # Northstar exposes no eligible non-mutating click in this configuration.
                    assert latest["status"] == "partial", (evidence / "worker.log").read_text(errors="replace")
                    summary = next(e["data"] for e in mission_events if e["kind"] == "summary")
                    assert summary["finish_reason"] == "incomplete_capabilities"
                    assert summary["requests"] <= 800 and summary["tests"] <= 50
                    assert summary["tests"] == sum(e["kind"] in {"result", "trial_result"} for e in mission_events)
                    assert summary["benchmark_tests"] == 12 and len(summary["confirmed"]) == 7
                    expect(page.get_by_text("Detected bugs", exact=True)).to_be_visible()
                    expect(page.get_by_text("One order per cart", exact=True).first).to_be_visible(timeout=15000)
                    expect(page.locator("img").first).to_be_visible(timeout=15000)
                    page.screenshot(path=tmp_path / "workspace.png")
                    for section in ("Test Cases", "Bug Center", "Multi-User Lab", "Chaos Lab", "Site Map", "Benchmark",
                                    "Settings", "Reports"):
                        page.locator(".q-drawer").get_by_text(section, exact=True).click()
                        expect(page.locator(".h1")).to_have_text(section, timeout=30000)
                        if section == "Multi-User Lab":
                            sample = next(e["data"] for e in mission_events if e["kind"] == "result"
                                          and e["data"]["scenario"]["kind"] == "multi")
                            expect(page.get_by_text(f"Simulated users: {sample['users']}", exact=True)).to_be_visible()
                            expect(page.get_by_text("Session ready", exact=True)).to_have_count(sample["users"])
                            expect(page.get_by_text("At most 1", exact=True)).to_be_visible()
                            expect(page.get_by_text(str(int(sample["actual"])), exact=True).last).to_be_visible()
                            page.get_by_role("button", name="Open finding in Bug Center").click()
                            expect(page.locator(".h1")).to_have_text("Bug Center")
                            expect(page.get_by_text("Independent replay", exact=False).first).to_be_visible()
                        if section == "Chaos Lab":
                            expect(page.get_by_text("Planned disturbance", exact=False).first).to_be_visible()
                        if section in {"Site Map", "Benchmark"}:
                            expect(page.locator(".js-plotly-plot")).to_be_visible(timeout=30000)
                            expect(page.locator(".main-svg").first).to_be_visible(timeout=30000)
                        if section == "Benchmark":
                            expect(page.get_by_text("Ranked by detections", exact=False)).to_be_visible()
                    expect(page.get_by_text("Bilan des tests", exact=True)).to_be_visible()
                    expect(page.locator(".tp-report article")).to_have_count(7)
                    expect(page.locator(".tp-report video").first).to_be_visible()
                    with page.expect_download() as pdf:
                        page.get_by_role("button", name="PDF report").click()
                    assert pdf.value.path().read_bytes().startswith(b"%PDF-")
                    with page.expect_download() as archive:
                        page.get_by_role("button", name="Report + bug evidence (ZIP)").click()
                    import zipfile
                    with zipfile.ZipFile(archive.value.path()) as bundle:
                        assert bundle.read("report.pdf").startswith(b"%PDF-")
                        assert any(name.endswith(".webm") for name in bundle.namelist())
                    with page.expect_download() as download:
                        page.get_by_role("button", name="JSON report").click()
                    assert download.value.suggested_filename == "report.json"
                    import json
                    exported = json.loads(download.value.path().read_text(encoding="utf8"))
                    assert exported["session"]["id"] == run and len(exported["capabilities"]) == 7
                    statuses = {c["name"]: c["status"] for c in exported["capabilities"]}
                    assert statuses.pop("Safe Interactive Exploration") == "inconclusive"
                    assert set(statuses.values()) == {"complete"}
                    assert "7/7 URLs visited" in exported["capabilities"][-1]["progress"]
                    assert all(e["run"] == run for e in exported["events"])
                    assert any(file.stat().st_size > 100 for file in evidence.glob("*.webm"))
                    assert (evidence / "report.html").read_text(encoding="utf-8").startswith("<!doctype html>")
                    drawer = page.locator(".q-drawer")
                    drawer.get_by_text("Settings", exact=True).click()
                    page.get_by_label("Mission time limit (seconds)", exact=True).fill("234")
                    page.get_by_label("Local Ollama model", exact=True).fill("local-model")
                    page.get_by_role("button", name="Save settings").click()
                    expect(page.get_by_text("Settings saved")).to_be_visible()
                    drawer.get_by_text("Agent Workspace", exact=True).click()
                    page.get_by_text("Advanced settings", exact=True).click()
                    expect(page.get_by_label("Time limit (seconds)", exact=True)).to_have_value("234")
                    expect(page.get_by_label("Ollama model (optional)", exact=True)).to_have_value("local-model")
                    page.get_by_role("checkbox", name="Use an isolated Northstar demo fixture").click()
                    start.click()
                    expect(page.get_by_text("Session queued")).to_be_visible()
                    page.get_by_role("button", name="Stop", exact=True).click()
                    expect(page.get_by_text("Requested stop")).to_be_visible()
                    cancelled = completed_run()
                    assert cancelled["id"] != run and cancelled["status"] == "stopped", cancelled
                    assert not errors, errors
                    server_log = (tmp_path / "ui.log").read_text(encoding="utf-8", errors="replace")
                    assert "Traceback" not in server_log, server_log
                finally:
                    browser.close()
        finally:
            process.terminate()
            process.wait(timeout=15)


def test_automatic_authorized_local_labs(tmp_path):
    port, demo = spare_ports()
    database = tmp_path / "testpilot.sqlite"
    env = {**os.environ, "TESTPILOT_PORT": str(port), "TESTPILOT_DEMO_PORT": str(demo), "TESTPILOT_DATA": str(tmp_path)}
    env.pop("PYTEST_CURRENT_TEST", None)
    env["TESTPILOT_STAGING_ORIGINS"] = "https://preview.staging.test"
    target = f"http://127.0.0.1:{port}/"
    with application(documents=True) as (app_url, writes), (tmp_path / "ui.log").open("wb") as log:
        env["TESTPILOT_ISOLATED_ORIGINS"] = app_url.rstrip("/")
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
                    expect(page.get_by_role("radio", name="Automatic Testing")).to_be_checked()
                    page.get_by_role("textbox", name="Website URL").fill(app_url)
                    plan = page.get_by_text(re.compile("^Mission plan -"))
                    expect(plan).to_have_text("Mission plan - Passive Inspection / Site Mapping")
                    expect(page.get_by_role("checkbox", name="I have permission")).to_be_hidden()
                    testing = page.get_by_role("combobox", name="Testing mode")
                    testing.click()
                    page.get_by_role("option", name="Safe Interactive Exploration").click()
                    expect(plan).to_contain_text("Safe Interactive Exploration")
                    expect(plan).not_to_contain_text("Functional Testing")
                    active = page.get_by_role("checkbox", name="I authorize safe interactions")
                    active.click()
                    testing.click()
                    page.get_by_role("option", name="Functional Testing").click()
                    expect(active).not_to_be_checked()
                    expect(page.get_by_role("button", name="Authorize and start")).to_be_disabled()
                    expect(plan).to_contain_text("Functional Testing")
                    active.click()
                    testing.click()
                    page.get_by_role("option", name="Passive Inspection").click()
                    labs = page.get_by_role("checkbox", name="I authorize concurrent reads")
                    labs.click()
                    expect(plan).to_contain_text("Multi-User Testing / Chaos Testing")
                    page.get_by_role("button", name="Authorize and start").click()
                    expect(page.get_by_text("Session queued")).to_be_visible()
                    expect(labs).not_to_be_checked()
                    journal = Store(database)
                    deadline = time.monotonic() + 150
                    while journal.runs()[0]["status"] in ("queued", "running"):
                        assert time.monotonic() < deadline
                        page.wait_for_timeout(500)
                    run = journal.runs()[0]
                    assert run["status"] == "complete", run
                    assert run["config"]["strategy"] == "automatic"
                    assert run["config"]["capabilities"] == ["passive", "multi", "chaos", "map"]
                    assert not writes and not errors
                    page.get_by_role("radio", name="Custom Testing").click()
                    page.get_by_role("button", name="Select All Available").click()
                    for label in ("Functional Testing", "Multi-User Testing", "Chaos Testing", "Site Mapping"):
                        expect(page.get_by_role("checkbox", name=label, exact=True)).to_be_checked()
                    expect(page.get_by_role("checkbox", name="Benchmark", exact=True)).to_be_disabled()
                    expect(labs).not_to_be_checked()
                    for reload_page in (False, True):
                        if reload_page:
                            page.reload()
                        page.get_by_role("button", name="New mission").click()
                        expect(page.get_by_role("textbox", name="Website URL")).to_have_value("")
                        expect(page.get_by_text("Start a new mission or choose a saved session above.")).to_be_visible()
                        expect(page.get_by_text("Mission progress", exact=True)).to_have_count(0)
                        page.get_by_role("combobox", name="Session", exact=True).click()
                        page.get_by_role("option", name=re.compile("Automatic discovery")).click()
                        expect(page.get_by_text("Mission progress", exact=True)).to_be_visible()
                    assert journal.runs()[0]["id"] == run["id"]
                    passive = journal.create(dict(run["config"], capabilities=["passive", "map"]))
                    journal.status(passive, "complete")
                    page.locator(".q-drawer").get_by_text("Multi-User Lab", exact=True).click()
                    expect(page.locator(".h1")).to_have_text("Multi-User Lab")
                    expect(page.locator(".q-field").filter(has_text="Has results")).to_be_visible()
                    page.get_by_role("combobox", name="Session", exact=True).click()
                    page.get_by_role("option", name=re.compile("complete$")).click()
                    expect(page.get_by_text("Multi-User Testing was not selected for this mission.")).to_be_visible()
                    expect(page.get_by_text("Selected tests: Passive Inspection / Site Mapping")).to_be_visible()
                    expect(page.get_by_text("Scenarios", exact=True)).to_have_count(0)
                    page.get_by_role("button", name=re.compile("Has results")).click()
                    expect(page.get_by_text("Concurrent sessions", exact=True)).to_be_visible()
                    expect(page.get_by_text("Concurrent activity", exact=True).first).to_be_visible()
                    assert not errors
                finally:
                    browser.close()
        finally:
            process.terminate()
            process.wait(timeout=15)
