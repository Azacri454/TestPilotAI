import asyncio
import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import pytest
from playwright.async_api import async_playwright

from testpilot.engine import Engine
from testpilot.model import Config
from testpilot.store import Store
from testpilot.worker import BROWSER_ARGS


@contextmanager
def application(flawed=False, documents=False, tab=None):
    writes = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            writes.append(self.path)
            self.send_response(204)
            self.end_headers()

        def do_GET(self):
            if tab is not None:
                reveal = "" if tab == "broken" else "document.getElementById('view').hidden=false"
                body = f"""<button role="tab" aria-selected="false" aria-controls="view"
                    onclick="this.setAttribute('aria-selected','true');{reveal}">View</button>
                    <section role="tabpanel" id="view" hidden>Content</section>"""
            elif self.path == "/sign-in":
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


async def run_site(chromium, directory, mode, flawed=False, documents=False, tab=None):
    directory.mkdir()
    with application(flawed=flawed, documents=documents, tab=tab) as (url, writes):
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


def test_interactive_requires_approval_and_derives_exact_origin():
    url = "https://example.test:8443/start#/view"
    cfg = Config(url=url, authorized=True, testing_mode="interactive")
    assert cfg.allowed_origin == "https://example.test:8443"
    assert cfg.restricted_interaction
    with pytest.raises(ValueError, match="exact website origin"):
        Config(url=url, testing_mode="interactive")
    with pytest.raises(ValueError, match="exact website origin"):
        Config(url=url, authorized=True, allowed_origin="https://example.test", testing_mode="interactive")


def test_functional_mode_still_requires_approved_loopback():
    with pytest.raises(ValueError, match="loopback"):
        Config(url="https://example.test", authorized=True, allowed_origin="https://example.test", testing_mode="functional")
    with pytest.raises(ValueError, match="loopback"):
        Config(url="http://127.0.0.1", testing_mode="functional")

