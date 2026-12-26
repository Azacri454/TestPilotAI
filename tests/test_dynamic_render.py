"""Late rendering on a controlled application, without public network access."""
import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from testpilot.model import Config
from testpilot.store import Store
from testpilot.worker import run_worker


def test_delayed_app_and_empty_response(tmp_path):
    class App(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write({
                "/": b"""<main>Loading...</main><script>
                setTimeout(() => document.querySelector('main').innerHTML =
                '<a href="/help">Help</a><button aria-expanded="false" aria-controls="panel">Details</button>'
                + '<section id="panel" hidden>Content</section>', 1900)</script>""",
                "/help": b'<h1>Help</h1><input aria-labelledby="missing-title">',
                "/empty": b'<main></main><script src="https://excluded.example.test/app.js"></script>',
                "/component": b"""<custom-nav></custom-nav><script>
                document.querySelector('custom-nav').attachShadow({mode:'open'}).innerHTML =
                '<a href="/article">Article</a><a href="/delete">Delete</a><button>Menu</button>'</script>""",
                "/article": b'<h1>Article</h1><label for="entry">Name</label><input id="entry" aria-labelledby="missing">'
            }.get(self.path, b""))

    store = Store(tmp_path / "state.sqlite")
    with ThreadingHTTPServer(("127.0.0.1", 0), App) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            site = f"http://localhost:{server.server_port}"

            def run(path):
                cfg = Config(url=site + path, authorized=True, allowed_origin=site,
                             testing_mode="interactive", recording=False, max_tests=8,
                             timeout_ms=5000, max_duration_s=90)
                run_id = store.create(cfg.model_dump(mode="json"))
                asyncio.run(run_worker(store.path, tmp_path / run_id, run_id))
                events = store.events(run_id)
                return [e["data"] for e in events if e["kind"] == "result"], [
                    e["data"] for e in events if e["kind"] == "bug"]

            results, bugs = run("/")
            assert results[0]["controls"], results[0]["actual"]
            assert any(r["scenario"]["url"] == site + "/help" for r in results)
            assert any(r["scenario"]["kind"] == "interaction" for r in results)
            assert {"interaction", "accessible_name"} <= {b["category"] for b in bugs if b["confirmed"]}
            empty, bugs = run("/empty")
            assert empty[0]["passed"] is None and not bugs
            assert "visible content" in empty[0]["actual"]
            assert empty[0]["render"]["excluded_by_origin"] == {"script": 1}
            component, bugs = run("/component")
            assert not bugs
            assert [r["scenario"]["url"] for r in component] == [site + "/component", site + "/article"]
            assert component[0]["controls"][0]["label"] == "Menu"
        finally:
            server.shutdown()
            thread.join()

