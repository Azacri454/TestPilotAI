"""Loopback examples for SPA discovery, bounds, and performance."""
import asyncio
import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep, monotonic
from urllib.parse import urlsplit

from playwright.async_api import async_playwright

from testpilot.engine import Engine
from testpilot.model import Config
from testpilot.store import Store
from testpilot.worker import BROWSER_ARGS


@contextmanager
def site(spa, delay=0.32, active=None):
    posted = []
    lock = threading.Lock()
    inflight = 0

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            posted.append(self.path)
            self.send_response(204)
            self.end_headers()

        def do_GET(self):
            nonlocal inflight
            path = urlsplit(self.path).path
            if spa:
                body = """<div id="app"></div><script>
                setTimeout(() => {
                  const current = location.hash || location.pathname;
                  document.querySelector('#app').innerHTML = current === '/' ?
                    '<main><h1>Dispatch</h1><button data-route="/board">Board</button>' +
                    '<span role="link" data-href="#/notices">Notices</span><button id="commit">Commit</button>' +
                    '<button type="button" data-testpilot-safe id="preview">Preview</button></main>' :
                    '<main><h1>Dispatch detail</h1><button data-route="/archive">Archive</button></main>';
                  document.querySelector('#commit')?.addEventListener('click', () => fetch('/commit',{method:'POST'}));
                  document.querySelector('#preview')?.addEventListener('click', () => {
                    history.pushState({}, '', '/preview');
                    document.querySelector('main').innerHTML = '<h1 id="result">Preview ready</h1>';
                  });
                }, 140);
                </script>"""
            elif path == "/":
                body = '<main><h1>Reading room</h1>' + ''.join(
                    f'<a href="/sheet/{i}">Sheet {i}</a>' for i in range(1, 7)) + '</main>'
            else:
                with lock:
                    inflight += 1
                    if active is not None:
                        active.append(inflight)
                try:
                    sleep(delay)
                finally:
                    with lock:
                        inflight -= 1
                body = '<main><h1>Reading sheet</h1></main>'
            payload = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            try:
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/", posted
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


async def drive(chromium, url, directory, engine_options=None, **options):
    directory.mkdir()
    config = Config(url=url, recording=False, max_tests=options.pop("max_tests", 7), **options)
    store = Store(directory / "state.sqlite")
    run = store.create(config.model_dump(mode="json"))
    engine = Engine(chromium, config, store, run, directory, **(engine_options or {}))
    return engine, store, run


async def measure(serial=False):
    timings = []
    async with async_playwright() as playwright:
        chromium = await playwright.chromium.launch(args=BROWSER_ARGS)
        try:
            for spa in (True, False):
                with site(spa) as (url, posted), TemporaryDirectory() as temp:
                    for trial in range(3):
                        engine, _, _ = await drive(chromium, url, Path(temp) / str(trial))
                        if serial:
                            engine.parallel = 1
                        result = await engine.execute()
                        timings.append({"spa": spa, **{key: result[key] for key in
                                        ("tests", "visited", "discovered", "requests", "seconds")}})
                    assert not posted
        finally:
            await chromium.close()
    print(json.dumps(timings))


def test_spa_declared_controls_and_hash_routes_without_clicks(tmp_path):
    async def run():
        with site(True) as (url, posted):
            async with async_playwright() as playwright:
                chromium = await playwright.chromium.launch(args=BROWSER_ARGS)
                try:
                    engine, store, run_id = await drive(chromium, url, tmp_path / "spa")
                    result = await engine.execute()
                    assert set(result["sequence"]) == {"entry", "visit:/board", "visit:/#/notices", "visit:/archive"}
                    assert result["finish_reason"] == "exploration_exhausted"
                    assert result["discovered"] == result["visited"] == 4
                    actions = [event["data"]["name"] for event in store.events(run_id) if event["kind"] == "action"]
                    assert actions and all(action.startswith("Open /") for action in actions)
                    assert not posted
                    workflow = {"name": "Preview", "path": "/", "button": "#preview",
                                "outcome": "#result", "expected_text": "Preview ready"}
                    engine, store, run_id = await drive(chromium, url, tmp_path / "isolated", max_tests=2,
                                                        authorized=True, allowed_origin=url, functional=True,
                                                        workflows=[workflow], scan_mode="deep")
                    await engine.execute()
                    events = store.events(run_id)
                    assert any(event["data"].get("actual") == "Expected text appeared" for event in events
                               if event["kind"] == "result")
                    assert (url, url + "preview") in engine.graph.edges
                    assert engine.graph.nodes[url + "preview"]["status"] is None
                    assert not posted
                finally:
                    await chromium.close()

    asyncio.run(run())


def test_bounded_concurrency_and_mission_cancellation(tmp_path):
    async def run():
        active = []
        with site(False, active=active) as (url, _):
            async with async_playwright() as playwright:
                chromium = await playwright.chromium.launch(args=BROWSER_ARGS)
                try:
                    engine, _, _ = await drive(chromium, url, tmp_path / "parallel", scan_mode="smart")
                    result = await engine.execute()
                    assert result["tests"] == 7
                    assert 1 < max(active) <= 3
                finally:
                    await chromium.close()

        active = []
        with site(False, delay=7, active=active) as (url, _):
            async with async_playwright() as playwright:
                chromium = await playwright.chromium.launch(args=BROWSER_ARGS)
                try:
                    engine, _, _ = await drive(chromium, url + "sheet/1", tmp_path / "stop", timeout_ms=15000)
                    run_task = asyncio.create_task(engine.execute())
                    async with asyncio.timeout(8):
                        while not active:
                            await asyncio.sleep(0.025)
                    stop_time = monotonic()
                    (engine.directory / "stop").touch()
                    result = await asyncio.wait_for(run_task, timeout=5)
                    assert result["finish_reason"] == "stopped"
                    assert monotonic() - stop_time < 5
                    engine, _, _ = await drive(chromium, url + "sheet/1", tmp_path / "timeout",
                                               max_duration_s=1, timeout_ms=15000)
                    result = await asyncio.wait_for(engine.execute(), timeout=5)
                    assert result["finish_reason"] == "mission_timeout"
                finally:
                    await chromium.close()

    asyncio.run(run())


if __name__ == "__main__":
    import sys
    asyncio.run(measure(serial="--serial" in sys.argv[1:]))
