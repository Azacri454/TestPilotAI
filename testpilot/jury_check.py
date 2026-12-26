"""Browser preflight for the local and public jury origins."""
import argparse
import os
import time

import httpx
from playwright.sync_api import sync_playwright, expect


def check(url, mission=False):
    if not __debug__:
        raise RuntimeError("Preflight requires Python assertions")
    direct = os.getenv("TESTPILOT_DIRECT") == "1"
    password = os.environ.pop("JURY_PASSWORD")
    with httpx.Client(base_url=url, trust_env=False, timeout=20) as client:
        for path in ["/admin", "/evidence/report.json", "/_nicegui_ws/socket.io/?transport=polling&EIO=4"]:
            assert client.get(path).status_code == 401, path
        assert client.post("/login", headers={"Origin": url}, data={"password": "wrong"}).status_code == (404 if direct else 401)
        assert client.post("/login", headers={"Origin": "https://invalid.example"}).status_code == 403
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for width in (390, 1366):
            page = browser.new_page(viewport={"width": width, "height": 850})
            page.goto(url)
            if not direct:
                expect(page.locator("input")).to_be_visible()
                assert page.evaluate("""() => new Promise(resolve => {
                    let s = new WebSocket(location.origin.replace('http','ws') + '/_nicegui_ws/socket.io/?transport=websocket&EIO=4');
                    s.onerror = () => resolve(true); s.onopen = () => { s.close(); resolve(false) };
                    setTimeout(() => resolve(false), 8000)
                })""")
                page.on("response", lambda r: print(r.status, r.url, flush=True) if r.status >= 400 else None)
                page.fill("input", password)
                page.click("button")
            page.wait_for_function("window.did_handshake === true", timeout=30000)
            expect(page.locator(".h1")).to_have_text("Dashboard", timeout=20000)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert page.request.get(url + "/admin").status == 404
            if mission and width == 1366:
                drawer = page.locator(".q-drawer")
                prior = None
                for section in ("Test Cases", "Bug Center", "Multi-User Lab", "Chaos Lab", "Site Map",
                                "Benchmark", "Settings", "Reports", "Agent Workspace"):
                    drawer.get_by_text(section, exact=True).click(timeout=30000)
                    expect(page.locator(".h1")).to_have_text(section, timeout=30000)
                    if section == "Reports":
                        existing = page.get_by_role("link", name="JSON report")
                        if existing.count():
                            prior = existing.get_attribute("href")
                    if section == "Settings":
                        expect(page.get_by_text("Read-only", exact=True)).to_be_visible()
                expect(page.get_by_role("checkbox", name="Use an isolated Northstar demo fixture")).to_be_disabled()
                page.get_by_role("radio", name="Custom Testing").click()
                page.get_by_role("checkbox", name="Site Mapping").click()
                page.get_by_text("Advanced settings", exact=True).click()
                page.get_by_role("spinbutton", name="Scenario budget").fill("6")
                page.get_by_role("button", name="Start mission", exact=True).click()
                expect(page.get_by_text("Session queued", exact=True)).to_be_visible(timeout=15000)
                drawer.get_by_text("Reports", exact=True).click()
                link = page.get_by_role("link", name="JSON report")
                deadline = time.monotonic() + 540
                while not link.is_visible() or link.get_attribute("href") == prior:
                    if time.monotonic() > deadline:
                        raise TimeoutError("New report unavailable")
                    if page.locator(".h1").inner_text() == "Dashboard":
                        drawer.get_by_text("Reports", exact=True).click()
                    page.wait_for_timeout(1500)
                path = link.get_attribute("href")
                response = page.request.get(url + path)
                assert response.ok, (path, response.status)
                report = response.json()
                prefix = path.rsplit("/", 1)[0] + "/"
                summary = next(e["data"] for e in report["events"] if e["kind"] == "summary")
                print(summary["ai"], flush=True)
                assert summary["ai"]["accepted"] > 0, "No verified Ollama plan"
                assert summary["tests"] > 1
                shot = next(e["data"]["file"] for e in report["events"]
                            if e["kind"] == "evidence" and e["data"]["file"].endswith(".png"))
                for name in ("report.html", "report.json", shot):
                    target = url + prefix + name
                    response = page.request.get(target)
                    assert response.ok and response.body()
                    assert httpx.get(target, trust_env=False, timeout=20).status_code == 401
                assert response.body().startswith(b"\x89PNG")
                print("Validated all ten sections and mission", report["session"]["id"], flush=True)
            page.close()
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("--mission", action="store_true")
    args = parser.parse_args()
    check(args.url, args.mission)
    print("Jury checks passed")
