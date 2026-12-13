"""Bounded browser sessions and reproducible functional observations."""

import asyncio
import math
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit

from playwright.async_api import Error as BrowserError

from .model import OPERATORS, SCAN_MODES, origin
from .navigation import INVENTORY, ROUTED_CONTROLS, WAIT_FOR_RENDER, mutation_label, page_url, route_fragment, route_key

POSTS = frozenset({"/add", "/discount", "/order", "/reserve", "/login"})
NAVIGATION_LIMIT = 45
WRITE_ACTIONS = frozenset({
    "delete", "remove", "reset", "logout", "signout", "checkout", "unsubscribe",
    "purchase", "place-order", "cancel-order", "add-to-cart", "update", "save", "expire", "recover",
})


def read_only_url(url):
    parts = urlsplit(url)
    client_path, _, client_query = route_fragment(parts.fragment).partition("?")
    segments = unquote(parts.path + "/" + client_path.lstrip("!")).casefold().split("/")
    if any(segment.partition(";")[0] in WRITE_ACTIONS for segment in segments):
        return False
    return not any(key.casefold() in {"action", "_method", "method"} and value.casefold() in WRITE_ACTIONS
                   for key, value in parse_qsl(parts.query) + parse_qsl(client_query))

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


@dataclass
class InteractionGuard:
    armed: bool = False
    blocked: str = ""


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
        self.interaction_guards = {}

    @property
    def render_ms(self):
        return min(self.config.timeout_ms, SCAN_MODES[self.config.scan_mode]["render_ms"])

    async def bound(self, operation, seconds=None):
        async with asyncio.timeout(seconds if seconds is not None else self.config.timeout_ms / 1000):
            return await operation

    def accepts(self, url):
        try:
            return origin(url) == self.site
        except ValueError:
            return False

    async def block_interaction_request(self, route, interaction):
        if interaction is None or not interaction.armed:
            return False
        reason = ("The control attempted a network request during read-only interaction."
                  if self.accepts(route.request.url) else "The control attempted a request outside the approved origin.")
        interaction.blocked = interaction.blocked or reason
        await self.bound(route.abort("blockedbyclient"))
        return True

    async def guard(self, route, interaction=None):
        if await self.block_interaction_request(route, interaction):
            return
        request = route.request
        path = urlsplit(request.url).path
        method = request.method
        if not self.accepts(request.url) or (method not in {"GET", "HEAD"} and
                                             not (self.fixture and method == "POST" and path in POSTS)):
            await self.bound(route.abort("blockedbyclient"))
            return
        if not self.fixture and not read_only_url(request.url):
            await self.bound(route.abort("blockedbyclient"))
            return
        async with self.rate_lock:
            if self.requests >= self.config.max_requests:
                await self.bound(route.abort("blockedbyclient"))
                return
            delay = self.next_request - monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            if await self.block_interaction_request(route, interaction):
                return
            self.next_request = monotonic() + 1 / self.config.requests_per_second
            self.requests += 1
        if self.fixture:
            await self.bound(route.continue_())
            return
        response = None
        try:
            response = await self.bound(route.fetch(max_redirects=0, timeout=self.config.timeout_ms))
            if 300 <= response.status < 400:
                await self.bound(route.fulfill(status=response.status, content_type="text/html", body="<h1>Redirect skipped</h1>"))
                return
            await self.bound(route.fulfill(response=response))
        except (BrowserError, TimeoutError):
            with suppress(BrowserError, TimeoutError):
                await self.bound(route.abort("failed"))
        finally:
            if response:
                with suppress(BrowserError, TimeoutError):
                    await self.bound(response.dispose())

    @asynccontextmanager
    async def session(self, label, capture=True):
        recording = self.config.recording and capture
        options = {"viewport": {"width": 1000, "height": 660}, "service_workers": "block",
                   "accept_downloads": False}
        if recording:
            options["record_video_dir"] = str(self.evidence)
            options["record_video_size"] = {"width": 800, "height": 528}
        context = await self.bound(self.chromium.new_context(**options))
        page = None
        interaction = InteractionGuard() if self.config.restricted_interaction else None

        async def route_request(route):
            await self.guard(route, interaction)

        async def reject_socket(socket):
            if interaction and interaction.armed:
                interaction.blocked = interaction.blocked or "The control attempted a WebSocket connection during read-only interaction."
            await self.bound(socket.close(code=1008, reason="Scope policy"))

        try:
            await self.bound(context.route("**/*", route_request))
            await self.bound(context.route_web_socket("**/*", reject_socket))
            page = await self.bound(context.new_page())
            if interaction is not None:
                self.interaction_guards[page] = interaction
            page.set_default_timeout(self.config.timeout_ms)
            page.set_default_navigation_timeout(self.config.timeout_ms)
            current = None

            def record_navigation(response):
                nonlocal current
                request = response.request
                if (request.is_navigation_request() and request.frame == page.main_frame
                        and 200 <= response.status < 300 and self.accepts(response.url)):
                    url = page_url(request.url)
                    self.visits[url] = response.status
                    if current and current != url:
                        self.transitions.add((current, url))
                    current = url

            page.on("response", record_navigation)
            yield page
        finally:
            self.interaction_guards.pop(page, None)
            with suppress(TimeoutError, BrowserError):
                await self.bound(context.close(), seconds=2)
            if page is not None and page.video is not None:
                with suppress(TimeoutError, BrowserError):
                    video = Path(await self.bound(page.video.path(), seconds=2))
                    if video.is_file():
                        self.emit("evidence", scenario=label, file=video.name, type="video")

    async def arm_interaction(self, page):
        interaction = self.interaction_guards[page]
        if not interaction.armed:
            interaction.armed = True
            # Keep egress disabled for the rest of this disposable context, including delayed callbacks.
            await self.bound(page.context.set_offline(True))
        return interaction

    async def action(self, page, name, operation):
        self.actions += 1
        self.emit("action", name=name)
        return await self.bound(operation())

    async def goto(self, page, url):
        destination = urljoin(self.config.url, url)
        if not self.accepts(destination):
            raise ValueError("Navigation outside the approved origin.")
        if not self.fixture and not read_only_url(destination):
            raise ValueError("This route is excluded from read-only inspection.")
        response = await self.action(page, "Open " + route_key(destination),
                                     lambda: page.goto(destination, wait_until="domcontentloaded"))
        if response and response.ok and self.accepts(page.url):
            self.visits[page_url(page.url)] = response.status
        return response

    async def step(self, page, name):
        kind, target = STEPS[name]
        if kind == "navigate":
            return await self.goto(page, target)
        await self.bound(page.wait_for_load_state("domcontentloaded"))
        if kind == "fill":
            label, value = target
            field = page.get_by_label(label)
            if await self.bound(field.count()) != 1:
                raise ValueError(f"Sequence did not reach field {label}")
            return await self.action(page, "Enter quantity " + value, lambda: field.fill(value))
        button = page.get_by_role("button", name=target, exact=True)
        if await self.bound(button.count()) != 1:
            raise ValueError(f"Sequence did not reach button {target}")
        return await self.action(page, target, button.click)

    def client_route(self, previous, current):
        before, after = page_url(previous), page_url(current)
        if after != before and self.accepts(after) and (self.fixture or read_only_url(after)):
            self.visits.setdefault(after, None)
            self.transitions.add((before, after))

    async def wait_for_render(self, page):
        routes = "a[href]:not([download])," + ROUTED_CONTROLS
        await self.bound(page.evaluate(WAIT_FOR_RENDER, {"routes": routes, "limit": self.render_ms}))

    async def inspect(self, page):
        inventory = await self.bound(page.evaluate(INVENTORY, "a[href]:not([download])," + ROUTED_CONTROLS))
        links = {}
        for item in inventory["links"]:
            eligible = item.pop("interactive_candidate")
            if self.config.restricted_interaction and (not eligible or mutation_label(item["label"])):
                continue
            url = page_url(item["url"])
            parsed = urlsplit(url)
            if (self.accepts(url) and not parsed.query and "?" not in parsed.fragment
                    and not parsed.path.startswith("/session/") and (self.fixture or read_only_url(url))):
                links[url] = {**item, "url": url}
            if len(links) >= NAVIGATION_LIMIT:
                break
        return list(links.values()), inventory["controls"]

    async def metric(self, page, selector):
        text = await self.bound(page.locator(selector).first.inner_text(timeout=self.config.timeout_ms))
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
        await self.bound(page.screenshot(path=self.evidence / filename, timeout=self.config.timeout_ms))
        self.emit("evidence", scenario=name, file=filename, type="screenshot")
        return filename
