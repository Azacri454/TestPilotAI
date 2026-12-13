"""Read-only page checks backed by Chromium DOM and network observations."""

import re
from urllib.parse import urldefrag, urlsplit

from playwright.async_api import TimeoutError as BrowserTimeout

from .navigation import route_key


def defect_status(status):
    return status in {404, 410} or 500 <= status <= 599


def access_limited(headers):
    return ("www-authenticate" in headers or "proxy-authenticate" in headers
            or headers.get("cf-mitigated", "").lower() == "challenge")


class PageAudit:
    def __init__(self, browser, page):
        self.browser = browser
        self.responses = {}
        self.transport = {}
        self.exceptions = []
        page.on("response", self.response)
        page.on("requestfailed", self.failed)
        page.on("pageerror", self.exception)

    def response(self, response):
        url = urldefrag(response.url).url
        kind = response.request.resource_type
        if self.browser.accepts(url) and kind != "document" and len(self.responses) < 160:
            headers = response.headers
            expected = headers.get("x-testpilot-expected", "").lower() == "true" or access_limited(headers)
            self.responses[url] = (0 if expected else response.status, kind)

    def failed(self, request):
        url = urldefrag(request.url).url
        error = request.failure or ""
        if (self.browser.accepts(url) and request.resource_type != "document"
                and error == "net::ERR_FAILED" and len(self.transport) < 40):
            self.transport[url] = request.resource_type

    def exception(self, error):
        if len(self.exceptions) < 12:
            kind = (error.name or "").strip()
            self.exceptions.append(kind if re.fullmatch(r"[A-Za-z]{1,64}Error", kind) else "JavaScript error")

    async def inspect(self, page):
        try:
            await page.wait_for_load_state("load", timeout=self.browser.render_ms)
        except BrowserTimeout:
            pass
        dom = await self.browser.bound(page.evaluate("""() => {
            const visible = node => !node.closest('[aria-hidden="true"], [inert]') &&
                node.getClientRects().length > 0 && getComputedStyle(node).visibility === 'visible';
            const expected = node => node.closest('[data-qa-expected]')?.dataset.qaExpected || '';
            const named = node => node.getAttribute('aria-label')?.trim() ||
                (node.getAttribute('aria-labelledby') || '').split(/\\s+/).some(id =>
                    id && document.getElementById(id)?.textContent.trim()) ||
                [...(node.labels || [])].some(label => label.textContent.trim()) ||
                node.title?.trim() || node.innerText?.trim() ||
                [...node.querySelectorAll('img[alt],svg title')].some(child =>
                    child.getAttribute('alt')?.trim() || child.textContent.trim());
            return {
                expected: document.querySelector('meta[name="testpilot-expected"]')?.content || '',
                images: [...document.images].slice(0, 80).map((image, index) => ({
                    index, url: image.currentSrc || image.src,
                    attempted: Boolean(image.getAttribute('src') || image.getAttribute('srcset') || image.currentSrc),
                    complete: image.complete, width: image.naturalWidth,
                    visible: visible(image), expected: expected(image),
                    missingAlt: !image.hasAttribute('alt') && !named(image) &&
                        !['presentation','none'].includes(image.getAttribute('role'))
                })),
                buttons: [...document.querySelectorAll('button,[role="button"]')].slice(0, 60)
                    .map((node, index) => ({index, missing: visible(node) && !named(node), expected: expected(node)}))
            };
        }"""))
        findings = {}
        ignored = set()
        page_expected = set(dom["expected"].split())
        for image in dom["images"]:
            url = urldefrag(image["url"]).url
            target = urlsplit(url).path
            expected = set(image["expected"].split())
            if "image" in expected or "resource" in expected:
                ignored.add(url)
            status, _ = self.responses.get(url, (0, ""))
            failed = defect_status(status) or url in self.transport or 200 <= status < 300
            if (image["visible"] and image["attempted"] and image["complete"] and image["width"] == 0
                    and failed and self.browser.accepts(url) and not {"image", "resource"} & expected):
                evidence = f"complete=true, naturalWidth=0, {'HTTP ' + str(status) if status else 'request failed'}"
                findings[("image", target)] = ("Broken image", evidence, "The image loads and decodes")
                ignored.add(url)
            if image["visible"] and image["missingAlt"] and "accessibility" not in expected:
                findings[("accessibility", f"img[{image['index']}]")] = (
                    "Image lacks an accessible alternative", "Visible image has no alt attribute or accessible name",
                    "Supply alternate text or mark a decorative image")
        for url in sorted(self.responses.keys() | self.transport.keys()):
            if url in ignored:
                continue
            status, kind = self.responses.get(url, (0, self.transport.get(url)))
            if defect_status(status) or url in self.transport and not status:
                target = urlsplit(url).path
                findings[("resource", target)] = ("Failed same-origin resource", f"{kind}: " +
                    (f"HTTP {status}" if status else "network request failed"), "The resource loads successfully")
        for kind in self.exceptions:
            findings[("javascript", kind)] = ("Unhandled JavaScript exception", kind, "No uncaught page exception")
        for button in dom["buttons"]:
            if button["missing"] and "accessibility" not in button["expected"].split():
                findings[("accessibility", f"button[{button['index']}]")] = (
                    "Button lacks an accessible name", "Visible button has no text or accessible label",
                    "Provide an accessible name for the control")
        path = route_key(page.url)
        return [
            {"category": category, "target": target, "title": title, "actual": actual, "expected": expected,
             "signature": f"{path}|{category}|{target}"}
            for (category, target), (title, actual, expected) in findings.items()
            if category not in page_expected and path not in self.browser.config.expected_paths
            and target not in self.browser.config.expected_paths
        ][:24]
