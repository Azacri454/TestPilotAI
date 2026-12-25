"""Semantic state snapshots and bounded exploration of authorized interfaces."""

import asyncio
import hashlib
import json
import re

from playwright.async_api import Error as BrowserError

from .browser import read_only_url, staging_read
from .model import Scenario, origin
from .navigation import mutation_label, page_url, route_key

NAME = r"\b(open|show|view|next|back|previous|details|preview|browse|toggle|close|menu|help|dismiss|continue|ouvrir|voir|fermer|suivant|précédent|retour|afficher|aide)\b"
EXTERNAL_NAME = r"\b(open|show|view|details|preview|browse|toggle|close|menu|help|dismiss|ouvrir|voir|fermer|afficher|aide)\b"
STATE_LIMIT = 80
DEPTH_LIMIT = 5

SNAPSHOT = """() => {
    const visible = el => el.getClientRects().length && getComputedStyle(el).visibility === 'visible' &&
        !el.closest('[inert],[aria-hidden="true"]');
    const text = value => (value || '').replace(/\\s+/g, ' ').trim();
    const labelText = label => {
        const copy = label.cloneNode(true);
        copy.querySelectorAll('input,select,textarea,button,[aria-hidden=true]').forEach(node => node.remove());
        return copy.textContent;
    };
    const name = el => text((el.getAttribute('aria-labelledby') || '').split(/\\s+/)
        .map(id => document.getElementById(id)?.textContent).filter(Boolean).join(' ') ||
        el.getAttribute('aria-label') || [...(el.labels || [])].map(labelText).join(' ') ||
        (el.matches('input,select,textarea') ? '' : el.innerText) || el.title).slice(0, 100);
    const on = (el, attr) => el.getAttribute(attr) || '';
    const controlled = el => document.getElementById(on(el,'aria-controls').split(/\\s+/)[0]);
    const modal = document.querySelector('dialog:modal,[role=dialog][aria-modal=true]:not([hidden])');
    // Ordinary links already have a separate navigation inventory. Do not let
    // repeated navigation bars or decorative ARIA roles crowd out controls.
    const candidates = [...document.querySelectorAll('button,summary,input,select,textarea,[role=button],[role=tab],[role=menuitem],[role=link],[role=combobox],[role=textbox],[role=searchbox],[role=spinbutton]')].slice(0,300);
    const anchors = [...document.querySelectorAll('a[href]:not([role])')].slice(0,150);
    const controls = candidates.concat(anchors)
        .filter(el => visible(el) && !el.matches('input[type=hidden]') && (!modal || !visible(modal) || modal.contains(el))).slice(0, 75).flatMap(el => {
            const role = on(el,'role').split(' ')[0] ||
                ({BUTTON:'button',SUMMARY:'summary',A:'link',INPUT:'textbox',SELECT:'combobox',TEXTAREA:'textbox'}[el.tagName]);
            if (!['button','summary','link','tab','menuitem','combobox','textbox','searchbox','spinbutton'].includes(role)) return [];
            const field = el.matches('input,textarea,select');
            return [{role, name:name(el), disabled:el.matches(':disabled,[aria-disabled="true"]'),
                link:el.matches('a[href]'), submit:el.matches('button,input') && el.form && ['submit','reset','image'].includes(el.type),
                form:!!el.form || !!el.closest('form'), editable:el.isContentEditable,
                sensitive:/password|passcode|credit|card|payment|billing|cc-|cvv|cvc|iban|one-time-code|otp|token|captcha|robot|human verification|روبوت|لست آلي|تحقق بشري/i.test(
                    [el.name,el.id,el.autocomplete,el.placeholder,name(el),el.form?.getAttribute('action')].join(' ')) ||
                    !!el.form?.querySelector('input[type=password],input[autocomplete^="cc-"]'),
                outOfScope:el.matches('a[href]') && el.origin !== location.origin,
                type:field ? el.type : '', field:field && !el.readOnly, required:field && el.required,
                pressed:on(el,'aria-pressed'), expanded:on(el,'aria-expanded'), selected:on(el,'aria-selected'), popup:on(el,'aria-haspopup'),
                target:on(el,'aria-controls'), targetVisible:!!controlled(el) && !!visible(controlled(el)), nav:!!el.closest('nav,[role=navigation],[role=menu],[role=tablist]'),
                open:el.tagName === 'SUMMARY' && !!el.parentElement?.open,
                selection:el.tagName === 'SELECT' ? el.selectedIndex : -1,
                options:el.tagName === 'SELECT' ? [...el.options].slice(0,12).filter(o => !o.disabled && o.value)
                    .map(o => [o.index,text(o.label).slice(0,100)]) : []}];
        });
    const landmarks = [...document.querySelectorAll('h1,h2,dialog[open],[role=dialog],[role=alert],[role=status]')]
        .filter(visible).slice(0,20).map(el => [el.tagName,name(el)]);
    const content = text((document.querySelector('main,[role=main]') || document.body)?.innerText).slice(0, 1000);
    return {controls,landmarks,content,modal:!!modal && !!visible(modal),
        dialogs:[...document.querySelectorAll('dialog[open],[role=dialog]')].filter(visible).length};
}"""

