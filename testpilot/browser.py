"""Bounded browser sessions and reproducible functional observations."""

import asyncio
import math
import re
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from time import monotonic
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit

from playwright.async_api import Error as BrowserError
from playwright.async_api import TimeoutError as BrowserTimeout

from .model import OPERATORS, SCAN_MODES, origin, origin_url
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

def staging_read(url):
    """Reject action-like reads even on a permitted staging host."""
    parts = urlsplit(url)
    tokens = unquote(parts.path + "/" + parts.query + "/" + route_fragment(parts.fragment))
    return read_only_url(url) and not re.search(
        r"(?:^|[^a-z0-9])(?:pay|payment|payments|billing|checkout|purchase|transfer|order|orders|"
        r"create|add|edit|save|update|delete|remove|reset|destroy|submit|send|publish|subscribe|"
        r"logout|signout|confirm|cancel|unsubscribe|revoke|charge|refund)(?:$|[^a-z0-9])", tokens, re.I)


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
    blocked_request: str = ""
    blocked_assets: dict[str, int] = field(default_factory=dict)


class Browser:
    def __init__(self, chromium, config, evidence: Path, emit, fixture=False, staging_policy=None):
        self.chromium = chromium
        self.config = config
        self.evidence = evidence
        self.capture_prefix = ""
        self.document_faults = {}
        self.emit = emit
        self.staging_policy = staging_policy
        if config.staging:
            self.require_approval()
            if fixture:
                raise ValueError("Demo permissions cannot be used on staging.")
        self.fixture = fixture
        self.site = origin(config.url)
        self.requests = 0
        self.actions = 0
        self.next_request = 0.0
        self.rate_lock = asyncio.Lock()
        self.visits = {}
        self.transitions = set()
        self.interaction_guards = {}
        self.navigation_errors = {}
        self.redirects = {}
        self.staging_documents = {}
        self.excluded_assets = {}

    def require_approval(self):
        if self.config.staging:
            self.config.require_staging_approval(self.staging_policy() if self.staging_policy else None)

    def approved(self):
        try:
            self.require_approval()
            return True
        except ValueError:
            return False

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
        request = route.request
        # Keep the egress policy identical. An image chosen by a media query
        # cannot by itself invalidate a local validity flag or ARIA observation.
        kind = request.resource_type
        if request.method in {"GET", "HEAD"} and kind in {"image", "media", "font"}:
            assets = interaction.blocked_assets
            assets[kind] = assets.get(kind, 0) + 1
        else:
            reason = ("Blocked an attempted network request during read-only interaction."
                      if self.accepts(request.url) else "Blocked an attempted request outside the approved origin.")
            if not interaction.blocked:
                interaction.blocked = reason
                interaction.blocked_request = f"{request.method} {kind}"
        await self.bound(route.abort("blockedbyclient"))
        return True

    async def guard(self, route, interaction=None, page=None):
        if await self.block_interaction_request(route, interaction):
            return
        request = route.request
        if (page is not None and not self.accepts(request.url)
                and request.resource_type in {"script", "stylesheet", "xhr", "fetch"}):
            counts = self.excluded_assets.setdefault(page, {})
            counts[request.resource_type] = counts.get(request.resource_type, 0) + 1
        main = (page is not None and request.is_navigation_request()
                and request.frame == page.main_frame)
        if self.config.staging:
            document = request.is_navigation_request()
            scheduled = self.staging_documents.get(page)
            if (not self.approved() or not staging_read(request.url)
                    or document and (not main or not scheduled or page_url(request.url) != scheduled)):
                if main:
                    self.navigation_errors[page] = "Navigation blocked by staging policy"
                await self.bound(route.abort("blockedbyclient"))
                return
            if document:
                self.staging_documents.pop(page, None)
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
                if main:
                    self.navigation_errors[page] = "Request budget exhausted before navigation"
                await self.bound(route.abort("blockedbyclient"))
                return
            delay = self.next_request - monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            if await self.block_interaction_request(route, interaction):
                return
            if self.config.staging and not self.approved():
                await self.bound(route.abort("blockedbyclient"))
                return
            self.next_request = monotonic() + 1 / self.config.requests_per_second
            self.requests += 1
        if main and page in self.document_faults and not self.fixture:
            fault = self.document_faults.pop(page)
            self.emit("fault", name=fault, stage="injected")
            if fault == "slow":
                await asyncio.sleep(0.5)
            elif fault == "api_error":
                await self.bound(route.fulfill(status=503, content_type="text/plain", body="Simulated outage"))
                return
            else:
                await self.bound(route.abort("timedout" if fault == "timeout" else "internetdisconnected"))
                return
        if self.fixture:
            await self.bound(route.continue_())
            return
        response = None
        try:
            response = await self.bound(route.fetch(max_redirects=0, timeout=self.config.timeout_ms))
            if response.status in {301, 302, 303, 307, 308}:
                # Never hand Location to Chromium: automatic hops can bypass routing.
                if main:
                    self.redirects[page] = response.status, response.headers.get("location", "")
                    # Finish this hop before opening the next. Aborting here races
                    # Chromium's internal error document against the next goto.
                    await self.bound(route.fulfill(status=response.status, content_type="text/html", body=""))
                else:
                    await self.bound(route.abort("blockedbyclient"))
                return
            await self.bound(route.fulfill(response=response))
        except (BrowserError, TimeoutError) as error:
            if main:
                detail = str(error).splitlines()
                self.navigation_errors[page] = (
                    f"Network timeout after {self.config.timeout_ms} ms"
                    if isinstance(error, (TimeoutError, BrowserTimeout)) else
                    "Network interception failed: " + (detail[0][:200] if detail else type(error).__name__))
                if re.search(r"unable to verify the first certificate|unable to get (?:local )?issuer certificate|"
                             r"self[- ]signed certificate|certificate (?:has expired|is not yet valid)|"
                             r"ERR_TLS_CERT_ALTNAME_INVALID|hostname/ip does not match", str(error), re.I):
                    self.navigation_errors[page] = (
                        "HTTPS certificate verification failed. No page was inspected. "
                        "Check the server certificate chain and the trusted roots on the TestPilot host. "
                        + detail[0].split(";")[0][:130])
                elif "EACCES" in str(error) or "EPERM" in str(error):
                    self.navigation_errors[page] = (
                        "Network access denied by the execution environment. "
                        "Start TestPilot from a network-authorized PowerShell session. " + detail[0][:100])
            with suppress(BrowserError, TimeoutError):
                # An interceptor or network failure is not an HTTP defect.
                # Keep it in the request log without feeding a generic ERR_FAILED
                # into the page audit as evidence of a broken resource.
                code = ("timedout" if isinstance(error, (TimeoutError, BrowserTimeout))
                        else "connectionfailed")
                await self.bound(route.abort("failed" if main else code))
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
            await self.guard(route, interaction, page)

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

            if self.fixture:
                page.on("response", record_navigation)
            yield page
        finally:
            self.staging_documents.pop(page, None)
            self.interaction_guards.pop(page, None)
            self.excluded_assets.pop(page, None)
            self.navigation_errors.pop(page, None)
            self.redirects.pop(page, None)
            with suppress(TimeoutError, BrowserError):
                await self.bound(context.close(), seconds=2)
            if page is not None and page.video is not None:
                with suppress(TimeoutError, BrowserError):
                    video = Path(await self.bound(page.video.path(), seconds=2))
                    if video.is_file():
                        self.emit("evidence", scenario=label, file=video.name, type="video")

    async def settle_document(self, page):
        # DOMContentLoaded can precede queued JS, CSS and images. Let initial
        # reads finish within the existing rate, request and mission limits.
        timeout = min(self.config.timeout_ms, max(1000, self.render_ms * 2))
        with suppress(BrowserTimeout):
            await page.wait_for_load_state("load", timeout=timeout)

    async def arm_interaction(self, page):
        interaction = self.interaction_guards[page]
        if not interaction.armed:
            interaction.armed = True
            # Keep egress disabled for the rest of this disposable context, including delayed callbacks.
            await self.bound(page.context.set_offline(True))
        return interaction

    async def action(self, page, name, operation):
        self.require_approval()
        self.actions += 1
        self.emit("action", name=name)
        return await self.bound(operation())

    async def goto(self, page, url, *, commit_only=False):
        destination = urljoin(self.config.url, url)
        if not self.accepts(destination):
            raise ValueError("Navigation outside the approved origin.")
        if not self.fixture and not read_only_url(destination):
            raise ValueError("This route is excluded from read-only inspection.")
        self.require_approval()
        wait_until = "commit" if commit_only else "domcontentloaded"
        seen = set()
        chain = []
        deadline = monotonic() + self.config.timeout_ms / 1000
        while True:
            if destination in seen or len(seen) >= 9:
                raise ValueError("Redirect loop or redirect limit reached")
            if self.config.staging:
                if not staging_read(destination):
                    raise ValueError("Destination excluded by staging policy")
                self.staging_documents[page] = page_url(destination.split("#", 1)[0])
            seen.add(destination)
            self.navigation_errors.pop(page, None)
            self.redirects.pop(page, None)
            try:
                async with asyncio.timeout_at(deadline):
                    response = await self.action(page, "Open " + route_key(destination),
                                                 lambda: page.goto(destination, wait_until=wait_until))
            except (TimeoutError, BrowserTimeout) as error:
                raise ValueError(f"Navigation timeout after {self.config.timeout_ms} ms") from error
            except BrowserError as error:
                if page in self.navigation_errors:
                    raise ValueError(self.navigation_errors.pop(page)) from error
                raise
            if page not in self.redirects:
                break
            status, location = self.redirects.pop(page)
            previous = destination
            if not location:
                raise ValueError("Redirect without a destination")
            destination = urljoin(destination, location)
            if not self.accepts(destination):
                try:
                    proposed = origin_url(destination)
                except ValueError:
                    raise ValueError("Invalid redirect outside the approved origin.") from None
                raise ValueError(f"Redirect blocked outside the approved origin (HTTP {status}). "
                                 f"Destination origin: {proposed}. Verify permission before starting a separate mission there.")
            if not read_only_url(destination):
                raise ValueError("Redirect excluded by read-only policy")
            chain.append((page_url(previous), status, page_url(destination)))
        if response and self.accepts(page.url):
            for source, status, target in chain:
                self.visits[source] = status
                self.transitions.add((source, target))
            if response.ok and not commit_only:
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
        if self.fixture:
            return None
        limit = min(self.config.timeout_ms - 300, max(3000, self.render_ms * 6))
        return await self.bound(page.evaluate(WAIT_FOR_RENDER, {
            "limit": limit, "grace": min(limit, max(2100, self.render_ms * 2))
        }))

    async def inspect(self, page):
        inventory = await self.bound(page.evaluate(INVENTORY, "a[href]:not([download])," + ROUTED_CONTROLS))
        links = {}
        for item in inventory["links"]:
            eligible = item.pop("interactive_candidate")
            if self.config.restricted_interaction and (not eligible or mutation_label(item["label"])):
                continue
            url = page_url(item["url"])
            parsed = urlsplit(url)
            if self.config.staging and not staging_read(url):
                continue
            if (self.accepts(url) and not parsed.query and "?" not in parsed.fragment
                    and not parsed.path.startswith("/session/") and (self.fixture or read_only_url(url))):
                links.setdefault(url, {**item, "url": url})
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
        filename = self.capture_prefix + name + ".png"
        await self.bound(page.screenshot(path=self.evidence / filename, timeout=self.config.timeout_ms))
        self.emit("evidence", scenario=name, file=filename, type="screenshot")
        return filename
