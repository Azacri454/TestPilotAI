"""Real read-only worker runs against an isolated site and its repaired version."""
import asyncio
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from testpilot.model import Config
from testpilot.store import Store
from testpilot.worker import run_worker


def test_read_only_document_checks(tmp_path):
    hits = []
    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(("GET", self.path))
            body = """<main><h1>Example</h1><a href="#notes">Notes</a><a href="#top">Top</a>
                      <a href="#/faq">FAQ</a><form id="contact"></form>
                      <label for="code">Code</label><input id="code">
                      <button type="submit" form="contact">Submit</button></main>"""
            if self.path == "/faulty":
                body = body.replace('form="contact"', 'form="absent"') + '<input id="code">'
            else:
                body += '<section id="notes">Notes</section>'
            if self.path == "/unassociated":
                body += '<p>Contact address</p><input type="email" required id="contact-address">'
            if self.path == "/repaired":
                body += '<label for="contact-address">Contact address</label><input type="email" required id="contact-address">'
            body += ('<input required aria-label="Notes"><textarea required hidden></textarea>'
                     '<label>Title<input required></label><input required data-qa-expected="label">')
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body.encode())

        def do_POST(self):
            hits.append(("POST", self.path))
            self.send_error(405)

    store = Store(tmp_path / "db.sqlite")
    with ThreadingHTTPServer(("127.0.0.1", 0), Site) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            origin = f"http://localhost:{server.server_port}"
            for path in ("/faulty", "/unassociated", "/repaired"):
                cfg = Config(url=origin+path, allowed_origin=origin, authorized=True,
                             max_tests=1, max_requests=12, recording=False)
                run = store.create(cfg.model_dump(mode="json"))
                asyncio.run(run_worker(store.path, tmp_path/run, run))
                events = store.events(run)
                result, = [e["data"] for e in events if e["kind"] == "result"]
                bugs = [e["data"] for e in events if e["kind"] == "bug"]
                if path == "/faulty":
                    assert {b["category"] for b in bugs} == {"fragment", "form_owner", "ambiguous_id"}
                    assert all(b["confirmed"] and (tmp_path/run/b["replay_screenshot"]).is_file() for b in bugs)
                elif path == "/unassociated":
                    bug, = bugs
                    assert bug["category"] == "label" and bug["target"] == "#contact-address"
                    assert bug["confirmed"] and (tmp_path/run/bug["replay_screenshot"]).is_file()
                else:
                    assert not bugs and result["passed"]
                assert result["document_checks"]["In-page links"] == 1
                assert result["document_checks"]["Form associations"] == 1
                assert "Document checks" in (tmp_path/run/"report.html").read_text(encoding="utf8")
            assert hits == [("GET", path) for path in (
                "/faulty", "/faulty", "/unassociated", "/unassociated", "/repaired")]
        finally:
            server.shutdown()
            thread.join()

