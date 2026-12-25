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
        logs = []
        try:
            async with browser.session(label, capture=capture) as page:
                page.on("pageerror", lambda error: logs.append("Unhandled page error")
                        if len(logs) < 30 else None)
                page.on("console", lambda message: logs.append("Browser console error")
                        if message.type == "error" and len(logs) < 30 else None)

                def failed_request(request):
                    if len(logs) >= 30:
                        return
                    path = urlsplit(request.url).path
                    if browser.accepts(request.url):
                        logs.append(f"Request failed: {path} ({request.failure})")
                    else:
                        logs.append("Outside approved origin: " + path)

                page.on("requestfailed", failed_request)
                page.on("response", lambda response: logs.append(
                    f"HTTP {response.status}: {urlsplit(response.url).path}")
                    if response.status >= 300 and len(logs) < 30 else None)
                audit = PageAudit(browser, page) if scenario.kind in {"visit", "interaction"} and not browser.fixture else None
                result = await self.execute(page, scenario, scenario.steps if steps is None else steps, audit)
                if audit and audit.checks:
                    result["document_checks"] = audit.checks
                if capture:
                    try:
                        result["screenshot"] = await browser.screenshot(page, label)
                    except (TimeoutError, BrowserError):
                        logs.append("Screenshot timed out or the page closed")
                result["logs"] = logs[:30]
        except (TimeoutError, BrowserError, ValueError, ExceptionGroup) as error:
            detail = str(error).splitlines()
            result = {"passed": None, "actual": detail[0][:240] if detail else "Browser operation timed out",
                      "expected": "Obtain a complete observation", "logs": logs[:30]}
        result["duration"] = round(monotonic() - started, 3)
        return result

    async def execute(self, page, scenario, steps, audit=None):
        browser = self.browser
        if scenario.kind in {"interaction", "form_check", "layout_check"}:
            result = await evaluate_interaction(browser, page, scenario)
            guard = browser.interaction_guards.get(page)
            if guard and guard.blocked:
                # Retain measurements as evidence, but do not promote a failed
                # network-dependent interaction to a confirmed defect.
                result = {key: result[key] for key in ("validation", "viewport", "expected") if key in result}
                result.setdefault("expected", {
                    "form_check": "Browser rejects invalid input without submission.",
                    "layout_check": "Document width within 12 px of the viewport.",
                    "interaction": "Observe the control response without a network request.",
                }[scenario.kind])
                detail = guard.blocked
                if guard.blocked_request:
                    result["blocked_request"] = guard.blocked_request
                    detail += f" Request type: {guard.blocked_request}."
                result.update(passed=None, actual=detail, interaction_status="skipped")
            if guard and guard.blocked_assets:
                result["blocked_assets"] = dict(guard.blocked_assets)
            if result.get("state") and audit:
                result["links"], _ = await browser.inspect(page)
                # Resource errors induced by offline staging checks are not defects.
                errors = [] if guard and guard.armed else await audit.inspect(page)
                if errors:
                    result["passed"] = False
                    result["findings"].extend(errors)
            return result
        if scenario.kind == "workflow":
            return await self.workflow(page, scenario)
        if scenario.kind == "multi" and not browser.fixture:
            return await self.concurrent_read(page, scenario)
        if scenario.kind == "chaos" and not browser.fixture:
            return await self.local_recovery(page, scenario)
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
            inspect_document = scenario.kind == "visit" and not browser.fixture
            response = await browser.goto(page, scenario.url, commit_only=inspect_document)
            if response is None:
                return {"passed": None, "actual": "No HTTP response"}
            if scenario.kind == "visit":
                status = response.status
                # HTTP responses omit fragments used as client-side routes.
                document_url = (scenario.url if scenario.url.split("#", 1)[0] == response.url
                                else response.url)
                success = 200 <= status < 300 and status not in {204, 205}
                path = route_key(scenario.url)
                findings = []
                restricted = status in {401, 403, 407, 429} or access_limited(response.headers)
                incomplete = False
                render = None
                if inspect_document and success and not restricted:
                    # Network commit and DOM readiness are separate operations.
                    # Keep an observable partial document without judging pending
                    # assets or executing controls from an unstable interface.
                    try:
                        await browser.bound(page.wait_for_load_state("domcontentloaded"))
                    except (TimeoutError, BrowserTimeout):
                        incomplete = True
                        if not browser.accepts(page.url) or not await browser.bound(
                                page.locator("body").is_visible()):
                            raise ValueError("DOM timeout before a visible document was available")
                if success and not restricted:
                    if not incomplete:
                        render = await browser.wait_for_render(page)
                    browser.client_route(document_url, page.url)
                    if render and render["mainBusy"]:
                        incomplete = True
                        browser.emit("message", role="Explorer", text="Main content was still marked busy at the render limit. "
                                     "Only navigation links were collected.")
                    if audit and not incomplete:
                        findings = await audit.inspect(page)
                    if render and not render["content"] and not incomplete:
                        incomplete = True
                        browser.emit("message", role="Explorer", text="HTTP response received but no visible content "
                                     "appeared within the render limit. No interaction could be verified.")
                if (audit and not restricted and defect_status(status) and path not in browser.config.expected_paths
                        and response.headers.get("x-testpilot-expected", "").lower() != "true"):
                    category = "link" if scenario.key.startswith("visit:") and status in {404, 410} else "http"
                    findings.append({
                        "category": category, "target": path, "source": scenario.data.get("source", ""),
                        "title": "Broken internal link" if category == "link" else "Unexpected HTTP error",
                        "actual": f"HTTP {status}", "expected": "Successful navigation",
                        "signature": f"{path}|{category}|{status}",
                    })
                verdict = True if success and not restricted and not incomplete else None
                if findings or not audit and defect_status(status) and not restricted:
                    verdict = False
                links, controls = await browser.inspect(page) if success and not restricted else ([], [])
                surface = None
                if success and not restricted and inspect_document and not incomplete:
                    surface = await snapshot(browser, page)
                note = (" · access restricted" if restricted else
                        " · redirect not followed" if 300 <= status < 400 else
                        " · expected outcome" if defect_status(status) and verdict is None else "")
                if incomplete:
                    note = " - DOM readiness timeout, partial document inspected"
                    if render and render["mainBusy"]:
                        note = " - main content still loading at the render limit"
                    elif render:
                        note = " - no visible content within the render limit"
                if render:
                    excluded = dict(browser.excluded_assets.get(page, {}))
                    if excluded:
                        render["excluded_by_origin"] = excluded
                        if not links and not controls:
                            counts = ", ".join(f"{kind}: {n}" for kind, n in sorted(excluded.items()))
                            note += f" - external resources outside the approved origin were blocked ({counts})"
                if findings:
                    note += " / " + "; ".join(dict.fromkeys(item["title"] for item in findings))[:320]
                return {"passed": verdict, "actual": f"HTTP {status}{note}", "partial_document": incomplete,
                        "expected": "Successful navigation and consistent document" if findings else "Successful navigation",
                        "signature": f"navigation:{path}:{status}" if not audit else None,
                        "findings": findings, "links": links, "controls": controls, "status_code": status,
                        "document_url": document_url, "restricted": restricted, "state": surface, "render": render,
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

    async def concurrent_read(self, page, scenario):
        from contextlib import AsyncExitStack
        browser = self.browser
        async with AsyncExitStack() as stack:
            pages = [page]
            for index in range(2, browser.config.users + 1):
                pages.append(await stack.enter_async_context(browser.session(f"reader-{index}", capture=False)))

            async def read(index, tab):
                browser.emit("participant", user=index, status="ready")
                response = await browser.goto(tab, scenario.url)
                code = response.status if response else None
                browser.emit("participant", user=index, status=f"HTTP {code}")
                return code if response and not access_limited(response.headers) else None

            async with asyncio.TaskGroup() as group:
                tasks = [group.create_task(read(i, tab)) for i, tab in enumerate(pages, 1)]
            codes = [task.result() for task in tasks]
        return self.availability(codes, "Independent sessions", "concurrent-read")

    @staticmethod
    def availability(codes, label, key):
        ok = all(code and 200 <= code < 300 and code not in (204, 205) for code in codes)
        failed = any(code and 500 <= code < 600 for code in codes)
        return {"passed": True if ok else False if failed else None, "actual": f"{label} HTTP {codes}",
                "expected": "Successful document responses in every session",
                "signature": f"{key}:{sorted(c for c in codes if c)}" if failed else None}

    async def local_recovery(self, page, scenario):
        browser = self.browser
        fault = scenario.key
        baseline = await browser.goto(page, scenario.url)
        if not baseline or not baseline.ok or access_limited(baseline.headers):
            return {"passed": None, "actual": "No healthy baseline for fault injection."}
        # Chromium commits an internal error document after an aborted navigation.
        committed = asyncio.Event()
        def navigation(frame):
            if frame == page.main_frame:
                committed.set()

        page.on("framenavigated", navigation)
        browser.document_faults[page] = fault
        started = monotonic()
        try:
            response = await browser.goto(page, scenario.url)
            observed = bool(response and ((fault == "api_error" and response.status == 503)
                            or (fault == "slow" and monotonic() - started >= 0.5)))
        except (BrowserError, ValueError) as error:
            expected = {"offline": "ERR_INTERNET_DISCONNECTED", "timeout": "ERR_TIMED_OUT"}
            observed = fault in expected and expected[fault] in str(error)
            if observed:
                await asyncio.wait_for(committed.wait(), timeout=browser.config.timeout_ms / 1000)
        finally:
            page.remove_listener("framenavigated", navigation)
            missed = browser.document_faults.pop(page, None)
        if missed or not observed:
            return {"passed": None, "actual": "Could not verify the browser-local disturbance."}
        restored = await browser.goto(page, scenario.url)
        code = restored.status if restored and not access_limited(restored.headers) else None
        result = self.availability([code], f"Reload after {fault}", "reload-" + fault)
        stage = {True: "recovered", False: "failed", None: "inconclusive"}[result["passed"]]
        browser.emit("fault", name=fault, stage=stage, actual=result["actual"])
        return result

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
