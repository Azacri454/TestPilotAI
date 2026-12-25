"""Regression for delayed application content below a long navigation shell."""
import asyncio
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from testpilot.model import Config
from testpilot.store import Store
from testpilot.worker import run_worker


def test_large_navigation_shell(tmp_path):
    hits = []

    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            shell = "<nav>" + '<a href="/">Home</a>' * 150 + "</nav>"
            body = {
                "/": shell + """<main aria-busy="true"></main><script>
                    setTimeout(() => {
                      const main = document.querySelector('main');
                      main.innerHTML = '<button aria-expanded="false">Details</button>' +
                         '<a href="/missing">Guide</a><a href="/missing">More</a>' +
                         '<a href="/delete">Delete</a><a href="https://excluded.example.test/">External</a>';
                      main.setAttribute('aria-busy', 'false');
                    }, 1700)
                    </script>""",
                "/missing": "<h1>Document unavailable</h1>",
                "/busy": '<main aria-busy="true"><button aria-expanded="false">Loading</button></main>'
            }.get(self.path, "")
            self.send_response(404 if self.path == "/missing" else 200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body.encode())

    store = Store(tmp_path / "state.sqlite")
    with ThreadingHTTPServer(("127.0.0.1", 0), Site) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            origin = f"http://localhost:{server.server_port}"
            config = Config(url=origin + "/", authorized=True, allowed_origin=origin,
                            testing_mode="interactive", recording=False, max_tests=6,
                            timeout_ms=5000, max_duration_s=90)
            run = store.create(config.model_dump(mode="json"))
            asyncio.run(run_worker(store.path, tmp_path / run, run))
            events = store.events(run)
            results = [e["data"] for e in events if e["kind"] == "result"]
            findings = [e["data"] for e in events if e["kind"] == "bug"]
            assert any(urlsplit(item["url"]).path == "/missing" for item in results[0]["links"])
            assert any(c["name"] == "Details" for c in results[0]["state"]["controls"])
            assert len(results) == 3
            assert {b["category"] for b in findings if b["confirmed"]} == {"interaction", "link"}
            assert set(hits) == {"/", "/missing"}
            pending = config.model_copy(update={"url": origin + "/busy", "timeout_ms": 1800})
            run = store.create(pending.model_dump(mode="json"))
            asyncio.run(run_worker(store.path, tmp_path / run, run))
            events = store.events(run)
            results = [e["data"] for e in events if e["kind"] == "result"]
            assert len(results) == 1 and results[0]["passed"] is None
            assert "still loading" in results[0]["actual"]
            assert not any(e["kind"] == "bug" for e in events)
        finally:
            server.shutdown()
            thread.join()

