"""Bounded browser sessions and reproducible functional observations."""

import asyncio
import math
from contextlib import asynccontextmanager
from pathlib import Path
from time import monotonic
from urllib.parse import urldefrag, urljoin, urlsplit

from playwright.async_api import Error as BrowserError

from .model import OPERATORS, origin

POSTS = frozenset({"/add", "/discount", "/order", "/reserve", "/login"})
NAVIGATION_LIMIT = 45

STEPS = {
    "catalog": ("navigate", "/catalog"),
    "cart": ("navigate", "/cart"),
    "checkout": ("navigate", "/checkout"),
    "account": ("navigate", "/account"),
    "add": ("button", "Add to cart"),
    "discount": ("button", "Apply discount"),
    "order": ("button", "Place fictional order"),
    "login": ("button", "Sign in as demo guest"),
    "invalid_quantity": ("fill", ("Quantity", "-1")),
}


class Browser:
    def __init__(self, chromium, config, evidence: Path, emit, fixture=False):
        self.chromium = chromium
        self.config = config
        self.evidence = evidence
        self.emit = emit
        self.fixture = fixture
        self.site = origin(config.url)
        self.requests = 0
        self.actions = 0
        self.next_request = 0.0
        self.rate_lock = asyncio.Lock()
        self.visits = {}
        self.transitions = set()

    def accepts(self, url):
        try:
            return origin(url) == self.site
        except ValueError:
            return False

    async def guard(self, route):
        request = route.request
        path = urlsplit(request.url).path
        method = request.method
        if not self.accepts(request.url) or (method not in {"GET", "HEAD"} and
                                             not (self.fixture and method == "POST" and path in POSTS)):
            await route.abort("blockedbyclient")
            return
        if not self.fixture and path.casefold().rstrip("/").endswith((
            "/logout", "/signout", "/delete", "/remove", "/reset", "/checkout", "/unsubscribe",
        )):
            await route.abort("blockedbyclient")
            return
        async with self.rate_lock:
            if self.requests >= self.config.max_requests:
                await route.abort("blockedbyclient")
                return
            self.requests += 1
            delay = self.next_request - monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            self.next_request = monotonic() + 1 / self.config.requests_per_second
        if self.fixture:
            await route.continue_()
            return
        response = None
        try:
            response = await route.fetch(max_redirects=0, timeout=self.config.timeout_ms)
            if 300 <= response.status < 400:
                await route.fulfill(status=response.status, content_type="text/html", body="<h1>Redirect skipped</h1>")
                return
            await route.fulfill(response=response)
        except BrowserError:
            await route.abort("failed")
        finally:
            if response:
                await response.dispose()

    @asynccontextmanager
    async def session(self, label, capture=True):
        recording = self.config.recording and capture
        options = {"viewport": {"width": 1000, "height": 660}, "service_workers": "block",
                   "accept_downloads": False}
        if recording:
            options["record_video_dir"] = str(self.evidence)
            options["record_video_size"] = {"width": 800, "height": 528}
        context = await self.chromium.new_context(**options)
        page = None
        try:
            await context.route("**/*", self.guard)
            await context.route_web_socket("**/*", lambda ws: ws.close(code=1008, reason="Scope policy"))
            page = await context.new_page()
            page.set_default_timeout(self.config.timeout_ms)
            current = None

            def record_navigation(response):
                nonlocal current
                request = response.request
                if (request.is_navigation_request() and request.frame == page.main_frame
                        and 200 <= response.status < 300 and self.accepts(response.url)):
                    url = urldefrag(response.url).url
                    self.visits[url] = response.status
                    if current and current != url:
                        self.transitions.add((current, url))
                    current = url

            page.on("response", record_navigation)
            yield page
        finally:
            await context.close()
            if page is not None and page.video is not None:
                video = await page.video.path()
                self.emit("evidence", scenario=label, file=Path(video).name, type="video")

    async def action(self, page, name, operation):
        self.actions += 1
        self.emit("action", name=name)
        return await operation()

    async def goto(self, page, url):
        destination = urljoin(self.config.url, url)
        if not self.accepts(destination):
            raise ValueError("Navigation outside the approved origin.")
        return await self.action(page, "Open " + urlsplit(destination).path,
                                 lambda: page.goto(destination, wait_until="domcontentloaded"))

    async def step(self, page, name):
        kind, target = STEPS[name]
        if kind == "navigate":
            return await self.goto(page, target)
        await page.wait_for_load_state("domcontentloaded")
        if kind == "fill":
            label, value = target
            field = page.get_by_label(label)
            if await field.count() != 1:
                raise ValueError(f"Sequence did not reach field {label}")
            return await self.action(page, "Enter quantity " + value, lambda: field.fill(value))
        button = page.get_by_role("button", name=target, exact=True)
        if await button.count() != 1:
            raise ValueError(f"Sequence did not reach button {target}")
        return await self.action(page, target, button.click)

    async def inspect(self, page):
        links = {}
        for item in await page.locator("a[href]").evaluate_all(
            """nodes => nodes.slice(0, 100).map(a => ({
                url: a.href, label: (a.innerText || '').trim().slice(0, 100),
                workflow: a.dataset.workflow || ''
            }))"""
        ):
            url = urldefrag(item["url"]).url
            parsed = urlsplit(url)
            if self.accepts(url) and not parsed.query and not parsed.path.startswith("/session/"):
                links[url] = {**item, "url": url}
            if len(links) >= NAVIGATION_LIMIT:
                break
        controls = await page.locator("button, input, select, textarea, form").evaluate_all(
            """nodes => nodes.slice(0, 60).map(node => ({
                tag: node.tagName.toLowerCase(),
                label: (node.getAttribute('aria-label') || node.getAttribute('name') ||
                    node.innerText || '').trim().slice(0, 90)
            }))"""
        )
        return list(links.values()), controls

    async def metric(self, page, selector):
        text = await page.locator(selector).first.inner_text(timeout=self.config.timeout_ms)
        value = float(text.strip())
        if not math.isfinite(value):
            raise ValueError("Expected a finite number in " + selector)
        return value

    async def observe(self, page, rule):
        value = await self.metric(page, rule.selector)
        return {"passed": OPERATORS[rule.op](value, rule.expected), "actual": value,
                "expected": f"{rule.op} {rule.expected:g}", "signature": rule.name, "rule": rule.name}

    async def screenshot(self, page, name):
        filename = name + ".png"
        await page.screenshot(path=self.evidence / filename, timeout=self.config.timeout_ms)
        self.emit("evidence", scenario=name, file=filename, type="screenshot")
        return filename
