"""A disposable staging origin. The test proxy serves only the reserved test host."""
import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import pytest
from playwright.async_api import async_playwright

from testpilot import worker
from testpilot.model import Config, staging_origins
from testpilot.store import Store

SITE = "http://preview.staging.test"
POLICY = "TESTPILOT_STAGING_ORIGINS"


def staging_config(**changes):
    return Config(**dict({"url": SITE + "/", "authorized": True, "allowed_origin": SITE,
                          "testing_mode": "functional", "staging_approval": SITE,
                          "recording": False, "max_duration_s": 120, "max_tests": 24,
                          "max_requests": 70}, **changes))


def test_independent_deployment_policy_and_consent(monkeypatch):
    monkeypatch.delenv(POLICY, raising=False)
    assert Config(url=SITE, authorized=True, allowed_origin=SITE).testing_mode == "passive"
    with pytest.raises(ValueError, match="allowlisted"):
        staging_config()
    monkeypatch.setenv(POLICY, f"{SITE}/path,*.staging.test,{SITE}:81,https://preview.staging.test")
    with pytest.raises(ValueError):
        staging_config()
    monkeypatch.setenv(POLICY, SITE + "/")
    assert staging_origins() == {SITE}
    assert staging_config().restricted_interaction
    for changes in ({"staging_approval": ""}, {"authorized": False}, {"allowed_origin": SITE + ":84"},
                    {"staging_approval": SITE + ":81"}, {"functional": True},
                    {"url": SITE + ".other/", "allowed_origin": SITE + ".other"},
                    {"testing_mode": "passive"}):
        with pytest.raises(ValueError):
            staging_config(**changes)


@pytest.mark.parametrize("asset_noise,concurrent,crowded", [
    (False, False, False), (True, False, False), (False, True, False), (True, True, False),
    pytest.param(False, False, True, id="blocked-then-continue")])
