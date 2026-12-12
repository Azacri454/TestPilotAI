import os
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

from testpilot.controller import ROOT
from testpilot.store import Store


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
    with (tmp_path / "ui.log").open("wb") as log:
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
                    page.get_by_role("button", name="Start mission").click()
                    journal = Store(database)
                    deadline = time.monotonic() + 180
                    runs = journal.runs()
                    while not runs or runs[0]["status"] in {"queued", "running"}:
                        assert time.monotonic() < deadline, (tmp_path / "ui.log").read_text(errors="replace")
                        page.wait_for_timeout(500)
                        runs = journal.runs()
                    run = runs[0]["id"]
                    evidence = tmp_path / "evidence" / run
                    assert runs[0]["status"] == "complete", (evidence / "worker.log").read_text(errors="replace")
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
