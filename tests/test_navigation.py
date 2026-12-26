"""Exercise the production worker without contacting public hosts."""
import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from playwright.async_api import async_playwright

from testpilot.model import Config
from testpilot.store import Store
from testpilot.worker import mission_status, run_worker


def test_worker_navigation(tmp_path):
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            hits.append(self.path)
            if self.path == "/disconnect":
                self.close_connection = True
                return
            if self.path == "/deferred":
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b'<main><a href="/detail">Detail</a></main><script src="/slow"></script>')
                return
            if self.path == "/slow":
                time.sleep(3)
                return
            redirects = {"/start": "next", "/loop": "/loop", "/blocked": "/delete",
                         "/external": f"http://localhost:{self.server.server_port}/escape"}
            if self.path in redirects:
                self.send_response(302)
                self.send_header("Location", redirects[self.path])
                self.end_headers()
                return
            self.send_response(403 if self.path == "/private" else 200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b'<main><a href="/detail">Detail</a></main>')

    async def check(port):
        store = Store(tmp_path / "state.sqlite")
        # Compare the worker against plain Chromium on a controlled loopback
        # document without any third-party scripts or outbound requests.
        async with async_playwright() as pw:
            chromium = await pw.chromium.launch()
            page = await chromium.new_page()
            response = await page.goto(f"http://127.0.0.1:{port}/start")
            assert response.status == 200 and page.url.endswith("/next")
            assert await page.get_by_role("link").count() == 1
            await chromium.close()
        hits.clear()
        errors = []
        for path, expected in [("disconnect", "network"), ("start", ""), ("external", "origin"),
                               ("loop", "loop"), ("blocked", "read-only"), ("private", "restricted"), ("slow", "timeout"), ("deferred", "partial")]:
            config = Config(url=f"http://127.0.0.1:{port}/{path}", recording=False,
                            timeout_ms=1500 if path in {"slow", "deferred"} else 5000)
            run = store.create(config.model_dump(mode="json"))
            directory = tmp_path / run
            await run_worker(store.path, directory, run)
            doc = json.loads((directory / "report.json").read_text(encoding="utf-8"))
            status = doc["session"]["status"]
            entry = next(e["data"] for e in doc["events"] if e["kind"] == "result")
            summary = next(e["data"] for e in doc["events"] if e["kind"] == "summary")
            if path == "deferred":
                ok = (status == "partial" and entry.get("partial_document") is True
                      and entry["passed"] is None and summary["tests"] == summary["visited"] == 2
                      and not summary["confirmed"] and (directory / entry["screenshot"]).is_file())
            elif path == "private":
                ok = (status == "inconclusive" and summary["finish_reason"] == "entry_restricted"
                      and expected in entry["actual"] and not summary["confirmed"] and not summary["visited"]
                      and entry["passed"] is None and summary["tests"] == 1)
            elif expected:
                if path == "external":
                    assert f"Destination origin: http://localhost:{port}" in entry["actual"]
                    assert "/escape" not in hits
                ok = (status == "error" and summary["finish_reason"] == "entry_failed"
                      and expected in entry["actual"].lower() and entry["passed"] is None
                      and not summary["visited"] and not summary["confirmed"] and not entry.get("screenshot"))
            else:
                graph = [e["data"] for e in doc["events"] if e["kind"] == "graph"][-1]
                codes = {n["url"].rsplit("/", 1)[-1]: n.get("status") for n in graph["nodes"]}
                ok = (codes == {"start": 302, "next": 200, "detail": 200}
                      and status == "complete" and "/detail" in hits and entry["passed"] is True
                      and (directory / entry["screenshot"]).read_bytes().startswith(b"\x89PNG"))
            if not ok:
                errors.append((path, status, entry["actual"], summary["finish_reason"]))
        assert "/escape" not in hits and "/delete" not in hits
        assert not errors, errors

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            asyncio.run(check(server.server_port))
        finally:
            server.shutdown()


def test_archived_failed_entry_is_not_a_success(tmp_path):
    store = Store(tmp_path / "state.sqlite")
    run = store.create({})
    store.add(run, "summary", visited=0, tests=1, inconclusive=1, sequence=["entry"],
              finish_reason="exploration_exhausted")
    store.status(run, "complete")
    assert store.runs()[0]["status"] == "error"
    with store.connection() as db:
        assert db.execute("SELECT status FROM runs").fetchone()[0] == "complete"


def test_mission_outcomes():
    mixed = dict(tests=3, inconclusive=1, unresolved_visits=1)
    assert mission_status("exploration_exhausted", mixed) == "partial"
    assert mission_status("request_budget", mixed) == "partial"
    assert mission_status("scenario_budget", mixed) == "partial"
    no_checks = dict(tests=4, inconclusive=3, failed=0, testing_mode="functional", checks_conclusive=0)
    assert mission_status("exploration_exhausted", no_checks) == "inconclusive"
    assert mission_status("mission_timeout", no_checks) == "timed_out"
    assert mission_status("mission_timeout", mixed) == "timed_out"
    assert mission_status("stopped", mixed) == "stopped"
    assert mission_status("exploration_exhausted", dict(tests=1, inconclusive=1)) == "inconclusive"
