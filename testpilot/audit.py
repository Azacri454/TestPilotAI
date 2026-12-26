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
        self.checks = {}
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
            const checks = {"In-page links":0, "Form associations":0, "Referenced IDs":0,
                            "Field constraints":0, "Label associations":0};
            const problems = [];
            const inspectable = el => visible(el) && !el.closest('[aria-busy=true]');
            const ids = new Map();
            for (const el of document.querySelectorAll('[id]')) {
                if (el.id) ids.set(el.id, (ids.get(el.id) || 0) + 1);
            }
            const referenced = new Set();
            for (const el of [...document.querySelectorAll('label[for],[aria-labelledby],[aria-controls],[form]')].slice(0,300)) {
                if (!inspectable(el)) continue;
                for (const attr of ['for','aria-labelledby','aria-controls','form']) {
                    const value = el.getAttribute(attr);
                    if (!value) continue;
                    for (const id of (attr.startsWith('aria-') ? value.split(/\\s+/) : [value])) {
                        if (!id || referenced.has(id) || id.length > 100) continue;
                        referenced.add(id);
                        checks["Referenced IDs"]++;
                        if (ids.get(id) > 1) problems.push(["ambiguous_id", "#" + id, ids.get(id), expected(el)]);
                    }
                }
            }
            for (const el of [...document.querySelectorAll('input[form],button[form],select[form],textarea[form]')].slice(0,120)) {
                const id = el.getAttribute('form');
                if (!id || id.length > 100 || !inspectable(el) || el.matches(':disabled,[type=hidden]')) continue;
                checks["Form associations"]++;
                if (!el.form) problems.push(["form_owner", el.localName + '[form="' + id + '"]', 0, expected(el)]);
            }
            // Scripted fragments can represent client routes or open dynamic panels.
            if (!document.scripts.length && !document.querySelector('[onclick]')) {
                for (const el of [...document.querySelectorAll('a[href^="#"]')].slice(0,200)) {
                    if (!inspectable(el) || el.matches('[download],[role],[aria-disabled=true]') ||
                        el.href.split('#')[0] !== location.href.split('#')[0]) continue;
                    let id;
                    try { id = decodeURIComponent(el.hash.slice(1)); } catch { continue; }
                    if (!/^[A-Za-z0-9_-]{1,100}$/.test(id) || id.toLowerCase() === 'top') continue;
                    checks["In-page links"]++;
                    if (!ids.has(id) && ![...document.getElementsByName(id)].some(n => n.localName === 'a'))
                        problems.push(["fragment", "#" + id, 0, expected(el)]);
                }
            }
            return {
                checks, problems,
                expected: document.querySelector('meta[name="testpilot-expected"]')?.content || '',
                references: [...document.querySelectorAll('input[aria-labelledby],textarea[aria-labelledby],select[aria-labelledby]')]
                    .slice(0,100).flatMap((el,index) => {
                        if (!visible(el) || named(el) || el.matches(':disabled,[type=hidden]') ||
                            el.closest('[aria-busy=true]')) return [];
                        const ids = el.getAttribute('aria-labelledby').trim().split(/\\s+/).filter(Boolean);
                        if (!ids.length || ids.some(id => document.getElementById(id))) return [];
                        return [{target:el.id ? '#' + el.id.slice(0,100) : 'labelled field[' + index + ']',
                                 ids:ids.join(' ').slice(0,120), expected:expected(el)}];
                    }),
                fields: [...document.querySelectorAll('input,textarea')].slice(0,160).flatMap((el,index) => {
                    if (!visible(el) || !el.willValidate || el.readOnly || el.matches(':disabled')) return [];
                    checks["Field constraints"]++;
                    const target = el.id ? '#' + el.id.slice(0,100) : 'field[' + index + ']';
                    if (el.required && ['text','email','tel','url','textarea'].includes(el.type)
                            && !named(el) && !el.hasAttribute('aria-labelledby') && !el.placeholder
                            && inspectable(el)) checks["Unnamed candidates"] = (checks["Unnamed candidates"] || 0) + 1;
                    const base = {target, expected:expected(el)};
                    if (['number','date','month','week','datetime-local'].includes(el.type) && el.min && el.max) {
                        const probe = document.createElement('input');
                        probe.type = el.type;
                        probe.value = el.min;
                        const low = probe.valueAsNumber;
                        probe.value = el.max;
                        if (Number.isFinite(low) && Number.isFinite(probe.valueAsNumber) && low > probe.valueAsNumber)
                            return [{...base,actual:'min=' + el.min.slice(0,40) + ', max=' + el.max.slice(0,40)}];
                    }
                    if (['text','search','email','tel','url','password','textarea'].includes(el.type) &&
                        el.maxLength >= 0 && el.minLength > el.maxLength)
                        return [{...base,actual:'minlength=' + el.minLength + ', maxlength=' + el.maxLength}];
                    return [];
                }),
                labels: [...document.querySelectorAll('label[for]')].slice(0,160).flatMap((el,index) => {
                    if (!visible(el) || !el.htmlFor || !el.innerText.trim()) return [];
                    checks["Label associations"]++;
                    return el.control ? [] : [{index, target:el.htmlFor.slice(0,100), expected:expected(el)}];
                }),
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
        # Nearby text may look like a label. Verify the computed role name
        # independently before reporting a missing association.
        if dom["checks"].pop("Unnamed candidates", 0):
            unnamed = await self.browser.bound(page.get_by_role("textbox", name=re.compile("^$")).evaluate_all(
                r"""nodes => nodes.slice(0, 160).flatMap(el => {
                    if (!el.matches("input:required,textarea:required") || !el.willValidate ||
                        !['text','email','tel','url','textarea'].includes(el.type) ||
                        el.readOnly || el.placeholder || el.hasAttribute("aria-labelledby") ||
                        el.closest('[inert],[aria-busy=true],[aria-hidden=true]') ||
                        !el.getClientRects().length || getComputedStyle(el).visibility !== 'visible') return [];
                    const excluded = el.closest('[data-qa-expected]')?.dataset.qaExpected || '';
                    if (excluded.split(/\s+/).some(k => ['label','accessibility'].includes(k))) return [];
                    return [el.id ? '#' + el.id.slice(0,100) :
                        'field[' + Array.from(document.querySelectorAll('input,textarea')).indexOf(el) + ']'];
                })"""))
            for target in unnamed:
                findings[("label", target)] = (
                    "Required text field has no accessible name",
                    f"{target} is required but has an empty accessible name.",
                    "Associate a descriptive label with the field so screen readers can identify it.")
        self.checks = {**dom["checks"], "Images": sum(i["visible"] for i in dom["images"]),
                       "Resource responses": len(self.responses)}
        for category, target, count, exclusions in dom["problems"]:
            if category in exclusions.split() or (category == "ambiguous_id" and
                    "accessibility" in (page_expected | set(exclusions.split()))):
                continue
            findings[(category, target)] = {
                "fragment": ("In-page link has no destination", f"No ID or named anchor matches {target}",
                             "The fragment identifies a destination in this document."),
                "form_owner": ("Control is disconnected from its declared form", "The browser reports element.form is null.",
                               "The form attribute refers to an existing form in this document."),
                "ambiguous_id": ("Referenced ID is duplicated", f"{count} elements share {target}",
                                 "Exactly one element has the referenced ID."),
            }[category]
        for ref in dom["references"]:
            if "accessibility" not in page_expected and not {"accessible_name", "accessibility"} & set(ref["expected"].split()):
                findings[("accessible_name", ref["target"])] = (
                    "Field references missing labels", "No element matches aria-labelledby=" + ref["ids"],
                    "At least one referenced label ID exists in the rendered document.")
        for field in dom["fields"]:
            if "constraints" not in field["expected"].split():
                findings[("constraints", field["target"])] = (
                    "Field minimum exceeds its maximum", field["actual"],
                    "The minimum must not exceed the maximum for this input.")
        for label in dom["labels"]:
            if not {"accessibility", "label"} & set(label["expected"].split()):
                findings[("label", f"label[for={label['target']}]")] = (
                    "Label has no associated form control", "The browser reports label.control is null.",
                    "The label references the ID of a labelable control in this document.")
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
            if category not in page_expected and not (category == "label" and "accessibility" in page_expected)
            and path not in self.browser.config.expected_paths
            and target not in self.browser.config.expected_paths
        ][:24]
