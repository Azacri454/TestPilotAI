import asyncio
from contextlib import ExitStack

from playwright.async_api import async_playwright

from testpilot.browser import Browser
from testpilot.demo import BUGS, fixture
from testpilot.engine import Engine
from testpilot.model import Config
from testpilot.store import Store
from testpilot.worker import BROWSER_ARGS, benchmark


def test_seeded_and_reference_browser_workflows(tmp_path):
    async def test():
        async with async_playwright() as playwright:
            chromium = await playwright.chromium.launch(args=BROWSER_ARGS)
            try:
                for bugs, expected in ((BUGS, {"discount", "order", "stock", "validation", "reservation", "offline", "session_expiry"}),
                                       ((), set())):
                    with fixture(bugs) as (url, state):
                        config = Config(url=url, mission="Prioritize checkout inventory and room bookings",
                                        max_tests=20, recording=False)
                        store = Store(tmp_path / "testpilot.sqlite")
                        run = store.create(config.model_dump(mode="json"))
                        directory = tmp_path / run
                        directory.mkdir()
                        summary = await Engine(chromium, config, store, run, directory, state).execute()
                        events = store.events(run)
                        assert set(summary["confirmed"]) == expected, summary
                        inconclusive = [event["data"] for event in events if event["kind"] == "result"
                                        and event["data"].get("passed") is None]
                        assert not inconclusive, inconclusive
                        assert summary["chaos_samples"] == 5
                        assert summary["coverage"] == 100
                        assert any(event["kind"] == "participant" for event in events)
                        assert len(list(directory.glob("*.png"))) >= summary["tests"]
                        if bugs:
                            discount = next(event["data"] for event in events if event["kind"] == "bug"
                                            and event["data"]["key"] == "discount")
                            assert discount["actual"] == 40
                            assert discount["reduced"] == ["catalog", "add", "discount"]
            finally:
                await chromium.close()
    asyncio.run(test())


def test_scope_blocks_cross_origin_browser_requests(tmp_path):
    async def test():
        with ExitStack() as stack:
            url, source = stack.enter_context(fixture(()))
            other, state = stack.enter_context(fixture(()))
            async with async_playwright() as playwright:
                chromium = await playwright.chromium.launch(args=BROWSER_ARGS)
                try:
                    browser = Browser(chromium, Config(url=url, mission="Discover"), tmp_path, lambda *_a, **_kw: None)
                    async with browser.session("scope", capture=False) as page:
                        await browser.goto(page, url)
                        await page.evaluate("(url) => fetch(url).catch(() => null)", other)
                        await page.evaluate("() => fetch('/reserve', {method: 'POST'}).catch(() => null)")
                        await page.evaluate("() => fetch('/session/expire?action=delete').catch(() => null)")
                        links, controls = await browser.inspect(page)
                        assert not any(link["url"].endswith("/checkout") for link in links)
                        assert any(node["tag"] == "form" and node["method"] == "POST" for node in controls)
                        assert source.reservations == 0
                        assert not state.users
                        assert browser.requests == 1
                finally:
                    await chromium.close()
    asyncio.run(test())


def test_benchmark_reproducibility_and_run_export(tmp_path):
    async def test():
        config = Config(url="http://127.0.0.1:8081/", mission="Prioritize room reservations, cart and stock",
                        max_tests=4, recording=False)
        store = Store(tmp_path / "scratch.sqlite")
        run = store.create(config.model_dump(mode="json"))
        async with async_playwright() as playwright:
            chromium = await playwright.chromium.launch(args=BROWSER_ARGS)
            try:
                first = await benchmark(chromium, config, store, run, tmp_path, [8])
                second = await benchmark(chromium, config, store, run, tmp_path, [8])
            finally:
                await chromium.close()
        assert len(first) == len(second) == 6
        keys = ("strategy", "seed", "variant", "sequence", "confirmed", "tests")
        assert [[row[key] for key in keys] for row in first] == [[row[key] for key in keys] for row in second]
        assert all(row["tests"] == 4 for row in first)
        assert all(row["false_positives"] == 0 for row in first if row["variant"] == "reference")
    asyncio.run(test())
