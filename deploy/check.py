"""Authenticated end-to-end check for an operator deployment with a fresh journal."""
import json
import sys
import time
import zipfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def check(url, password, model=""):
    with sync_playwright() as driver:
        browser = driver.chromium.launch()
        anonymous = browser.new_context()
        assert anonymous.request.get(url).status == 401
        context = browser.new_context(http_credentials={"username": "operator", "password": password})
        page = context.new_page()
        page.set_default_timeout(60000)
        page.goto(url)
        assert context.request.get(url, headers={"Origin": "https://example.org"}).status == 403
        expect(page.locator(".h1")).to_have_text("Dashboard", timeout=60000)
        demo = page.get_by_role("link", name="Open demo site").get_attribute("href")
        assert anonymous.request.get(demo).status == 401
        assert context.request.get(demo).ok
        drawer = page.locator(".q-drawer")
        report = page.get_by_role("button", name="JSON report")
        for section in ("Test Cases", "Bug Center", "Multi-User Lab", "Chaos Lab", "Site Map",
                        "Benchmark", "Settings", "Reports", "Agent Workspace"):
            drawer.get_by_text(section, exact=True).click()
            expect(page.locator(".h1")).to_have_text(section, timeout=30000)
            print(section, flush=True)
        page.get_by_role("checkbox", name="Use an isolated Northstar demo fixture").click()
        page.get_by_role("radio", name="Custom Testing").click()
        page.get_by_role("checkbox", name="Functional Testing", exact=True).click()
        page.get_by_text("Advanced settings", exact=True).click()
        page.get_by_role("spinbutton", name="Scenario budget").fill("25")
        if model:
            page.get_by_role("textbox", name="Ollama model (optional)").fill(model)
        page.get_by_role("button", name="Start mission", exact=True).click()
        expect(page.get_by_text("Session queued", exact=True)).to_be_visible(timeout=15000)
        drawer.get_by_text("Reports", exact=True).click()
        deadline = time.monotonic() + 540
        while not report.first.is_visible():
            if time.monotonic() >= deadline:
                raise TimeoutError("No mission report available")
            if page.locator(".h1").inner_text() == "Dashboard":
                drawer.get_by_text("Reports", exact=True).click()
            page.wait_for_timeout(1500)
        def download(label):
            with page.expect_download(timeout=120000) as item:
                page.get_by_role("button", name=label).click()
            if not item.value.url.startswith("blob:"):
                assert anonymous.request.get(item.value.url).status == 401
            print(label, flush=True)
            return item.value.path()

        result = json.loads(download("JSON report").read_text(encoding="utf8"))
        path = url.rstrip("/") + "/evidence/" + result["session"]["id"] + "/report.json"
        assert anonymous.request.get(path).status == 401 and context.request.get(path).ok
        print("Session", result["session"]["status"], flush=True)
        summary = next(event["data"] for event in result["events"] if event["kind"] == "summary")
        assert summary["tests"] > 0
        print("Executed", summary["tests"], "tests", summary.get("finish_reason"), flush=True)
        if model:
            print("Planning", summary.get("ai"), flush=True)
        assert download("HTML report").stat().st_size > 100
        assert download("PDF report").read_bytes().startswith(b"%PDF")
        with zipfile.ZipFile(download("Report + bug evidence (ZIP)")) as archive:
            assert archive.read("report.pdf").startswith(b"%PDF")
        browser.close()


if __name__ == "__main__":
    check(sys.argv[1], Path(sys.argv[2]).read_text().strip(), *sys.argv[3:])