CONTROL_STATE = """element => ({
    expanded:element.getAttribute('aria-expanded') || '',
    pressed:element.getAttribute('aria-pressed') || '',
    selected:element.getAttribute('aria-selected') || '',
    hiddenPanel:(() => {
        const id = element.getAttribute('aria-controls')?.trim();
        if (!id || id.includes(' ')) return '';
        const panel = document.getElementById(id);
        if (!panel) return '';
        const style = getComputedStyle(panel);
        return style.display === 'none' || style.visibility === 'hidden' ? id : '';
    })(),
    open:element.tagName === 'SUMMARY' && Boolean(element.parentElement?.open),
    targetVisible:Boolean(document.getElementById((element.getAttribute('aria-controls') || '').split(/\\s+/)[0])
        ?.getClientRects().length),
    disabled:element.matches(':disabled,[aria-disabled="true"]'),
    externalUnsafe:!!element.form || !!element.closest('form') || element.isContentEditable,
    unsafe:element.matches('input,select,textarea,a[href]') ||
        Boolean(element.form && ['submit','reset','image'].includes(element.type))
})"""


def state_id(url, snapshot):
    raw = json.dumps((url, snapshot), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


async def snapshot(browser, page):
    data = await browser.bound(page.evaluate(SNAPSHOT))
    url = page_url(page.url)
    return {"id": state_id(url, data), "url": url, "controls": data["controls"],
            "landmarks": data["landmarks"], "dialogs": data["dialogs"], "modal": data["modal"]}


def external_skip_reason(control, mode):
    if control["outOfScope"]:
        return "The link leaves the approved origin."
    if mode == "functional" and control.get("sensitive"):
        return "Sensitive field or form excluded from staging tests."
    if control["form"] or control["submit"]:
        return "Form-associated controls are excluded from external interaction."
    if control["editable"] or control["field"] or control["type"]:
        return "Data entry and selection are excluded from external interaction."
    if mutation_label(control["name"]):
        return "The control may change data or session state."
    return "The control does not clearly indicate a read-only navigation or display action."


def semantic_action(control, mode, restricted=False):
    name, role = control["name"], control["role"]
    action = {"name": name, "role": role}
    if mode == "passive" or not name or control["disabled"]:
        return None
    if restricted and mode == "functional" and (
            control.get("sensitive") or mutation_label(name) or control["editable"] or control["submit"]
            or re.search(r"payment|transfer|billing|donate|charge|refund|buy|activate account", name, re.I)):
        return None
    if control["field"] and mode == "functional" and control["type"] in {"text", "search", "email", "url", "tel", "textarea"}:
        if control["required"] or control["type"] in {"email", "url"}:
            return {**action, "kind": "form", "type": control["type"], "required": control["required"]}
    if (control["field"] or control["link"] or control["submit"] or mutation_label(name)
            or restricted and (control["form"] or control["editable"] or control["type"])):
        return None
    expected = ("expanded" if control["expanded"] in {"true", "false"} else
                "selected" if role == "tab" and control["selected"] == "false" else
                "open" if role == "summary" else "dialog" if control["popup"] == "dialog" else
                "targetVisible" if control["target"] and not control["targetVisible"] else "")
    if (expected or role == "tab" or control["popup"] in {"menu", "listbox", "true"} or
            role in {"menuitem", "link"} and control["nav"] or
            role == "button" and (control["nav"] or re.search(EXTERNAL_NAME if restricted else NAME, name, re.I))):
        if role == "tab" and control["selected"] == "true":
            return None
        # A pressed state supplies an oracle only after the existing safety checks.
        if not expected and role == "button" and control.get("pressed") in {"true", "false"}:
            expected = "pressed"
        return {**action, "kind": "click", "expected": expected}
    return None


def available_actions(control, mode, restricted=False):
    single = semantic_action(control, mode, restricted)
    if single:
        return [single]
    if (restricted and mode in {"interactive", "functional"} and control["type"] == "select-one"
            and control["role"] == "combobox" and control["name"] and not mutation_label(control["name"])
            and not any(control.get(k) for k in ("form", "disabled", "editable", "sensitive", "submit", "link"))):
        return [{"kind": "focus", "name": control["name"], "role": "combobox"}]
    if (restricted or mode == "passive" or control["disabled"] or not control["name"] or control["type"] != "select-one"
            or not (control["nav"] or control["target"]) or mutation_label(control["name"])):
        return []
    options = control["options"]
    return [{"kind": "select", "role": "combobox", "name": control["name"], "choice": label, "expected": ""}
            for index, label in options
            if index != control["selection"] and label and not mutation_label(label)
            and sum(text == label for _, text in options) == 1][:4]


def finding(case, category, title, actual, expected):
    scoped = case.data.get("action", {})
    target = f"{case.url}|{scoped.get('role', '')}|{case.title}|{scoped.get('expected', '')}"
    return {"signature": f"{target}|{category}", "category": category,
            "target": case.title, "title": title, "actual": actual, "expected": expected}


def target_locator(page, action):
    if action["role"] == "summary":
        # Chromium exposes native details summaries as a toggle without a cross-browser ARIA role.
        return page.locator("summary").filter(has_text=re.compile(r"^\s*" + re.escape(action["name"]) + r"\s*$"))
    return page.get_by_role(action["role"], name=action["name"], exact=True)


async def observed_change(browser, page, action, before, after, baseline):
    expected = action["expected"]
    if expected == "dialog":
        return after["dialogs"] > before["dialogs"]
    if expected:
        locator = target_locator(page, action)
        if await browser.bound(locator.count()) == 1:
            current = await browser.bound(locator.evaluate(CONTROL_STATE))
            if expected in {"expanded", "selected"} and current[expected] == "true" and baseline["hiddenPanel"]:
                if current["hiddenPanel"] == baseline["hiddenPanel"]:
                    return False
            if expected == "pressed":
                return current[expected] in {"true", "false"} and current[expected] != baseline[expected]
            return current[expected] != baseline[expected] and (expected != "selected" or current[expected] == "true")
    return after["id"] != before["id"]


async def click(browser, page, action, before):
    if not browser.accepts(page.url):
        return None, "Navigation left the approved origin.", "skipped"
    locator = target_locator(page, action)
    count = await browser.bound(locator.count())
    if count > 1:
        return None, "Multiple controls have the same accessible name.", "skipped"
    if not count:
        return None, "The named control is unavailable.", "inaccessible"
    baseline = await browser.bound(locator.evaluate(CONTROL_STATE))
    if baseline["disabled"]:
        return None, "The control is disabled.", "inaccessible"
    restricted = browser.config.restricted_interaction
    if restricted and (baseline["externalUnsafe"] or action["kind"] != "click"):
        return None, "The control is associated with a form or data entry.", "skipped"
    interaction = await browser.arm_interaction(page) if restricted else None
    if interaction and interaction.blocked:
        return None, interaction.blocked, "skipped"
    if action["kind"] == "select":
        if not await browser.bound(locator.evaluate("(el) => el.matches('select:not([multiple])')")):
            return None, "The named control is not a native dropdown.", "inaccessible"
        await browser.action(page, f"Choose {action['choice']} in {action['name']}",
                             lambda: locator.select_option(label=action["choice"]))
    else:
        if baseline["unsafe"]:
            return None, "The control cannot be activated safely.", "skipped"
        try:
            await browser.action(page, "Activate " + action["name"], lambda: locator.click(no_wait_after=restricted))
        except (BrowserError, TimeoutError):
            if interaction and interaction.blocked:
                return None, interaction.blocked, "skipped"
            raise
    deadline = asyncio.get_running_loop().time() + browser.render_ms / 1000
    while True:
        if interaction and interaction.blocked:
            return None, interaction.blocked, "skipped"
        if (not browser.accepts(page.url) or (restricted and not read_only_url(page.url))
                or (browser.config.staging and not staging_read(page.url))):
            return None, "The control attempted to leave the approved read-only routes.", "skipped"
        try:
            after = await snapshot(browser, page)
        except BrowserError:
            if asyncio.get_running_loop().time() >= deadline:
                raise
            await asyncio.sleep(0.07)
            continue
        changed = await observed_change(browser, page, action, before, after, baseline)
        if interaction and interaction.blocked:
            return None, interaction.blocked, "skipped"
        if changed or asyncio.get_running_loop().time() >= deadline:
            return after, baseline, None
        await asyncio.sleep(0.07)


async def check_form(browser, page, case):
    action = case.data["action"]
    locator = target_locator(page, action)
    if await browser.bound(locator.count()) != 1 or not await browser.bound(locator.evaluate(
        "(el) => el.matches('input,textarea') && !el.readOnly && !el.disabled && "
        "['text','search','email','url','tel','textarea'].includes(el.type)"
    )):
        return {"passed": None, "actual": "The field is unavailable or cannot be filled safely."}
    if browser.config.staging and await browser.bound(locator.input_value()):
        return {"passed": None, "actual": "Pre-filled staging field skipped.", "interaction_status": "skipped"}
    samples = []
    if action["required"]:
        samples.append(("", "valueMissing"))
    if action["type"] in {"email", "url"}:
        samples.append(("invalid-example", "typeMismatch"))
    issues = []
    tested = 0
    observations = []
    for value, flag in samples:
        if browser.config.staging:
            guard = browser.interaction_guards[page]
            if guard.blocked or not guard.armed:
                return {"passed": None, "actual": guard.blocked or "Network isolation unavailable."}
            if not await browser.bound(locator.evaluate(
                "(el, type) => el.type === type && el.willValidate && !el.readOnly && !el.disabled", action["type"]
            )):
                return {"passed": None, "actual": "Field eligibility changed.", "interaction_status": "skipped"}
        await browser.action(page, "Check " + flag + " for " + action["name"], lambda: locator.fill(value))
        observed = await browser.bound(locator.evaluate(
            "(el, input) => ({applied:el.value === input.value, invalid:el.validity[input.flag]})",
            {"value": value, "flag": flag}))
        observations.append({"condition": flag, "expected": True, "actual": observed["invalid"],
                             "applied": observed["applied"]})
        if not observed["applied"]:
            continue
        tested += 1
        if not observed["invalid"]:
            issues.append(finding(case, "validation." + flag, "Field validation did not reject fictional input",
                                  f"{flag} was false after entering the test value.", f"Native {flag} validation rejects the value."))
    if browser.config.staging:
        await asyncio.sleep(min(browser.render_ms, 250) / 1000)
    return {"passed": False if issues else True if tested == len(samples) else None,
            "validation": observations, "expected": "Browser rejects each invalid sample without submission.",
            "actual": f"Checked {tested} of {len(samples)} native validation conditions", "findings": issues}


async def check_dropdown_focus(browser, page, action):
    """Observe focus in a disposable offline context. Never choose an option."""
    guard = await browser.arm_interaction(page)
    locator = target_locator(page, action)
    expected = "The dropdown receives focus without changing the selection."
    def skipped(reason):
        return {"passed": None, "expected": expected, "actual": reason, "interaction_status": "skipped"}

    if guard.blocked or await browser.bound(locator.count()) != 1:
        return skipped(guard.blocked or "Could not identify a unique dropdown.")
    original = page.url
    result = await browser.action(page, "Focus dropdown without selecting: " + action["name"],
        lambda: locator.evaluate("""async el => {
            if (!el.matches('select:not([multiple]):enabled') || el.form || el.isContentEditable ||
                el.closest('form,[inert],[aria-disabled=true],[aria-hidden=true]') ||
                el.matches(':focus') || el.tabIndex < 0) return null;
            const index = el.selectedIndex, value = el.value;
            el.focus();
            await new Promise(resolve => setTimeout(resolve, 100));
            return {focused: el.isConnected && el.matches(':focus'),
                    unchanged: el.selectedIndex === index && el.value === value};
        }"""))
    if guard.blocked or original != page.url or not result:
        return skipped(guard.blocked or "A stable focus check was unavailable.")
    passed = result["focused"] and result["unchanged"]
    actual = ("Dropdown received focus. Selection unchanged. Option behavior was not tested." if passed
              else "Selection changed during focus." if not result["unchanged"] else "Dropdown did not retain focus.")
    return {"passed": True if passed else None, "expected": expected, "actual": actual,
            "dropdown_focus_verified": passed,
            "interaction_status": "tested" if passed else "inaccessible"}


async def evaluate_interaction(browser, page, case):
    config = browser.config
    if (config.testing_mode == "passive" or not config.authorized or not config.allowed_origin
            or origin(config.allowed_origin) != browser.site or browser.fixture):
        return {"passed": None, "actual": "Stateful actions require authorization for this exact origin."}
    if config.staging:
        browser.require_approval()
    response = await browser.goto(page, case.url)
    if not response or not response.ok:
        return {"passed": None, "actual": "The starting page could not be restored."}
    if config.restricted_interaction:
        await browser.settle_document(page)
    await browser.wait_for_render(page)
    if config.staging:
        if not browser.accepts(page.url) or not staging_read(page.url):
            return {"passed": None, "actual": "The restored page is outside the approved staging scope."}
        await browser.arm_interaction(page)
    before = await snapshot(browser, page)
    for step in case.data["trail"]:
        if before["id"] != step["source"]:
            return {"passed": None, "actual": "The recorded path could not be restored."}
        if config.staging and not any(step["action"] in available_actions(c, "functional", True)
                                      for c in before["controls"]):
            return {"passed": None, "actual": "The preceding action is no longer eligible."}
        current, detail, status = await click(browser, page, step["action"], before)
        if not current:
            return {"passed": None, "actual": f"A preceding control could not be replayed. {detail}",
                    "interaction_status": status}
        before = current
    if before["id"] != case.data["state"]:
        return {"passed": None, "actual": "The source state changed before the action."}
    if case.kind in {"form_check", "layout_check"} and browser.config.testing_mode != "functional":
        return {"passed": None, "actual": "This check requires Functional Testing."}
    if case.kind == "form_check":
        action = case.data["action"]
        if not any(semantic_action(control, "functional", config.restricted_interaction) == action for control in before["controls"]):
            return {"passed": None, "actual": "The field is no longer eligible."}
        return await check_form(browser, page, case)
    if case.kind == "layout_check":
        await browser.action(page, "Inspect a 390 px viewport", lambda: page.set_viewport_size({"width": 390, "height": 844}))
        # Give resize handlers and responsive rules a chance to run.
        await asyncio.sleep(min(browser.render_ms, 250) / 1000)
        width = await browser.bound(page.evaluate(
            "() => ({page:document.documentElement.scrollWidth, viewport:innerWidth})"))
        issues = []
        if width["page"] > width["viewport"] + 12 and case.data.get("path") not in browser.config.expected_paths:
            issues.append(finding(case, "layout", "Document overflows a mobile viewport",
                                  f"Document {width['page']} px, viewport {width['viewport']} px",
                                  "Primary content fits the viewport without document-level horizontal overflow."))
        return {"passed": not issues, "viewport": width,
                "actual": f"Document {width['page']} px, viewport {width['viewport']} px",
                "expected": "Document width within 12 px of the viewport.", "findings": issues}
    action = case.data["action"]
    if not any(action in available_actions(control, config.testing_mode, config.restricted_interaction) for control in before["controls"]):
        return {"passed": None, "actual": "The recorded action is no longer eligible."}
    if action["kind"] == "focus":
        return await check_dropdown_focus(browser, page, action)
    after, baseline, status = await click(browser, page, action, before)
    if after is None:
        return {"passed": None, "actual": baseline, "interaction_status": status}
    browser.client_route(before["url"], after["url"])
    issues = []
    expected = action["expected"]
    success = await observed_change(browser, page, action, before, after, baseline)
    if expected and not success:
        actual = f"The observable {expected} state did not change."
        expectation = f"The control changes its {expected} state."
        if expected == "pressed":
            actual = f"aria-pressed did not switch from {baseline['pressed']} to the opposite boolean state."
            expectation = "Activating a toggle changes its declared aria-pressed state."
        if expected in {"expanded", "selected"} and baseline["hiddenPanel"]:
            locator = target_locator(page, action)
            if await browser.bound(locator.count()) == 1:
                current = await browser.bound(locator.evaluate(CONTROL_STATE))
                if current[expected] == "true" and current["hiddenPanel"] == baseline["hiddenPanel"]:
                    actual = f"aria-{expected} is true but the controlled panel remains hidden."
                    expectation = "Activating the control reveals its declared panel."
        issues.append(finding(case, "interaction", "Control did not produce its announced state", actual, expectation))
    return {"passed": False if issues else True if success else None, "findings": issues, "state": after,
            "interaction_status": "tested",
            "expected": issues[0]["expected"] if issues else
                        f"Change the announced {expected} state" if expected else "Observable interface change",
            "actual": issues[0]["actual"] if issues else
                      "Reached a different application state" if after["id"] != before["id"] else "No observable state change"}


class StateCoverage:
    """Track the observed state graph and offer typed scenarios within the existing queue."""

    def __init__(self, mode, restricted=False):
        self.mode = mode
        self.restricted = restricted
        self.states = {}
        self.transitions = {}
        self.functional_keys = set()

    def observe(self, case, result, planner):
        source = self.states.get(case.data.get("state"))
        if source is not None:
            source["checks"][case.key]["status"] = result.get(
                "interaction_status", "inaccessible" if result.get("passed") is None else "tested")
            source["checks"][case.key]["outcome"] = result.get("actual", "")
            source["errors"].extend(issue["signature"] for issue in result.get("findings", []))
        surface = result.get("state")
        if not surface:
            return
        identifier = surface["id"]
        if source is not None and case.kind == "interaction" and identifier != case.data["state"]:
            self.transitions[case.key] = {"source": case.data["state"], "target": identifier, "action": case.title}
        if identifier in self.states or len(self.states) >= STATE_LIMIT:
            return
        trail = case.data.get("trail", [])
        if case.kind == "interaction":
            trail = [*trail, {"source": case.data["state"], "action": case.data["action"]}]
        checks = {}
        self.states[identifier] = {**surface, "checks": checks,
                                   "errors": [issue["signature"] for issue in result.get("findings", [])]}
        for index, control in enumerate(surface["controls"]):
            actions = available_actions(control, self.mode, self.restricted)
            name = control["name"] or control["role"]
            excluded_link = self.restricted and control["link"] and (
                control["outOfScope"] or control["form"] or control["editable"] or control["disabled"] or mutation_label(name))
            if not actions and (not control["link"] or excluded_link):
                eligible_when_functional = semantic_action(control, "functional")
                skipped_kind = "form_check" if eligible_when_functional and eligible_when_functional["kind"] == "form" else "interaction"
                checks[f"state:{identifier}:{index}"] = {
                    "name": name, "kind": skipped_kind,
                    "status": "inaccessible" if control["disabled"] else "skipped",
                    "outcome": ("Disabled when observed." if control["disabled"] else
                                external_skip_reason(control, self.mode) if self.restricted else "No eligible action in this mode."),
                }
            for option, action in enumerate(actions):
                key = f"state:{identifier}:{index}:{option}"
                kind = "form_check" if action["kind"] == "form" else "interaction"
                title = f"{name} · {action['choice']}" if action["kind"] == "select" else name
                if action["kind"] == "focus":
                    title = f"Dropdown focus only · {name}"
                checks[key] = {"name": title, "kind": kind, "status": "untested"}
                identity = (surface["url"], title, action.get("type"), action.get("required"))
                if (kind == "form_check" or action["kind"] == "focus") and identity in self.functional_keys:
                    checks[key].update(status="skipped", outcome="Equivalent field already scheduled on this URL.")
                    continue
                if len(trail) < DEPTH_LIMIT and len(planner.pending) + len(planner.completed) < planner.capacity:
                    risk = 82 if kind == "form_check" else 25 if action["kind"] == "focus" else 63 - 4 * len(trail)
                    planner.offer(Scenario(key, title, kind, case.url, risk,
                                          data={"state": identifier, "trail": trail, "action": action}))
                    if kind == "form_check" or action["kind"] == "focus":
                        self.functional_keys.add(identity)
                else:
                    checks[key]["outcome"] = "State depth or scenario queue limit reached."
        layout_identity = ("layout", surface["url"])
        if self.mode == "functional" and not trail and layout_identity not in self.functional_keys:
            key = f"state:{identifier}:layout"
            checks[key] = {"name": "Mobile viewport", "kind": "layout_check", "status": "untested"}
            if len(planner.pending) + len(planner.completed) < planner.capacity:
                planner.offer(Scenario(key, "Mobile viewport", "layout_check", case.url, 78,
                                      data={"state": identifier, "trail": trail, "path": route_key(surface["url"])}))
                self.functional_keys.add(layout_identity)

    def summary(self):
        checks = [check for node in self.states.values() for check in node["checks"].values()]
        statuses = ("tested", "untested", "inaccessible", "skipped")
        interactions = {status: sum(check["kind"] == "interaction" and check["status"] == status for check in checks)
                        for status in statuses}
        functional = {status: sum(check["kind"] in {"form_check", "layout_check"} and check["status"] == status
                                  for check in checks) for status in statuses}
        return {"states": len(self.states), "transitions": len(self.transitions), "interactions": interactions,
                "functional": functional, "state_limit_reached": len(self.states) >= STATE_LIMIT}

    def graph(self):
        return {"nodes": list(self.states.values()), "edges": list(self.transitions.values()), **self.summary()}
