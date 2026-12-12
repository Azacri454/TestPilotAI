"""Browser QA agents for exploration, concurrency, chaos and business rules."""

import asyncio
from time import monotonic
from urllib.parse import urlsplit

from playwright.async_api import Error as BrowserError

from .model import Rule


class Executor:
    def __init__(self, browser, reset):
        self.browser = browser
        self.reset = reset

    async def run(self, scenario, label=None, capture=True, steps=None):
        if self.reset:
            with self.reset.lock:
                self.reset.reset()
        browser = self.browser
        label = label or scenario.key.replace(":", "-")
        started = monotonic()
        try:
            async with browser.session(label, capture=capture) as page:
                logs = []
                page.on("pageerror", lambda error: logs.append("Unhandled page error")
                        if len(logs) < 30 else None)
                page.on("console", lambda message: logs.append("Browser console error")
                        if message.type == "error" and len(logs) < 30 else None)
                page.on("requestfailed", lambda request: logs.append(f"Request failed: {urlsplit(request.url).path}")
                        if len(logs) < 30 else None)
                page.on("response", lambda response: logs.append(
                    f"HTTP {response.status}: {urlsplit(response.url).path}")
                    if response.status >= 400 and len(logs) < 30 else None)
                result = await self.execute(page, scenario, scenario.steps if steps is None else steps)
                if capture:
                    result["screenshot"] = await browser.screenshot(page, label)
                result["logs"] = logs[:30]
        except (BrowserError, ValueError, ExceptionGroup) as error:
            result = {"passed": None, "actual": str(error).splitlines()[0][:240],
                      "expected": "Obtain a complete observation", "logs": []}
        result["duration"] = round(monotonic() - started, 3)
        return result

    async def execute(self, page, scenario, steps):
        browser = self.browser
        if scenario.kind == "multi":
            return await self.multi_user(page, scenario)
        if scenario.kind == "chaos":
            return await self.chaos(page, scenario)
        if scenario.kind == "fixture_rule":
            for step in steps:
                await browser.step(page, step)
            if urlsplit(page.url).path != Rule.model_validate(scenario.data).path:
                return {"passed": None, "actual": "Sequence did not reach the observation page"}
        else:
            response = await browser.goto(page, scenario.url)
            if response is None:
                return {"passed": None, "actual": "No HTTP response"}
            if scenario.kind == "visit":
                status = response.status
                success = 200 <= status < 300
                verdict = True if success else False if status == 404 or status >= 500 else None
                links, controls = await browser.inspect(page) if success else ([], [])
                return {"passed": verdict, "actual": f"HTTP {status}", "expected": "Successful navigation",
                        "signature": f"navigation:{urlsplit(scenario.url).path}:{status}",
                        "links": links, "controls": controls, "status_code": status}
        return await browser.observe(page, Rule.model_validate(scenario.data))

    async def multi_user(self, page, scenario):
        browser = self.browser

        async def reserve(participant, index, ready, start):
            try:
                await browser.goto(participant, scenario.url)
                browser.emit("participant", user=index, status="ready")
            finally:
                ready.set()
            await start.wait()
            await browser.action(participant, f"User {index} reserves the demo room",
                                 lambda: participant.get_by_role("button", name="Reserve demo room").click())
            browser.emit("participant", user=index, status="submitted")

        async def additional(index, ready, start):
            try:
                async with browser.session(f"participant-{index}", capture=False) as participant:
                    await reserve(participant, index, ready, start)
            finally:
                ready.set()

        async with asyncio.TaskGroup() as group:
            start = asyncio.Event()
            ready = [asyncio.Event() for _ in range(browser.config.users)]
            group.create_task(reserve(page, 1, ready[0], start))
            for index, event in enumerate(ready[1:], 2):
                group.create_task(additional(index, event, start))
            await asyncio.gather(*(event.wait() for event in ready))
            start.set()
        await browser.goto(page, scenario.url)
        return {**await browser.observe(page, Rule.model_validate(scenario.data)), "users": browser.config.users}

    async def chaos(self, page, scenario):
        browser = self.browser
        fault = scenario.key
        await browser.goto(page, scenario.url)
        browser.emit("fault", name=fault, stage="injected")
        if fault == "offline":
            await browser.step(page, "catalog")
            await browser.step(page, "add")
            await page.context.set_offline(True)
            try:
                await browser.goto(page, "/cart")
            except BrowserError:
                pass
            finally:
                await page.context.set_offline(False)
            await browser.goto(page, "/cart/recover")
            result = await browser.observe(page, Rule.model_validate(scenario.data))
        elif fault == "session_expiry":
            await browser.step(page, "login")
            await browser.goto(page, "/session/expire")
            if await browser.metric(page, '[data-metric="signed_in"]') != 0:
                return {"passed": None, "actual": "Could not verify session expiration"}
            await browser.goto(page, "/session/recover")
            result = await browser.observe(page, Rule.model_validate(scenario.data))
        else:
            endpoint = "/api/status"

            async def inventory_status():
                return await browser.action(page, "Request inventory API", lambda: page.evaluate(
                    "(url) => fetch(url).then(response => response.status, () => null)", endpoint))

            async def introduce(route):
                if fault == "api_error":
                    await route.fulfill(status=503, body="QA fixture unavailable")
                elif fault == "timeout":
                    await asyncio.sleep(0.35)
                    await route.abort("timedout")
                else:
                    await asyncio.sleep(0.6)
                    await browser.guard(route)

            await page.route("**/api/status", introduce)
            started = monotonic()
            try:
                disturbed = await inventory_status()
            finally:
                await page.unroute("**/api/status", introduce)
            elapsed = round(monotonic() - started, 3)
            status = await inventory_status()
            interrupted = f"HTTP {disturbed}" if disturbed is not None else "request timed out"
            injected = {"api_error": disturbed == 503, "timeout": disturbed is None,
                        "slow": disturbed == 200 and elapsed >= 0.6}[fault]
            if not injected:
                return {"passed": None, "actual": f"Condition did not take effect ({interrupted}, {elapsed:g}s)"}
            actual = f"HTTP {status}" if status is not None else "no response"
            result = {"passed": status == 200, "actual": f"{actual} after {interrupted} ({elapsed:g}s)",
                      "expected": "HTTP 200 after recovery", "signature": "inventory-api-recovery"}
        browser.emit("fault", name=fault, stage="recovered" if result["passed"] else "failed",
                     actual=result.get("actual"))
        return result


async def minimize(steps, reproduces, budget=5):
    """Remove chunks and retest until a reproduction budget is spent."""
    current = tuple(steps)
    granularity = 2
    attempts = 0
    matches = 0
    while len(current) >= 2 and attempts < budget:
        size = (len(current) + granularity - 1) // granularity
        for index in range(0, len(current), size):
            if attempts == budget:
                break
            candidate = current[:index] + current[index + size:]
            attempts += 1
            if await reproduces(candidate):
                matches += 1
                current = candidate
                granularity = max(2, granularity - 1)
                break
        else:
            if granularity >= len(current):
                break
            granularity = min(len(current), granularity * 2)
    return current, attempts, matches