def test_external_read_only_interactions_in_chromium(tmp_path):
    # A real HTTP proxy serves a reserved DNS name without contacting a public application.
    traffic = []
    body = """<!doctype html><title>Community studio</title>
    <main><h1>Community studio</h1>
    <nav><button aria-expanded="false" aria-controls="sections"
      onclick="sections.hidden=!sections.hidden;this.setAttribute('aria-expanded',String(!sections.hidden))">Sections</button>
    <div id="sections" hidden role="menu"><button role="menuitem"
      onclick="history.pushState({}, '', '/program');this.closest('nav').hidden=true;panel.hidden=false">Program</button></div></nav>
    <section hidden id="panel"><div role="tablist"><button role="tab" aria-selected="false"
      onclick="this.setAttribute('aria-selected','true');schedule.hidden=false">Workshops</button></div>
    <button hidden id="schedule" aria-haspopup="dialog"
      onclick="document.querySelector('dialog').showModal()">Open schedule</button></section>
    <dialog aria-label="Schedule"><h2>Workshop schedule</h2><a href="/guide">Read guide</a></dialog>
    <button onclick="fetch('/opaque-get').catch(() => {})">View availability</button>
    <button onclick="fetch('/opaque-post', {method:'POST'}).catch(() => {})">View reservation</button>
    <button onclick="window.open('http://outside.example.test/scope')">Open preview</button>
    <button disabled>Show members</button>
    <button>View opening hours</button>
    <button data-route="/opaque-removal">Delete membership</button>
    <button>Continue</button>
    <select aria-label="Display style" onchange="fetch('/unexpected-change')"><option>A</option><option>B</option></select>
    <select aria-label="Remote view" onfocus="fetch('/unexpected-focus').catch(()=>{})"><option>A</option></select>
    <select aria-label="Payment card"><option>A</option></select>
    <form><select aria-label="Form choice"><option>A</option></select></form>
    <form><input aria-label="Notes"><button type="button" data-route="/opaque-form-route">View selections</button>
      <button formaction="/opaque-submit">Open summary</button></form>
    <a href="http://studio.example.test:81/other-port">Other port</a>
    </main>"""

    class Proxy(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_CONNECT(self):
            if self.path != "studio.example.test:80":
                traffic.append((self.command, self.path, ""))
                self.send_error(403)
                return
            self.send_response(200, "Connection established")
            self.end_headers()
            self.close_connection = False

        def do_GET(self):
            address = urlsplit(self.path)
            traffic.append((self.command, address.netloc or self.headers.get("Host"), address.path))
            if address.path == "/":
                page = body
            elif address.path == "/guide":
                page = "<!doctype html><title>Guide</title><h1>Workshop guide</h1>"
            else:
                self.send_error(404)
                return
            payload = page.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        do_POST = do_GET

    async def run(port):
        async with async_playwright() as playwright:
            chromium = await playwright.chromium.launch(
                args=BROWSER_ARGS, proxy={"server": f"http://127.0.0.1:{port}"})
            try:
                cfg = Config(url="http://studio.example.test/", authorized=True, testing_mode="interactive",
                             max_tests=30, max_duration_s=100, timeout_ms=5000, recording=False)
                store = Store(tmp_path / "journal.sqlite")
                run_id = store.create(cfg.model_dump(mode="json"))
                summary = await Engine(chromium, cfg, store, run_id, tmp_path).execute()
                return summary, store.events(run_id)
            finally:
                await chromium.close()

    with ThreadingHTTPServer(("127.0.0.1", 0), Proxy) as proxy:
        thread = threading.Thread(target=proxy.serve_forever, daemon=True)
        thread.start()
        try:
            summary, events = asyncio.run(run(proxy.server_port))
        finally:
            proxy.shutdown()
            thread.join()

    graphs = [event["data"] for event in events if event["kind"] == "state_graph"]
    assert graphs, (summary, traffic, [event for event in events if event["kind"] == "result"])
    graph = graphs[-1]
    checks = [check for node in graph["nodes"] for check in node["checks"].values()]
    assert {edge["action"] for edge in graph["edges"]} >= {"Sections", "Program", "Workshops", "Open schedule"}, (graph, traffic)
    assert all(edge["source"] != edge["target"] for edge in graph["edges"])
    assert any(node["url"] == "http://studio.example.test/program" and node["dialogs"] for node in graph["nodes"])
    assert not summary["confirmed"], summary
    assert summary["finish_reason"] == "exploration_exhausted", summary
    assert ("GET", "studio.example.test", "/guide") in traffic
    assert set(traffic) <= {("GET", "studio.example.test", "/"), ("GET", "studio.example.test", "/guide")}
    assert any("Display style" in c["name"] and "Selection unchanged" in c.get("outcome", "")
               and c["status"] == "tested" for c in checks)
    assert any("Remote view" in c["name"] and c["status"] == "skipped" for c in checks)
    for label in ("Payment card", "Form choice"):
        assert any(c["name"] == label and c["status"] == "skipped" for c in checks)
    for name in ("View availability", "View reservation", "Open preview"):
        assert any(check["name"] == name and check["status"] == "skipped" and "attempted" in check["outcome"]
                   for check in checks), (name, checks)
    for name in ("Notes", "View selections", "Open summary", "Continue", "Delete membership", "Other port"):
        assert any(check["name"] == name and check["status"] == "skipped" for check in checks), (name, checks)
    assert any(check["name"] == "Show members" and check["status"] == "inaccessible" for check in checks)
    assert any(check["name"] == "View opening hours" and check["status"] == "tested"
               and check["outcome"] == "No observable state change" for check in checks)
    assert any(event["kind"] == "evidence" and (tmp_path / event["data"]["file"]).is_file() for event in events)
    print(json.dumps({key: summary[key] for key in ("seconds", "visited", "state_coverage", "confirmed")}))

def test_selected_tab_requires_its_declared_panel(tmp_path):
    async def test():
        async with async_playwright() as playwright:
            chromium = await playwright.chromium.launch()
            try:
                for tab in ("broken", "working"):
                    summary, events = await run_site(chromium, tmp_path / tab, "interactive", tab=tab)
                    assert summary["checks_conclusive"] >= 1
                    bugs = [e["data"] for e in events if e["kind"] == "bug"]
                    if tab == "broken":
                        assert len(bugs) == 1 and bugs[0]["confirmed"]
                        assert "aria-selected is true" in bugs[0]["actual"]
                    else:
                        assert not bugs
            finally:
                await chromium.close()
    asyncio.run(test())
