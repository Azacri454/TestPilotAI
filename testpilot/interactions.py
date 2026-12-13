"""Semantic state snapshots and bounded exploration of authorized local interfaces."""

import asyncio
import hashlib
import json
import re

from playwright.async_api import Error as BrowserError

from .model import Scenario
from .navigation import page_url, route_key

NAME = r"\b(open|show|view|next|back|previous|details|preview|browse|toggle|close|menu|help|dismiss|continue|ouvrir|voir|fermer|suivant|précédent|retour|afficher|aide)\b"
MUTATION = r"\b(delete|remove|reset|checkout|order|pay|purchase|submit|send|publish|save|sign|log|register|subscribe|confirm|archive|export|download|upload|uninstall|purge|erase|cancel order|supprimer|payer|acheter|envoyer|enregistrer|confirmer|connexion|déconnecter)\b"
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
    const controls = [...document.querySelectorAll('button,summary,a[href],input,select,textarea,[role]')]
        .filter(el => visible(el) && !el.matches('input[type=hidden]') && (!modal || !visible(modal) || modal.contains(el))).slice(0, 75).flatMap(el => {
            const role = on(el,'role').split(' ')[0] ||
                ({BUTTON:'button',SUMMARY:'summary',A:'link',INPUT:'textbox',SELECT:'combobox',TEXTAREA:'textbox'}[el.tagName]);
            if (!['button','summary','link','tab','menuitem','combobox','textbox','searchbox','spinbutton'].includes(role)) return [];
            const field = el.matches('input,textarea,select');
            return [{role, name:name(el), disabled:el.matches(':disabled,[aria-disabled="true"]'),
                link:el.matches('a[href]'), submit:el.matches('button,input') && el.form && ['submit','reset','image'].includes(el.type),
                type:field ? el.type : '', field:field && !el.readOnly, required:field && el.required,
                expanded:on(el,'aria-expanded'), selected:on(el,'aria-selected'), popup:on(el,'aria-haspopup'),
                target:on(el,'aria-controls'), targetVisible:!!controlled(el) && !!visible(controlled(el)), nav:!!el.closest('nav,[role=navigation],[role=menu],[role=tablist]'),
                open:el.tagName === 'SUMMARY' && !!el.parentElement?.open,
                selection:el.tagName === 'SELECT' ? el.selectedIndex : -1,
                options:el.tagName === 'SELECT' ? [...el.options].slice(0,12).filter(o => !o.disabled && o.value)
                    .map(o => [o.index,text(o.label).slice(0,100)]) : []}];
        });
    const landmarks = [...document.querySelectorAll('h1,h2,dialog[open],[role=dialog],[role=alert],[role=status]')]
        .filter(visible).slice(0,20).map(el => [el.tagName,name(el)]);
    const content = text((document.querySelector('main,[role=main]') || document.body)?.innerText).slice(0, 1000);
    return {controls,landmarks,content,
        dialogs:[...document.querySelectorAll('dialog[open],[role=dialog]')].filter(visible).length};
}"""

CONTROL_STATE = """element => ({
    expanded:element.getAttribute('aria-expanded') || '',
    selected:element.getAttribute('aria-selected') || '',
    open:element.tagName === 'SUMMARY' && Boolean(element.parentElement?.open),
    targetVisible:Boolean(document.getElementById((element.getAttribute('aria-controls') || '').split(/\\s+/)[0])
        ?.getClientRects().length),
    disabled:element.matches(':disabled,[aria-disabled="true"]'),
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
            "landmarks": data["landmarks"], "dialogs": data["dialogs"]}


def semantic_action(control, mode):
    name, role = control["name"], control["role"]
    action = {"name": name, "role": role}
    if mode == "passive" or not name or control["disabled"]:
        return None
    if control["field"] and mode == "functional" and control["type"] in {"text", "search", "email", "url", "tel", "textarea"}:
        if control["required"] or control["type"] in {"email", "url"}:
            return {**action, "kind": "form", "type": control["type"], "required": control["required"]}
    if control["field"] or control["link"] or control["submit"] or re.search(MUTATION, name, re.I):
        return None
    expected = ("expanded" if control["expanded"] in {"true", "false"} else
                "selected" if role == "tab" and control["selected"] == "false" else
                "open" if role == "summary" else "dialog" if control["popup"] == "dialog" else
                "targetVisible" if control["target"] and not control["targetVisible"] else "")
    if (expected or role == "tab" or control["popup"] in {"menu", "listbox", "true"} or
            role in {"menuitem", "link"} and control["nav"] or
            role == "button" and (control["nav"] or re.search(NAME, name, re.I))):
        if role == "tab" and control["selected"] == "true":
            return None
        return {**action, "kind": "click", "expected": expected}
    return None


def available_actions(control, mode):
    single = semantic_action(control, mode)
    if single:
        return [single]
    if (mode == "passive" or control["disabled"] or not control["name"] or control["type"] != "select-one"
            or not (control["nav"] or control["target"]) or re.search(MUTATION, control["name"], re.I)):
        return []
    options = control["options"]
    return [{"kind": "select", "role": "combobox", "name": control["name"], "choice": label, "expected": ""}
            for index, label in options
            if index != control["selection"] and label and not re.search(MUTATION, label, re.I)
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
            return current[expected] != baseline[expected] and (expected != "selected" or current[expected] == "true")
    return after["id"] != before["id"]


async def click(browser, page, action, before):
    if not browser.accepts(page.url):
        return None, "Navigation left the approved origin."
    locator = target_locator(page, action)
    if await browser.bound(locator.count()) != 1:
        return None, "The named control is absent or ambiguous."
    baseline = await browser.bound(locator.evaluate(CONTROL_STATE))
    if baseline["disabled"]:
        return None, "The control is disabled."
    if action["kind"] == "select":
        if not await browser.bound(locator.evaluate("(el) => el.matches('select:not([multiple])')")):
            return None, "The named control is not a native dropdown."
        await browser.action(page, f"Choose {action['choice']} in {action['name']}",
                             lambda: locator.select_option(label=action["choice"]))
    else:
        if baseline["unsafe"]:
            return None, "The control cannot be activated safely."
        await browser.action(page, "Activate " + action["name"], locator.click)
    deadline = asyncio.get_running_loop().time() + browser.render_ms / 1000
    while True:
        if not browser.accepts(page.url):
            return None, "Navigation left the approved origin."
        try:
            after = await snapshot(browser, page)
        except BrowserError:
            if asyncio.get_running_loop().time() >= deadline:
                raise
            await asyncio.sleep(0.07)
            continue
        if await observed_change(browser, page, action, before, after, baseline):
            return after, baseline
        if asyncio.get_running_loop().time() >= deadline:
            return after, baseline
        await asyncio.sleep(0.07)


async def check_form(browser, page, case):
    action = case.data["action"]
    locator = target_locator(page, action)
    if await browser.bound(locator.count()) != 1 or not await browser.bound(locator.evaluate(
        "(el) => el.matches('input,textarea') && !el.readOnly && !el.disabled && "
        "['text','search','email','url','tel','textarea'].includes(el.type)"
    )):
        return {"passed": None, "actual": "The field is unavailable or cannot be filled safely."}
    samples = []
    if action["required"]:
        samples.append(("", "valueMissing"))
    if action["type"] in {"email", "url"}:
        samples.append(("invalid-example", "typeMismatch"))
    issues = []
    tested = 0
    for value, flag in samples:
        await browser.action(page, "Check " + flag + " for " + action["name"], lambda: locator.fill(value))
        observed = await browser.bound(locator.evaluate(
            "(el, input) => ({applied:el.value === input.value, invalid:el.validity[input.flag]})",
            {"value": value, "flag": flag}))
        if not observed["applied"]:
            continue
        tested += 1
        if not observed["invalid"]:
            issues.append(finding(case, "validation." + flag, "Field validation did not reject fictional input",
                                  f"{flag} was false after entering the test value.", f"Native {flag} validation rejects the value."))
    return {"passed": False if issues else True if tested == len(samples) else None,
            "actual": f"Checked {tested} of {len(samples)} native validation conditions", "findings": issues}


async def evaluate_interaction(browser, page, case):
    if browser.config.testing_mode == "passive" or not browser.config.authorized or browser.fixture:
        return {"passed": None, "actual": "Stateful actions require approved local interaction."}
    response = await browser.goto(page, case.url)
    if not response or not response.ok:
        return {"passed": None, "actual": "The starting page could not be restored."}
    await browser.wait_for_render(page)
    before = await snapshot(browser, page)
    for step in case.data["trail"]:
        if before["id"] != step["source"]:
            return {"passed": None, "actual": "The recorded path could not be restored."}
        current, _ = await click(browser, page, step["action"], before)
        if not current:
            return {"passed": None, "actual": "A preceding control could not be replayed."}
        before = current
    if before["id"] != case.data["state"]:
        return {"passed": None, "actual": "The source state changed before the action."}
    if case.kind in {"form_check", "layout_check"} and browser.config.testing_mode != "functional":
        return {"passed": None, "actual": "This check requires Functional Testing."}
    if case.kind == "form_check":
        action = case.data["action"]
        if not any(semantic_action(control, "functional") == action for control in before["controls"]):
            return {"passed": None, "actual": "The field is no longer eligible."}
        return await check_form(browser, page, case)
    if case.kind == "layout_check":
        await browser.action(page, "Inspect a 390 px viewport", lambda: page.set_viewport_size({"width": 390, "height": 844}))
        width = await browser.bound(page.evaluate(
            "() => ({page:document.documentElement.scrollWidth, viewport:innerWidth})"))
        issues = []
        if width["page"] > width["viewport"] + 12 and case.data.get("path") not in browser.config.expected_paths:
            issues.append(finding(case, "layout", "Document overflows a mobile viewport",
                                  f"Document {width['page']} px, viewport {width['viewport']} px",
                                  "Primary content fits the viewport without document-level horizontal overflow."))
        return {"passed": not issues, "actual": "Measured mobile document width", "findings": issues}
    action = case.data["action"]
    if not any(action in available_actions(control, browser.config.testing_mode) for control in before["controls"]):
        return {"passed": None, "actual": "The recorded action is no longer eligible."}
    after, baseline = await click(browser, page, action, before)
    if after is None:
        return {"passed": None, "actual": baseline}
    browser.client_route(before["url"], after["url"])
    issues = []
    expected = action["expected"]
    success = await observed_change(browser, page, action, before, after, baseline)
    if expected and not success:
        issues.append(finding(case, "interaction", "Control did not produce its announced state",
                              f"The observable {expected} state did not change.", f"The control changes its {expected} state."))
    return {"passed": False if issues else True if success else None, "findings": issues, "state": after,
            "actual": "Reached a different application state" if after["id"] != before["id"] else "No observable state change"}


class StateCoverage:
    """Track the observed state graph and offer typed scenarios within the existing queue."""

    def __init__(self, mode):
        self.mode = mode
        self.states = {}
        self.transitions = {}
        self.functional_keys = set()

    def observe(self, case, result, planner):
        source = self.states.get(case.data.get("state"))
        if source is not None:
            source["checks"][case.key]["status"] = "inaccessible" if result.get("passed") is None else "tested"
            source["checks"][case.key]["outcome"] = result.get("actual", "")
            source["errors"].extend(issue["signature"] for issue in result.get("findings", []))
        surface = result.get("state")
        if not surface:
            return
        identifier = surface["id"]
        if source is not None and case.kind == "interaction":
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
            actions = available_actions(control, self.mode)
            name = control["name"] or control["role"]
            if not actions and not control["link"]:
                eligible_when_functional = semantic_action(control, "functional")
                skipped_kind = "form_check" if eligible_when_functional and eligible_when_functional["kind"] == "form" else "interaction"
                checks[f"state:{identifier}:{index}"] = {
                    "name": name, "kind": skipped_kind,
                    "status": "inaccessible" if control["disabled"] else "skipped",
                    "outcome": "Disabled when observed." if control["disabled"] else "No eligible action in this mode.",
                }
            for option, action in enumerate(actions):
                key = f"state:{identifier}:{index}:{option}"
                kind = "form_check" if action["kind"] == "form" else "interaction"
                title = f"{name} · {action['choice']}" if action["kind"] == "select" else name
                checks[key] = {"name": title, "kind": kind, "status": "untested"}
                identity = (surface["url"], title, action.get("type"), action.get("required"))
                if kind == "form_check" and identity in self.functional_keys:
                    checks[key].update(status="skipped", outcome="Equivalent field already scheduled on this URL.")
                    continue
                if len(trail) < DEPTH_LIMIT and len(planner.pending) + len(planner.completed) < planner.capacity:
                    risk = 82 if kind == "form_check" else 63 - 4 * len(trail)
                    planner.offer(Scenario(key, title, kind, case.url, risk,
                                          data={"state": identifier, "trail": trail, "action": action}))
                    if kind == "form_check":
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
