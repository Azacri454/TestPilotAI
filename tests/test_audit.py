"""Independent local QA targets with known failures and reference behaviors."""
import asyncio
import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from playwright.async_api import async_playwright

from testpilot.engine import Engine
from testpilot.model import Config
from testpilot.store import Store
from testpilot.worker import BROWSER_ARGS

SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20"><rect width="20" height="20"/></svg>'


@contextmanager
def target(name, flawed):
    museum = name == "Museum archive"
    collection = "/exhibit" if museum else "/gallery"

    class Site(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            path = urlsplit(self.path).path
            status, mime = 200, "text/html"
            if path == "/":
                body = (f'<h1>{name}</h1><a href="/docs/intro">Guide</a><a href="/docs/faq">FAQ</a>'
                        f'<a href="/docs/glossary">Glossary</a><a href="{collection}">Collection</a>'
                        '<a href="/account">Account</a><a href="/preview">Preview</a>')
            elif path in {"/docs/intro", "/docs/faq", "/docs/glossary"}:
                body = f"<h1>{path}</h1>"
            elif path == collection:
                cover = ('<picture><source srcset="/cover.svg"><img width="20" height="20" src="/example.svg" '
                         'alt="Cover"></picture>' if museum else '<img width="20" height="20" src="/cover.svg" alt="Cover">')
                body = ('<h1>Collection</h1>' + cover +
                        '<img width="20" height="20" src="/corrupt.svg" alt="Example cover">'
                        '<img width="20" height="20" data-qa-expected="image" src="/example-missing.svg" alt="Example">'
                        '<img width="20" height="20" src="/private.svg" alt="Private">'
                        '<link rel="stylesheet" href="/theme.css"><a href="/item">Selected item</a>'
                        '<a href="/service">Service</a><a href="/intentional">Intentional status</a>'
                        '<a href="/example">Example exception</a>')
                body += ('<button type="button"></button><script>throw new TypeError("Fixture exception")</script>'
                         if flawed else '<button type="button" aria-label="Details"></button>')
            elif path == "/preview":
                required = "" if flawed else "required"
                body = (f'<label>Name <input id="name" {required}></label>'
                        '<button type="button" id="preview" data-testpilot-safe '
                        'onclick="document.querySelector(\'#outcome\').textContent=\'Ready\'">Preview</button>'
                        '<button type="button" id="review" data-testpilot-safe '
                        'onclick="if(document.querySelector(\'#outcome\').textContent===\'Ready\') '
                        'document.querySelector(\'#outcome\').textContent=\'Reviewed\'">Review</button>'
                        '<p id="outcome">Waiting</p>')
            elif path in {"/cover.svg", "/corrupt.svg", "/private.svg", "/example-missing.svg"}:
                mime = "image/svg+xml"
                status = 401 if path == "/private.svg" else 404 if path == "/example-missing.svg" or (
                    flawed and path == "/cover.svg") else 200
                body = "Resource unavailable" if status >= 400 else "invalid SVG" if flawed and path == "/corrupt.svg" else SVG
            elif path == "/theme.css":
                status, mime, body = (404 if flawed else 200), "text/css", "body {}"
            elif path == "/account":
                status, body = 401, "Sign in"
            elif path == "/intentional":
                status, body = 503, "Intentional status example"
            elif path == "/example":
                body = ('<meta name="testpilot-expected" content="javascript"><h1>Example exception</h1>'
                        '<script>throw new Error("Expected example")</script>')
            else:
                status = (404 if path == "/item" else 503) if flawed else 200
                body = "<h1>Details</h1>"
            payload = body.encode()
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(payload)))
            if path == "/intentional":
                self.send_header("X-TestPilot-Expected", "true")
            self.end_headers()
            self.wfile.write(payload)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


async def exercise(chromium, directory, name, flawed, **options):
    with target(name, flawed) as url:
        config = Config(url=url, authorized=True, allowed_origin=url,
                        recording=False, **options.pop("config", {}))
        directory.mkdir()
        store = Store(directory / "state.sqlite")
        run = store.create(config.model_dump(mode="json"))
        summary = await Engine(chromium, config, store, run, directory, **options).execute()
        return summary, store.events(run)


def test_generic_audit_and_functional_contract(tmp_path):
    async def run():
        async with async_playwright() as p:
            browser = await p.chromium.launch(args=BROWSER_ARGS)
            try:
                for index, name in enumerate(("City library", "Museum archive")):
                    for flawed in (True, False):
                        summary, events = await exercise(browser, tmp_path / f"{index}-{flawed}", name, flawed,
                                                         config={"max_tests": 15}, benchmark=True)
                        bugs = [event["data"] for event in events if event["kind"] == "bug"]
                        if flawed:
                            assert all(bug["confirmed"] for bug in bugs), bugs
                            assert {bug["category"] for bug in bugs} == {
                                "image", "resource", "javascript", "accessibility", "http", "link"}
                            assert {bug["target"] for bug in bugs if bug["category"] == "image"} == {
                                "/cover.svg", "/corrupt.svg"}
                        else:
                            assert not bugs
                        assert summary["discovered"] >= 10
                workflow = {"name": "Preview", "path": "/preview", "button": "#preview", "outcome": "#outcome",
                            "expected_text": "Reviewed", "required_field": "#name", "follow_up": ["#review"]}
                for flawed in (True, False):
                    summary, events = await exercise(browser, tmp_path / f"workflow-{flawed}", "Preview test", flawed,
                        config={"functional": True, "workflows": [workflow], "max_tests": 2}, benchmark=True)
                    action = [event["data"]["name"] for event in events if event["kind"] == "action"]
                    assert (bool(summary["confirmed"]), "Click approved button for Preview" in action) == (
                        (True, False) if flawed else (False, True))
            finally:
                await browser.close()
    asyncio.run(run())


def test_bounded_strategy_comparison(tmp_path):
    async def run():
        measurements = []
        async with async_playwright() as p:
            browser = await p.chromium.launch(args=BROWSER_ARGS)
            try:
                for seed in (7, 19):
                    for strategy in ("random", "static", "adaptive"):
                        summary, _ = await exercise(browser, tmp_path / f"{seed}-{strategy}", "City library", True,
                            config={"max_tests": 4, "max_requests": 100}, benchmark=True, seed=seed, strategy=strategy)
                        assert summary["tests"] == 4
                        measurements.append({"seed": seed, "strategy": strategy, **summary})
            finally:
                await browser.close()
        print("AUDIT_BENCHMARK " + json.dumps(measurements))
    asyncio.run(run())
