import asyncio
import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from playwright.async_api import async_playwright

from testpilot.engine import Engine
from testpilot.model import Config
from testpilot.store import Store
from testpilot.worker import BROWSER_ARGS


@contextmanager
def application(flawed=False, documents=False):
    writes = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            writes.append(self.path)
            self.send_response(204)
            self.end_headers()

        def do_GET(self):
            if self.path == "/sign-in":
                body = """<label>Account <input id="account" type="email"></label>
                    <label>Passphrase <input id="phrase" type="password"></label>
                    <button id="enter" type="button" data-testpilot-safe
                    onclick="document.querySelector('output').textContent=
                    document.querySelector('#account').value.endsWith('.invalid') &&
                    document.querySelector('#phrase').value.length > 8 ? 'Fictional session ready' : 'Rejected'">
                    Test sign-in</button><output>Waiting</output>"""
            elif documents:
                body = ('<h1>Library</h1><a href="/reference">Reference</a>' if self.path == "/"
                        else '<h1>Reference guide</h1><a href="/">Library</a>')
            else:
                width = ' style="width: 760px"' if flawed else ''
                listener = "" if flawed else "document.querySelector('dialog').showModal();"
                body = f'''<main{width}>
                <h1>Observatory</h1>
                <button type="button" aria-haspopup="dialog" onclick="{listener}">Open details</button>
                <dialog aria-label="Details"><h2>Star catalog</h2>
                <button type="button" onclick="this.closest('dialog').close()">Close</button></dialog>
                <nav aria-label="View">
                <label>Section <select onchange="document.querySelector('output').textContent=this.value">
                    <option>Night</option><option>Day</option>
                </select></label>
                <button type="button" role="tab" aria-selected="false"
                 onclick="this.setAttribute('aria-selected','true');document.querySelector('output').textContent='Charts'">Charts</button>
                </nav>
                <details><summary>Background</summary><p>Sky notes</p></details>
                <output>Night sky</output>
                <form method="post"><label>Email <input type="email" required></label>
                <button>Send request</button></form></main>'''
            payload = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/", writes
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


async def run_site(chromium, directory, mode, flawed=False, documents=False):
    directory.mkdir()
    with application(flawed=flawed, documents=documents) as (url, writes):
        cfg = Config(url=url, authorized=True, allowed_origin=url, testing_mode=mode,
                     max_tests=16, max_duration_s=120, timeout_ms=10000, recording=False)
        store = Store(directory / "journal.sqlite")
        run = store.create(cfg.model_dump(mode="json"))
        summary = await Engine(chromium, cfg, store, run, directory, benchmark=True).execute()
        assert not writes
        return summary, store.events(run)


def test_passive_and_stateful_modes_on_independent_references(tmp_path):
    async def test():
        async with async_playwright() as playwright:
            chromium = await playwright.chromium.launch()
            try:
                documents, _ = await run_site(chromium, tmp_path / "docs", "passive", documents=True)
                passive, _ = await run_site(chromium, tmp_path / "passive", "passive")
                safe, _ = await run_site(chromium, tmp_path / "safe", "interactive")
                assert not safe["confirmed"] and safe["state_coverage"]["transitions"] > 0
                assert not safe["state_coverage"]["functional"]["tested"]
                reference, events = await run_site(chromium, tmp_path / "correct", "functional")
                assert (documents["visited"], passive["visited"]) == (2, 1)
                assert passive["state_coverage"]["states"] == 1 and not passive["confirmed"]
                assert reference["visited"] == 1 and reference["state_coverage"]["states"] >= 5
                assert not reference["confirmed"], reference
                nodes = [event["data"] for event in events if event["kind"] == "state_graph"][-1]
                assert len({node["url"] for node in nodes["nodes"]}) == 1
                actions = [event["data"]["name"] for event in events if event["kind"] == "action"]
                assert any(name.startswith("Choose ") for name in actions)
                assert "Activate Open details" in actions
                assert any(name.startswith("Check typeMismatch") for name in actions)
                assert reference["state_coverage"]["functional"]["tested"] >= 2
                assert reference["state_coverage"]["interactions"]["skipped"] >= 1
                print(json.dumps({name: {key: row[key] for key in ("seconds", "visited", "confirmed", "state_coverage")}
                                  for name, row in (("documents", documents), ("passive", passive), ("interactive", safe), ("reference", reference))}))
            finally:
                await chromium.close()
    asyncio.run(test())


def test_dialog_and_responsive_findings_are_replayed(tmp_path):
    async def test():
        async with async_playwright() as playwright:
            chromium = await playwright.chromium.launch()
            try:
                summary, events = await run_site(chromium, tmp_path / "broken", "functional", flawed=True)
                bugs = [event["data"] for event in events if event["kind"] == "bug"]
                assert len(summary["confirmed"]) >= 2
                assert {bug["category"] for bug in bugs if bug["confirmed"]} == {"interaction", "layout"}
                assert all(bug["confirmed"] for bug in bugs)
                assert summary["state_coverage"]["interactions"]["untested"] > 0
                print(json.dumps({key: summary[key] for key in ("seconds", "visited", "state_coverage", "confirmed")}))
            finally:
                await chromium.close()
    asyncio.run(test())


def test_opted_in_authentication_workflow_uses_fictional_fields(tmp_path):
    async def test():
        with application() as (url, writes):
            async with async_playwright() as playwright:
                chromium = await playwright.chromium.launch()
                try:
                    contract = {"name": "Fictional sign-in", "path": "/sign-in", "button": "#enter",
                                "outcome": "output", "expected_text": "Fictional session ready",
                                "fictional_fields": [{"selector": "#account", "sample": "email"},
                                                     {"selector": "#phrase", "sample": "password"}]}
                    cfg = Config(url=url, authorized=True, allowed_origin=url, functional=True,
                                 testing_mode="functional", workflows=[contract], max_tests=3, recording=False)
                    store = Store(tmp_path / "fixture.sqlite")
                    run = store.create(cfg.model_dump(mode="json"))
                    await Engine(chromium, cfg, store, run, tmp_path, benchmark=True).execute()
                    events = store.events(run)
                    assert any(event["kind"] == "result" and event["data"]["scenario"]["kind"] == "workflow"
                               and event["data"]["passed"] is True for event in events)
                    assert not writes
                finally:
                    await chromium.close()
    asyncio.run(test())


@pytest.mark.parametrize("mode", ("interactive", "functional"))
def test_stateful_modes_require_approved_loopback(mode):
    with pytest.raises(ValueError, match="loopback"):
        Config(url="https://example.test", authorized=True, allowed_origin="https://example.test", testing_mode=mode)
    with pytest.raises(ValueError, match="loopback"):
        Config(url="http://127.0.0.1", testing_mode=mode)