def test_staging_worker(monkeypatch, tmp_path, asset_noise, concurrent, crowded):
    traffic = []
    body = """<!doctype html><meta name="viewport" content="width=device-width">
    <main><h1>Preview</h1>
    <a href="/guide">Guide</a><a href="/payment">Go</a>
    <a href="http://elsewhere.test/">Outside</a>
    <button aria-expanded="false">Details</button>
    <button aria-expanded="false" aria-controls="info" onclick="this.setAttribute('aria-expanded',String(this.getAttribute('aria-expanded')!=='true'));
        document.getElementById('info').hidden=!document.getElementById('info').hidden">Show help</button>
    <section id="info" hidden>Help content</section>
    <button aria-expanded="false" onclick="fetch('/opaque',{method:'POST'})">Open preview</button>
    <button aria-expanded="false" onclick="fetch('/write')">Pay now</button>
    <form method="post" action="/submit">
    <label>Contact email<input type="email" required></label>
    <button>Submit</button></form>
    <form action="/payment"><label>Billing card<input autocomplete="cc-number" required></label>
    <button>Submit</button></form>
    <form action="/unsafe"><label>Search text<input required type="email"
       oninput="fetch('/change',{method:'POST'})"></label></form>
    </main>"""
    guide = "<main><h1>Guide</h1></main>"
    if asset_noise:
        # Neither loading an image nor a viewport change may send traffic offline.
        body += """<script>
        function lazyImage(){ new Image().src='/deferred.png'; }
        document.addEventListener('input',lazyImage);
        document.addEventListener('click',lazyImage);
        </script>"""
        guide = """<meta name="viewport" content="width=device-width">
        <main style="min-width:580px"><h1>Guide</h1>
        <button aria-controls="panel" aria-expanded="false"
          onclick="this.setAttribute('aria-expanded','true')">Show panel</button>
        <div id="panel" hidden>Still hidden</div></main>
        <script>window.onresize=()=>{new Image().src='/mobile.png'}</script>"""

    if crowded:
        body = """<!doctype html><meta charset="utf-8"><main>
        <label>سؤال للتحقق من انك لست روبوت<input required></label>
        <label>Filter<input type="email" required oninput="fetch('/change',{method:'POST'})"></label>
        <label>Other filter<input type="email" required></label>
        </main>""" + "".join(f'<a href="/item/{i}">Page {i}</a>' for i in range(329))

    class Preview(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_CONNECT(self):
            if self.path != "preview.staging.test:80":
                traffic.append(("CONNECT", self.path, ""))
                self.send_error(403)
                return
            self.send_response(200, "Connection established")
            self.end_headers()
            self.close_connection = False

        def do_GET(self):
            address = urlsplit(self.path)
            traffic.append((self.command, address.netloc or self.headers.get("Host"), address.path))
            payload = (body if address.path == "/" else guide).encode()
            self.send_response(503 if concurrent and asset_noise and len(traffic) % 3 == 0 else 200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        do_POST = do_PUT = do_DELETE = do_GET

    monkeypatch.delenv(POLICY, raising=False)
    store = Store(tmp_path / "staging.sqlite")
    key = store.issue_admin_key()
    grants = store.manage_staging(key, "register", SITE, confirmed=True)
    config = Config.model_validate(
        dict(url=SITE + "/", allowed_origin=SITE, authorized=True, testing_mode="functional",
             staging_approval=SITE, staging_revision=grants[SITE], recording=False,
             max_duration_s=120, max_tests=4 if crowded else 24, max_requests=70),
        context={"staging_grants": Store(store.path).staging_grants()})
    spec = dict(config.model_dump(mode="json"), capabilities=["passive", "interactive", "functional", "map"])
    if concurrent:
        grants = store.manage_staging(key, "allow_multi", SITE, confirmed=True)
        spec.update(capabilities=["multi"], testing_mode="passive", staging_approval="",
                    concurrent_approval=SITE, lab_origin=SITE, staging_revision=grants[SITE], users=3)
    run = store.create(spec)
    directory = tmp_path / run
    with ThreadingHTTPServer(("127.0.0.1", 0), Preview) as proxy:
        thread = threading.Thread(target=proxy.serve_forever, daemon=True)
        thread.start()

        async def launch(stack, config):
            pw = await stack.enter_async_context(async_playwright())
            return await pw.chromium.launch(args=worker.BROWSER_ARGS,
                proxy={"server": f"http://127.0.0.1:{proxy.server_port}"})

        monkeypatch.setattr(worker, "start_chromium", launch)
        try:
            asyncio.run(worker.run_worker(store.path, directory, run))
        finally:
            proxy.shutdown()
            thread.join()

    report = json.loads((directory / "report.json").read_text(encoding="utf-8"))
    def rows(kind):
        return [e["data"] for e in report["events"] if e["kind"] == kind]

    summary = rows("summary")[-1]
    results = rows("result")
    print("Staging", run, report["session"]["status"], summary["tests"], summary["visited"],
          summary["requests"], len(traffic), len(list(directory.glob("*.png"))), summary["confirmed"])
    if crowded:
        assert summary["tests"] == len(results) == 4
        assert results[1]["interaction_status"] == "skipped"
        assert "Blocked" in results[1]["actual"]
        assert results[1]["scenario"]["title"] == "Filter"
        assert results[1]["blocked_request"] == "POST fetch"
        assert results[1]["expected"]
        assert results[2]["scenario"]["kind"] == "layout_check" and results[2]["passed"] is True
        assert len({r["scenario"]["key"] for r in results}) == 4
        assert all(method == "GET" and path != "/change" for method, _, path in traffic)
        assert not summary["confirmed"]
        return
    assert report["session"]["status"] == "complete", results
    if concurrent:
        assert [r["scenario"]["kind"] for r in results] == ["visit", "multi"]
        if asset_noise:
            assert results[-1]["passed"] is False and "503" in results[-1]["actual"]
            assert len(rows("bug")) == 1 and rows("bug")[0]["confirmed"]
            assert rows("bug")[0]["scenario_key"] == "concurrent-read"
            assert traffic == [("GET", "preview.staging.test", "/")] * 7
            assert summary["requests"] == 7
            return
        assert results[-1]["passed"] and results[-1]["actual"] == "Independent sessions HTTP [200, 200, 200]"
        assert sorted(r["user"] for r in rows("participant") if r["status"] == "HTTP 200") == [1, 2, 3]
        assert traffic == [("GET", "preview.staging.test", "/")] * 4
        assert summary["requests"] == 4
        assert (directory / results[-1]["screenshot"]).is_file()
        assert not rows("bug")
        return
    assert len(report["capabilities"]) == 4
    assert len(rows("phase_summary")) == 1
    assert all(r["phase"] == "explore" for r in results)
    assert set(traffic) == {("GET", "preview.staging.test", p) for p in ("/", "/guide")}
    assert summary["requests"] == len(traffic) <= config.max_requests
    assert summary["visited"] == 2 and len(results) == summary["tests"] <= config.max_tests
    by_name = {r["scenario"]["title"]: r for r in results}
    assert by_name["Contact email"]["passed"] is True
    assert {obs["condition"] for obs in by_name["Contact email"]["validation"]} == {"valueMissing", "typeMismatch"}
    assert by_name["Show help"]["passed"] is True
    assert by_name["Open preview"]["passed"] is None
    assert by_name["Search text"]["passed"] is None
    assert all(by_name[name]["interaction_status"] == "skipped" for name in ("Search text", "Open preview"))
    assert not {"Pay now", "Billing card", "Submit"} & by_name.keys()
    assert any(r["scenario"]["kind"] == "layout_check" and r["passed"] is True for r in results)
    bugs = rows("bug")
    targets = {b["target"]: b for b in bugs}
    expected = {"Details", "Mobile viewport", "Show panel"} if asset_noise else {"Details"}
    assert targets.keys() == expected and len(bugs) == len(expected), bugs
    assert any("Activate Details" in step for step in targets["Details"]["steps"])
    if asset_noise:
        assert "remains hidden" in targets["Show panel"]["actual"]
        assert by_name["Contact email"]["blocked_assets"]["image"] >= 1
        assert by_name["Details"]["blocked_assets"]["image"] >= 1
        assert any(r.get("blocked_assets", {}).get("image") and r.get("viewport") for r in results)
    for bug in bugs:
        assert bug["confirmed"]
        for name in ("screenshot", "replay_screenshot"):
            assert (directory / bug[name]).read_bytes().startswith(b"\x89PNG")
    assert key not in (directory / "report.json").read_text(encoding="utf8")
    store.manage_staging(key, "remove", SITE, confirmed=True)
    revoked = store.create(spec)
    with pytest.raises(ValueError, match="allowlisted"):
        asyncio.run(worker.run_worker(store.path, tmp_path / revoked, revoked))
    assert next(r for r in store.runs() if r["id"] == revoked)["status"] == "error"



def test_admin_policy_and_live_revocation(tmp_path, monkeypatch):
    from testpilot.browser import Browser
    from testpilot.controller import Controller

    monkeypatch.setenv(POLICY, SITE)
    controller = Controller(tmp_path)
    store = controller.store
    cfg = staging_config()
    browser = Browser(None, cfg, tmp_path, None, staging_policy=store.staging_grants)
    assert browser.approved()
    with pytest.raises(ValueError):
        store.manage_staging("", "remove", SITE, confirmed=True)
    key = store.issue_admin_key()
    with pytest.raises(ValueError):
        store.issue_admin_key()
    with pytest.raises(ValueError):
        store.manage_staging(key, "remove", SITE)
    with pytest.raises(ValueError):
        store.manage_staging("wrong", "remove", SITE, confirmed=True)
    assert browser.approved()
    for invalid in [SITE + "/path", SITE + "?x=1", SITE + "#view", "https://*.example.test",
                    "http://a:b@staging.test", "http://127.0.0.1", "https://a.test,https://b.test"]:
        with pytest.raises(ValueError):
            store.manage_staging(key, "register", invalid, confirmed=True)
    store.manage_staging(key, "remove", SITE, confirmed=True)
    assert SITE not in Store(store.path).staging_grants()
    assert not browser.approved()
    with pytest.raises(ValueError):
        controller.start(cfg)
    revision = store.manage_staging(key, "register", SITE, confirmed=True)[SITE]
    assert revision and not browser.approved()
    assert not store.runs()
    assert Store(store.path).manage_staging(key)[SITE] == revision
    new_key = store.issue_admin_key(rotate=True)
    with pytest.raises(ValueError):
        store.manage_staging(key)
    assert store.manage_staging(new_key)[SITE] == revision
    assert new_key.encode() not in store.path.read_bytes()


def test_revocation_stops_paused_engine_without_navigation(tmp_path, monkeypatch):
    from testpilot.engine import Engine

    monkeypatch.delenv(POLICY, raising=False)
    store = Store(tmp_path / "live.sqlite")
    admin = Store(store.path)
    key = admin.issue_admin_key()
    grants = admin.manage_staging(key, "register", SITE, confirmed=True)
    cfg = Config.model_validate(
        dict(url=SITE, allowed_origin=SITE, authorized=True, testing_mode="functional",
             staging_approval=SITE, staging_revision=grants[SITE]),
        context={"staging_grants": store.staging_grants()})
    run = store.create(cfg.model_dump(mode="json"))
    directory = tmp_path / run
    directory.mkdir()
    (directory / "pause").touch()

    async def observe():
        engine = Engine(None, cfg, store, run, directory)
        task = asyncio.create_task(engine.execute())
        await asyncio.sleep(0.25)
        assert not task.done()
        admin.manage_staging(key, "remove", SITE, confirmed=True)
        admin.manage_staging(key, "register", SITE, confirmed=True)
        result = await asyncio.wait_for(task, 5)
        assert result["finish_reason"] == "approval_revoked"
        assert worker.mission_status(result["finish_reason"], result) == "stopped"
        assert result["requests"] == result["tests"] == 0

    asyncio.run(observe())


def test_multi_needs_separate_grant_and_live_consent(tmp_path):
    from testpilot.mission import schedule
    store = Store(tmp_path / "multi.db")
    key = store.issue_admin_key()
    grants = store.manage_staging(key, "register", SITE, confirmed=True)
    spec = dict(url=SITE + "/", allowed_origin=SITE, authorized=True, concurrent_approval=SITE,
                staging_revision=grants[SITE], capabilities=["multi"], lab_origin=SITE)
    def validate():
        return Config.model_validate(spec, context={"staging_grants": store.staging_grants()})
    with pytest.raises(ValueError):
        validate()
    with pytest.raises(ValueError):
        store.manage_staging("wrong", "allow_multi", SITE, confirmed=True)
    with pytest.raises(ValueError):
        store.manage_staging(key, "allow_multi", SITE)
    spec["staging_revision"] = store.manage_staging(key, "allow_multi", SITE, confirmed=True)[SITE]
    config = validate()
    assert schedule(config, spec) == [("multi", 2, 1)]
    for changes in (dict(lab_origin=""), dict(lab_origin=SITE+":81"), dict(capabilities=["multi", "chaos"]),
                    dict(capabilities=["multi", "benchmark"]), dict(capabilities=["passive"])):
        with pytest.raises(ValueError):
            schedule(config, {**spec, **changes})
    assert schedule(config, dict(spec, strategy="automatic", capabilities=["passive", "multi", "map"]))[-1][0] == "multi"
    store.manage_staging(key, "disable_multi", SITE, confirmed=True)
    with pytest.raises(ValueError):
        config.require_staging_approval(store.staging_grants())
    store.manage_staging(key, "allow_multi", SITE, confirmed=True)
    with pytest.raises(ValueError):
        validate()
