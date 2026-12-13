"""Browser QA agents for exploration, concurrency, chaos and business rules."""

import asyncio
from time import monotonic
from urllib.parse import urlsplit

from playwright.async_api import Error as BrowserError
from playwright.async_api import TimeoutError as BrowserTimeout

from .audit import PageAudit, access_limited, defect_status
from .interactions import evaluate_interaction, snapshot
from .model import Rule, Workflow
from .navigation import route_key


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
                page.on("requestfailed", lambda request: logs.append(
                    ("Request failed: " if browser.accepts(request.url) else "Outside approved origin: ") +
                    urlsplit(request.url).path)
                        if len(logs) < 30 else None)
                page.on("response", lambda response: logs.append(
                    f"HTTP {response.status}: {urlsplit(response.url).path}")
                    if response.status >= 400 and len(logs) < 30 else None)
                audit = PageAudit(browser, page) if scenario.kind in {"visit", "interaction"} and not browser.fixture else None
                result = await self.execute(page, scenario, scenario.steps if steps is None else steps, audit)
                if capture:
                    try:
                        result["screenshot"] = await browser.screenshot(page, label)
                    except (TimeoutError, BrowserError):
                        logs.append("Screenshot timed out or the page closed")
                result["logs"] = logs[:30]
        except (TimeoutError, BrowserError, ValueError, ExceptionGroup) as error:
            detail = str(error).splitlines()
            result = {"passed": None, "actual": detail[0][:240] if detail else "Browser operation timed out",
                      "expected": "Obtain a complete observation", "logs": []}
        result["duration"] = round(monotonic() - started, 3)
        return result

    async def execute(self, page, scenario, steps, audit=None):
        browser = self.browser
        if scenario.kind in {"interaction", "form_check", "layout_check"}:
            result = await evaluate_interaction(browser, page, scenario)
            if result.get("state") and audit:
                result["links"], _ = await browser.inspect(page)
                errors = await audit.inspect(page)
                if errors:
                    result["passed"] = False
                    result["findings"].extend(errors)
            return result
        if scenario.kind == "workflow":
            return await self.workflow(page, scenario)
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
                path = route_key(scenario.url)
                findings = []
                restricted = status in {401, 403, 407, 429} or access_limited(response.headers)
                if success and not restricted:
                    await browser.wait_for_render(page)
                    browser.client_route(scenario.url, page.url)
                    if audit:
                        findings = await audit.inspect(page)
                if (audit and not restricted and defect_status(status) and path not in browser.config.expected_paths
                        and response.headers.get("x-testpilot-expected", "").lower() != "true"):
                    category = "link" if scenario.key.startswith("visit:") and status in {404, 410} else "http"
                    findings.append({
                        "category": category, "target": path, "source": scenario.data.get("source", ""),
                        "title": "Broken internal link" if category == "link" else "Unexpected HTTP error",
                        "actual": f"HTTP {status}", "expected": "Successful navigation",
                        "signature": f"{path}|{category}|{status}",
                    })
                verdict = True if success and not restricted else None
                if findings or not audit and defect_status(status) and not restricted:
                    verdict = False
                links, controls = await browser.inspect(page) if success and not restricted else ([], [])
                surface = await snapshot(browser, page) if success and not restricted and not browser.fixture else None
                note = (" · access restricted" if restricted else
                        " · redirect not followed" if 300 <= status < 400 else
                        " · expected outcome" if defect_status(status) and verdict is None else "")
                return {"passed": verdict, "actual": f"HTTP {status}{note}", "expected": "Successful navigation",
                        "signature": f"navigation:{path}:{status}" if not audit else None,
                        "findings": findings, "links": links, "controls": controls, "status_code": status, "state": surface,
                        "page_title": (await browser.bound(page.title()))[:120] if success else ""}
        return await browser.observe(page, Rule.model_validate(scenario.data))

    async def workflow(self, page, scenario):
        browser = self.browser
        if not browser.config.functional:
            raise ValueError("This mission has not authorized functional workflows.")
        contract = Workflow.model_validate(scenario.data)
        response = await browser.goto(page, scenario.url)
        if not response or not response.ok:
            return {"passed": None, "actual": "Workflow page did not load"}
        await browser.wait_for_render(page)
        if contract.required_field:
            field = page.locator(contract.required_field)
            if await browser.bound(field.count()) != 1 or not await browser.bound(field.evaluate(
                "(node) => node.matches('input:not([type=hidden]):not([type=password]),textarea,select')"
            )):
                return {"passed": None, "actual": "Required field selector must identify one form control"}
            empty = await browser.bound(field.evaluate("(node) => node.value === ''"))
            if not empty:
                return {"passed": None, "actual": "The field must start empty for the required-field check"}
            invalid = await browser.action(page, "Check required-field validation", lambda: field.evaluate(
                "(node) => node.validity.valueMissing"))
            if not invalid:
                return {"passed": False, "actual": "The empty field passed required validation",
                        "expected": "An empty field is invalid", "signature": scenario.key + ":required"}
        samples = {"email": "testpilot@example.invalid", "username": "testpilot-fixture", "password": "FixtureOnly!42"}
        for field_spec in contract.fictional_fields:
            field = page.locator(field_spec.selector)
            compatible = ("password" if field_spec.sample == "password" else
                          "text,email" if field_spec.sample == "email" else "text")
            if await browser.bound(field.count()) != 1 or not await browser.bound(field.evaluate(
                "(el, types) => el.matches('input') && !el.disabled && !el.readOnly && types.split(',').includes(el.type)",
                compatible
            )):
                return {"passed": None, "actual": "An approved fictional field is absent or incompatible"}
            await browser.action(page, "Enter fictional " + field_spec.sample,
                                 lambda: field.fill(samples[field_spec.sample]))
        for selector in [contract.button, *contract.follow_up]:
            button = page.locator(selector)
            if await browser.bound(button.count()) != 1 or not await browser.bound(button.evaluate(
                "(node) => node.matches('button[type=button][data-testpilot-safe]')"
            )):
                return {"passed": None, "actual": "Each selector must identify one opt-in non-submit button"}
            previous = page.url
            await browser.action(page, f"Click approved button for {contract.name}", button.click)
            await browser.wait_for_render(page)
            browser.client_route(previous, page.url)
        outcome = page.locator(contract.outcome).filter(has_text=contract.expected_text).first
        try:
            await browser.bound(outcome.wait_for(state="visible", timeout=min(3000, browser.config.timeout_ms)))
            matched = True
        except BrowserTimeout:
            matched = False
        browser.client_route(scenario.url, page.url)
        return {"passed": matched, "actual": "Expected text appeared" if matched else "Expected text was absent",
                "expected": contract.expected_text, "signature": scenario.key + ":outcome"}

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
            await browser.bound(page.context.set_offline(True))
            try:
                await browser.goto(page, "/cart")
            except BrowserError:
                pass
            finally:
                await browser.bound(page.context.set_offline(False))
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

            await browser.bound(page.route("**/api/status", introduce))
            started = monotonic()
            try:
                disturbed = await inventory_status()
            finally:
                await browser.bound(page.unroute("**/api/status", introduce))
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
