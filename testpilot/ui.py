"""Python-authored NiceGUI workspace."""
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

import networkx as nx
import plotly.graph_objects as go
from nicegui import app, ui, run as background
from pydantic import ValidationError

from .presentation import benchmark_summary, certificate_failure, comparison, describe, document_coverage, record, related, verdict
from .report import bug_files
from .controller import ROOT, Controller
from .approvals import SCOPES, dashboard as admin_dashboard, notify_admin
from .demo import BUGS, fixture
from .mission import LOCAL_FAULTS, automatic_plan, isolated_target, LABELS, ISOLATED, mode_for, per_capability, primary_graph
from .report import REPORT_STYLE, page_results, planning_summary, render_report, report_bundle, report_pdf, result_document
from playwright.sync_api import Error as PlaywrightError
from .model import Config, FAULTS, SCAN_MODES, TESTING_MODES, origin, origin_url, website_url

DATA = Path(os.environ.get("TESTPILOT_DATA", ROOT / ".testpilot")).resolve()
DEMO_PORT = int(os.getenv("TESTPILOT_DEMO_PORT", "8081"))
DEMO = f"http://127.0.0.1:{DEMO_PORT}/"
JURY = False
CORE = Controller(DATA)
STORE = CORE.store
MEDIA = DATA / "evidence"
NAV = {"Dashboard": "dashboard", "Agent Workspace": "smart_toy", "Test Cases": "fact_check",
       "Bug Center": "bug_report", "Multi-User Lab": "groups", "Chaos Lab": "bolt", "Site Map": "hub",
       "Benchmark": "bar_chart", "Reports": "folder_open", "Settings": "settings"}

STYLE = """
body{background:#10151e!important;color:#edf3fd;font-family:Inter,'Segoe UI',sans-serif}
.q-header{background:#141b27;border-bottom:1px solid #2a3648;color:#eef4ff}
.q-drawer{background:#121925;color:#d7e4f8;border-right:1px solid #2a3648}
.q-card.panel{background:#171f2c;border:1px solid #2a3648;border-radius:14px;box-shadow:none}
.q-item.nav{border-radius:8px;margin:3px 9px;min-height:42px}
.q-item.nav.active{background:#233953;color:#bbd6ff}.q-item.nav:hover{background:#202d41}
.q-field--outlined .q-field__control:before{border-color:#40516a}
.muted{color:#a7b5ca}.mono{font-family:Consolas,monospace}
.app-content{max-width:1440px;margin:auto;padding:28px clamp(16px,3vw,44px) 45px}
.h1{font-size:clamp(26px,4vw,38px);font-weight:720;letter-spacing:-.04em}
.kpi{font-size:32px;font-weight:680;color:#f2f7ff;line-height:1.15}
.q-btn{border-radius:8px;text-transform:none}
.log-row{border-bottom:1px solid #293549;padding:8px 0;width:100%;overflow-wrap:anywhere}
.frame{background:#101722;border:1px solid #2e3e55;border-radius:10px;min-height:180px;overflow:hidden}
"""


def panel():
    return ui.card().classes("panel w-full p-5 gap-3")


def title(text, note=""):
    ui.label(text).classes("text-lg font-semibold")
    if note:
        ui.label(note).classes("muted text-sm")


def plot(figure, height=300):
    figure.update_layout(template="plotly_dark", paper_bgcolor="#171f2c", plot_bgcolor="#141c29",
                         font_color="#d8e4f6", margin=dict(l=45, r=20, t=24, b=40), height=height)
    # NiceGUI's asynchronous resize observer can outlive a chart during navigation.
    # Size at mount and let narrow containers scroll after a viewport change.
    with ui.element("div").classes("w-full overflow-x-auto"):
        ui.plotly({**figure.to_plotly_json(), "config": {"responsive": False}}).classes("w-full")


def table(columns, rows):
    if not rows:
        ui.label("No observations recorded.").classes("muted")
        return
    ui.table(columns=[dict(name=key, label=label, field=key, align="left", sortable=True) for key, label in columns],
             rows=[{**row, "row": index} for index, row in enumerate(rows)], row_key="row", pagination=8).props(
                 "dark flat bordered wrap-cells").classes("w-full")


def download(run, filename, label):
    path = CORE.paths(run) / filename
    if path.is_file() and path.parent == CORE.paths(run):
        ui.button(label, icon="download", on_click=lambda: ui.download.file(str(path))).props("flat dense")


def config(url, mission="", requirements="", **overrides):
    settings = STORE.setting("app", {})
    settings.pop("authorized", None)
    settings.pop("allowed_origin", None)
    settings.pop("staging_approval", None)
    settings.pop("concurrent_approval", None)
    settings.pop("staging_revision", None)
    settings.update(overrides)
    return Config.model_validate({**settings, "url": url, "mission": mission, "requirements": requirements},
                                 context={"staging_grants": STORE.staging_grants()})


def validation_message(error):
    for item in error.errors(include_input=False, include_url=False):
        field = item["loc"][:1]
        if field == ("mission",):
            return "Keep the testing mission to 2,000 characters or fewer."
        if field == ("requirements",):
            return "Keep business requirements to 4,000 characters or fewer."
        if value_error := item.get("ctx", {}).get("error"):
            return str(value_error)
    return "Check the mission limits, workflow fields and other test settings."


@ui.page("/admin")
def admin_page():
    if not JURY:
        admin_dashboard(STORE)


@ui.page("/")
def home():
    ui.colors(primary="#8db7ff", secondary="#75d3b4", accent="#b7a1ff", positive="#75d3b4", negative="#ff9aab")
    ui.dark_mode(True)
    ui.add_css(STYLE + REPORT_STYLE)
    if JURY:
        ui.add_css("""
            @media(max-width: 700px) {
                .app-content, .app-content .nicegui-column, .app-content .q-card {min-width:0; max-width:100%}
                .app-content .q-card {overflow-x:auto}
                .app-content {overflow-wrap:anywhere}
                .q-header {gap:6px;padding:0 10px}
            }
        """)
    state = {"page": "Dashboard", "run": "", "signature": None}
    if JURY and (recent := STORE.runs()):
        state["run"] = recent[0]["id"]
    open_findings = set()
    journal = {"run": "", "seq": 0, "groups": {}, "elapsed": None}
    nav = {}
    with ui.header().classes("items-center h-16 px-5 gap-4"):
        ui.button(icon="menu", on_click=lambda: drawer.toggle()).props("flat round dense").tooltip("Toggle navigation")
        ui.icon("flight_takeoff", size="25px").classes("text-primary")
        ui.label("TestPilot AI").classes("text-lg font-bold")
        ui.space()
        if JURY:
            ui.label("Northstar").classes("text-sm text-primary")
        else:
            ui.link("Open demo site", os.getenv("TESTPILOT_DEMO_LINK", DEMO), new_tab=True).classes("text-sm text-primary")
    with ui.left_drawer(value=False, bordered=True).props("width=218 breakpoint=950 show-if-above").classes("pt-4") as drawer:
        for name, icon in NAV.items():
            with ui.item(on_click=lambda name=name: switch(name)).classes("nav") as item:
                nav[name] = item
                with ui.item_section().props("avatar"):
                    ui.icon(icon, size="20px")
                with ui.item_section():
                    ui.item_label(name)
    with ui.column().classes("app-content w-full gap-4"):
        heading = ui.label().classes("h1")
        top = ui.column().classes("w-full")
        content = ui.column().classes("w-full")

    def select(run):
        if JURY and not any(row["id"] == run for row in STORE.runs()):
            return
        state["run"] = run
        refresh()

    def new_mission():
        state["run"] = ""
        open_findings.clear()
        switch("Agent Workspace")

    def switch(name, focus=None):
        state["focus"] = focus
        state.update(page=name, signature=None, refresh_policy=None)
        heading.set_text(name)
        for key, item in nav.items():
            item.classes(add="active" if key == name else "", remove="active" if key != name else "")
        top.clear()
        with top:
            if name == "Agent Workspace":
                workspace_form()
            elif name == "Settings":
                if JURY:
                    with panel():
                        title("Workspace settings", "Read-only")
                        ui.label(f"Local Ollama model: {CORE.model}")
                        ui.label("Northstar only. Up to 50 tests, 800 requests and 500 seconds per mission.")
                else:
                    settings_form(lambda: state["run"])
            elif name in {"Benchmark", "Multi-User Lab", "Chaos Lab"}:
                ui.button("Configure in Agent Workspace", icon="tune", on_click=lambda: switch("Agent Workspace"))
        refresh()

    def launch(callback):
        try:
            select(callback())
            ui.notify("Session queued", type="positive")
            return True
        except ValidationError as error:
            ui.notify(validation_message(error), type="negative", multi_line=True)
        except (TypeError, ValueError, OSError) as error:
            ui.notify(str(error), type="negative", multi_line=True)
        return False

    def control(action):
        label = "Requested " + action if CORE.control(state["run"], action) else "Select a running session."
        ui.notify(label)

    def workspace_form():
        with ui.row().classes("w-full justify-end"):
            ui.button("New mission", icon="add", on_click=new_mission).props("outline").tooltip(
                "Clear this form without stopping or deleting any saved mission")
        def hackathon_demo():
            def run_demo():
                # Never inherit a typed URL, saved rules, permissions or a model endpoint.
                cfg = Config(url=DEMO, authorized=True, allowed_origin=origin_url(DEMO),
                             testing_mode="functional", max_tests=50, max_requests=800,
                             max_duration_s=500, scan_mode="smart", model="")
                return CORE.start(cfg, demo=True, capabilities=automatic_plan(True, "functional"),
                                  strategy="automatic", trial_size=2, trial_seeds=[7])

            if demo_button.enabled:
                demo_button.disable()
                if not launch(run_demo):
                    demo_button.enable()

        with panel():
            with ui.row().classes("items-center gap-4"):
                demo_button = ui.button("Run Hackathon Demo", icon="science",
                                        on_click=hackathon_demo).props("unelevated")
                ui.label("Run all seven capabilities on an isolated Northstar copy with seeded defects. "
                         "The website field below is ignored.").classes("muted")
            state["demo_button"] = demo_button
        with panel():
            title("Launch a testing mission")
            url = ui.input("Website URL", placeholder="example.com or https://example.com/page").props("outlined dense").classes("w-full")
            testing = ui.select(TESTING_MODES, value="passive", label="Testing mode").props("outlined dense").classes("w-full")
            mode_hint = ui.label().classes("muted")
            demo = ui.checkbox("Use an isolated Northstar demo fixture")
            strategy = ui.radio({"automatic": "Automatic Testing", "custom": "Custom Testing"},
                                value="automatic").props("inline")
            ui.label("Enter a website and authorize one mission. Additional checks are optional.").classes(
                "muted").bind_visibility_from(strategy, "value", backward=lambda v: v == "automatic")
            select_all = ui.button("Select All Available", on_click=lambda: choose_available()).props("outline")

            hints = {
                "passive": "Inspect pages, links, browser errors and visible controls.",
                "interactive": "Try eligible menus, tabs and display controls without submitting forms.",
                "functional": "Check field validity, layouts and approved behavior. Demo includes isolated business rules.",
                "multi": "Check parallel reads in independent sessions or reservations in the demo.",
                "chaos": "Check recovery after browser-local faults on an approved isolated app.",
                "benchmark": "Compare random, static and adaptive plans on seeded and reference fixtures.",
                "map": "Trace same-origin routes, visits, checks and related findings.",
            }
            choices = {}
            with ui.grid().classes("w-full grid-cols-1 md:grid-cols-2 gap-3") as cards:
                for key, label in LABELS.items():
                    with ui.column().classes("w-full gap-1 rounded-lg border border-gray-600 p-3"):
                        choices[key] = ui.checkbox(label, value=key == "passive")
                        ui.label(hints[key]).classes("muted text-sm")
            isolation = ui.label().classes("muted")
            with ui.row().classes("w-full gap-3"):
                users = ui.number("Independent browser sessions", value=2, min=2, max=5, step=1).props("outlined dense").classes("w-64")
                faults = ui.select(list(FAULTS), multiple=True, value=list(FAULTS),
                                   label="Network and session conditions").props("outlined dense").classes("w-full")
                seeds = ui.input("Random seeds", value="7").props("outlined dense")
                trial_size = ui.number("Scenarios per trial", value=2, min=2, max=15, step=1).props("outlined dense").classes("w-52")
            reserve = ui.label().classes("muted")
            with ui.column().classes("w-full gap-2") as website:
                scope = ui.label().classes("muted")
                permission = ui.checkbox("I have permission to inspect this origin")
                application = ui.checkbox()
                lab_consent = ui.checkbox()
                staging_note = ui.label().classes("muted")
                request_status = ui.label().classes("text-blue-3")
            preview = ui.label().classes("text-primary font-semibold")
            quick = ui.column().classes("w-full gap-1")
            bug_free = ui.checkbox("Bug-free fixture").bind_visibility_from(demo, "value")
            with ui.row().classes("items-center"):
                standard = ui.button("Start mission", icon="play_arrow", on_click=lambda: start()).props("unelevated")
                with ui.row() as controls:
                    for label, icon in (("Pause", "pause"), ("Resume", "play_circle"), ("Stop", "stop")):
                        ui.button(label, icon=icon, on_click=lambda action=label.lower(): control(action)).props("flat")


            with ui.expansion("Advanced settings", icon="tune").classes("w-full"):
                with ui.column().classes("w-full gap-2") as local_contracts:
                    ui.label("Optional contracts can specify opt-in buttons and expected business outcomes.").classes("muted")
                    workflows = ui.textarea("Functional workflows (JSON)", placeholder='[{"name":"Preview","path":"/",'
                        '"button":"#preview","outcome":"#result","expected_text":"Ready","required_field":"#name"}]'
                        ).props("outlined autogrow").classes("w-full")
                expected = ui.input("Expected error paths (optional)", placeholder="/examples/intentional-error"
                                    ).props("outlined dense").classes("w-full")
                mission = ui.textarea("Testing mission (optional)", placeholder="Leave blank to let TestPilot build a plan.").props(
                    "outlined autogrow").classes("w-full")
                requirements = ui.textarea("Business requirements (optional)").props("outlined autogrow").classes("w-full")
                defaults = STORE.setting("app", {})
                with ui.row().classes("w-full items-start gap-4"):
                    mode = ui.select({key: profile["label"] for key, profile in SCAN_MODES.items()}, value="smart",
                                     label="Scan mode").props("outlined dense").classes("w-44")
                    budget = ui.number("Scenario budget", value=defaults.get("max_tests", SCAN_MODES["smart"]["max_tests"]), min=1, max=120, step=1
                                       ).props("outlined dense").classes("w-40")
                    requests = ui.number("Request budget", value=defaults.get("max_requests", 500), min=10, max=2000, step=1
                                         ).props("outlined dense").classes("w-40")
                    duration = ui.number("Time limit (seconds)", value=defaults.get("max_duration_s", 120), min=1, max=1800, step=1
                                         ).props("outlined dense").classes("w-40")
                    model = ui.input("Ollama model (optional)", value=defaults.get("model", ""),
                                     placeholder="Deterministic mode").props("outlined dense")

            with ui.expansion("Request additional access", icon="lock_open").classes("w-full") as request_box:
                request_target = ui.label().classes("font-semibold break-all")
                requested = ui.select(SCOPES, label="Requested access").props("outlined").classes("w-full")
                request_consent = ui.checkbox("I am permitted to request testing on this staging origin")
                requested.on_value_change(lambda _: request_consent.set_value(False))
                ui.button("Request Authorization", on_click=lambda: submit_request())
                ui.label("No administrator key needed. Approval covers this origin for the workspace.").classes("muted")

        state["controls"] = controls
        approved = ""
        displayed_grant = ("", None)
        offer = None
        tickets = {}

        def show_ticket():
            site = displayed_grant[0]
            ticket = tickets.get(site)
            message = ""
            if ticket:
                request_id, access = ticket
                status = STORE.access_status(request_id)
                message = f"Request {status} — {SCOPES[access]}"
            if request_status.text != message:
                request_status.set_text(message)

        async def submit_request():
            if JURY:
                return
            site, revision = displayed_grant
            access = requested.value
            try:
                if not site or origin_url(website_url(url.value)) != site or STORE.staging_grants().get(site) != revision:
                    raise ValueError("Review the current origin and permissions first.")
                request_id = STORE.request_access(site, access, confirmed=request_consent.value)
            except ValueError as exc:
                ui.notify(str(exc), type="warning")
                return
            request_consent.set_value(False)
            tickets[site] = (request_id, access)
            show_ticket()
            delivery = await background.io_bound(notify_admin, site, access)
            ui.notify(f"Request saved. {delivery}")

        def choose_available():
            for box in choices.values():
                box.set_value(box.enabled)

        def combined_multi():
            site, revision = displayed_grant
            return bool(site and revision and revision.startswith("multi:") and not demo.value
                        and strategy.value == "automatic" and testing.value == "functional")

        def selected():
            if strategy.value == "automatic":
                mode_value = testing.value
                remote = combined_multi() or bool(displayed_grant[0] and lab_consent.value)
                return automatic_plan(demo.value, mode_value, lab_consent.value and not remote, external_multi=remote)
            return [k for k, choice in choices.items() if choice.value]

        def update_scope():
            nonlocal approved, displayed_grant, offer
            url.set_visibility(not demo.value)
            website.set_visibility(not demo.value)
            isolation.set_visibility(not demo.value and strategy.value == "custom")
            candidate = ""
            message = "Enter a URL to see the origin this mission will inspect."
            if not demo.value and url.value.strip():
                try:
                    candidate = origin_url(website_url(url.value))
                except ValueError as error:
                    message = str(error)
            external = bool(candidate and origin(candidate)[1] not in {"127.0.0.1", "::1"})
            revision = STORE.staging_grants().get(candidate) if external else None
            grant = (candidate, revision) if external else ("", None)
            if displayed_grant != grant:
                request_box.set_value(False)
                displayed_grant = grant
                request_consent.set_value(False)
                requested.set_options({"multi": SCOPES["multi"]} if revision else SCOPES,
                                      value="multi" if revision else "functional")
                show_ticket()
                lab_consent.set_value(False)
                approved = ""
                permission.set_value(False)
                application.set_value(False)
            if not candidate or (approved and approved != candidate):
                approved = ""
                application.set_value(False)
                permission.set_value(False)
            automatic = strategy.value == "automatic"
            cards.set_visibility(not automatic)
            select_all.set_visibility(not automatic)
            local_lab = bool(candidate and isolated_target(candidate))
            remote_lab = bool(external and revision and revision.startswith("multi:"))
            request_box.set_visibility(external and not remote_lab)
            request_target.set_text(f"Request access for {candidate}")
            if not (local_lab or remote_lab) or (approved and approved != candidate):
                lab_consent.set_value(False)
            permission.set_enabled(bool(candidate))
            for key, box in choices.items():
                enabled = ((demo.value or (local_lab and key != "benchmark") or (remote_lab and key == "multi")) if key in ISOLATED else
                           bool(demo.value or candidate and (key != "functional" or not external or revision)))
                box.set_enabled(enabled)
                if not enabled and key != "passive" and box.value:
                    box.set_value(False)
            simple = automatic and not demo.value
            testing.set_visibility(simple)
            mode_hint.set_visibility(simple)
            available = {k: label for k, label in TESTING_MODES.items()
                         if k != "functional" or choices[k].enabled}
            if testing.options != available:
                testing.set_options(available, value=testing.value if testing.value in available else "passive")
            mode_hint.set_text(hints[testing.value] + (
                " Functional Testing requires an approved staging origin. Use Request additional access below."
                if external and not revision else ""))
            active = selected()
            standard.set_visibility(not simple)
            permission.set_visibility(not simple)
            current = (website_url(url.value), revision, tuple(active), application.value) if simple and candidate else None
            if current != offer:
                offer = current
                quick.clear()
                if current:
                    with quick:
                        ui.label(f"I confirm I have permission to run the checks above on {candidate} for this mission.").classes("break-all")
                        authorize = ui.button("Authorize and start", icon="play_arrow",
                                              on_click=lambda snapshot=current: start(snapshot)).props("unelevated")
                        authorize.set_enabled(testing.value == "passive" or application.value)
            quick.set_visibility(bool(current))
            preview.set_text("Mission plan - " + (" / ".join(LABELS[k] for k in active)
                             if active else "Choose at least one capability"))
            lab_consent.set_visibility(not combined_multi() and (local_lab or remote_lab)
                                       and (automatic or bool({"multi", "chaos"}.intersection(active))))
            lab_consent.set_text(f"I authorize concurrent read-only sessions on staging {candidate} for this mission"
                                 if remote_lab else f"I authorize concurrent reads and simulated browser faults on isolated {candidate}")
            isolation.set_text("Benchmark requires a fresh demo pair. Local labs use concurrent reads and browser-only faults."
                               if local_lab else ("Multi-User checks page access in 2–5 sessions. No submissions or transactions."
                               if remote_lab else "Multi-User needs concurrent read approval. "
                               "Use Request additional access below.") +
                               " Chaos and Benchmark are unavailable on external sites.")
            mode_value = mode_for(active)
            functional = mode_value == "functional"
            staging = functional and external
            local_contracts.set_visibility(functional and not external and not demo.value)
            expected.set_visibility(not demo.value)
            staging_note.set_visibility(external and not automatic)
            if revision:
                staging_note.set_text("Offline field validation, display controls and layout checks only. No submissions.")
            else:
                reason = ("This origin is missing from the server allowlist." if external and STORE.staging_grants() else
                          "This server has no valid staging origins configured.")
                staging_note.set_text(f"Functional Testing blocked for {candidate}. {reason}")
            application.set_visibility(bool(candidate) and mode_value != "passive")
            application.set_enabled(bool(candidate) and (not staging or bool(revision)))
            application.set_text(f"I authorize offline functional testing on staging {candidate}" if staging else
                                 "Authorize isolated loopback functional testing" if functional else
                                 "Authorize read-only interactions on this origin")
            if automatic:
                application.set_text(f"I authorize safe interactions and functional checks on {candidate}"
                                     if functional else f"I authorize safe interactions on {candidate}")
                if combined_multi():
                    application.set_text("I authorize safe interactions and functional checks including "
                                         f"Multi-User read-only sessions on {candidate} for this mission")
                    mode_hint.set_text("Multi-User is included. Independent sessions read pages without submitting "
                                       "forms. Use Custom Testing to leave it out.")
                elif staging:
                    mode_hint.set_text("Functional checks only. Multi-User requires approval for concurrent reads.")
            if candidate:
                message = f"Mission scope · {candidate} · {TESTING_MODES[mode_value]}"
            scope.set_text(message)
            users.set_visibility("multi" in active)
            if local_lab and "session_expiry" in faults.options:
                faults.set_value(list(LOCAL_FAULTS))
                faults.set_options(list(LOCAL_FAULTS))
            elif demo.value and "session_expiry" not in faults.options:
                faults.set_options(list(FAULTS))
                faults.set_value(list(FAULTS))
            faults.set_visibility("chaos" in active)
            seeds.set_visibility("benchmark" in active)
            trial_size.set_visibility("benchmark" in active)
            reserve.set_visibility(bool(demo.value))
            reserve.set_text("Global budgets cover all stages. Reserve 5 scenarios for business rules, 2 for concurrency, "
                             "1 plus each selected fault for chaos, and 6 trials per seed for benchmarking. "
                             "Remaining scenarios go to exploration. Each stage and trial needs at least 10 requests.")

        def refresh_policy():
            site, revision = displayed_grant
            if site and STORE.staging_grants().get(site) != revision:
                update_scope()
            elif site in tickets:
                show_ticket()

        state["refresh_policy"] = refresh_policy

        def confirm(event):
            nonlocal approved
            try:
                approved = origin_url(website_url(url.value)) if event.value and not demo.value else ""
            except ValueError:
                approved = ""
                permission.set_value(False)

        def change_mode(event):
            profile = SCAN_MODES[event.value]
            budget.set_value(profile["max_tests"])
            requests.set_value(profile["max_requests"])
            duration.set_value(profile["max_duration_s"])

        mode.on_value_change(change_mode)

        def start(snapshot=None):
            nonlocal offer
            if snapshot is not None:
                if snapshot is not offer or demo.value or strategy.value != "automatic":
                    ui.notify("Review the updated mission before authorizing.", type="warning")
                    return
                offer = None
                quick.clear()
                quick.set_visibility(False)

            def start_run():
                if JURY and not demo.value:
                    raise ValueError("Select the isolated Northstar fixture.")
                if any(value is None or value != int(value) for value in (budget.value, requests.value, duration.value)):
                    raise ValueError("Enter whole numbers for both budgets and the time limit.")
                options = {"max_tests": int(budget.value), "max_requests": int(requests.value),
                           "max_duration_s": int(duration.value), "scan_mode": mode.value, "model": model.value.strip()}
                active = selected()
                if not active or (strategy.value == "custom" and any(not choices[k].enabled for k in active)):
                    raise ValueError("Select available testing capabilities.")
                selected_mode = mode_for(active)
                trial_seeds = [int(v.strip()) for v in seeds.value.split(",") if v.strip()] if "benchmark" in active else [7]
                lab_origin = ""
                if "multi" in active and (users.value is None or int(users.value) != users.value):
                    raise ValueError("Enter a whole number of sessions.")
                if demo.value:
                    if "benchmark" in active and (trial_size.value is None or int(trial_size.value) != trial_size.value):
                        raise ValueError("Enter a whole number of scenarios per trial.")
                    cfg = config(DEMO, mission.value, requirements.value, authorized=True, allowed_origin=origin_url(DEMO),
                                 testing_mode=selected_mode, rules=[], users=int(users.value) if "multi" in active else 2,
                                 faults=faults.value if "chaos" in active else [], **options)
                else:
                    target = website_url(url.value)
                    candidate = origin_url(target)
                    if snapshot is not None:
                        grant = STORE.staging_grants().get(candidate)
                        if snapshot != (target, grant, tuple(active), application.value):
                            raise ValueError("Website or permissions changed. Review the mission again.")
                    elif not permission.value or approved != candidate:
                        raise ValueError("Confirm you have permission to inspect the displayed origin.")
                    if {"multi", "chaos"}.intersection(active):
                        external_multi = "multi" in active and origin(candidate)[1] not in {"127.0.0.1", "::1"}
                        combined = external_multi and combined_multi() and snapshot is not None
                        consent = application.value if combined else lab_consent.value
                        if not consent or not (isolated_target(candidate) or external_multi):
                            raise ValueError("Confirm lab permission for this origin.")
                        if external_multi:
                            revision = STORE.staging_grants().get(candidate)
                            if not revision or not revision.startswith("multi:") or displayed_grant != (candidate, revision):
                                update_scope()
                                raise ValueError("Concurrent read approval changed. Check Settings and confirm again.")
                            options["concurrent_approval"] = candidate
                        lab_origin = candidate
                        options.update(users=int(users.value) if "multi" in active else 2,
                                       faults=faults.value if "chaos" in active else [])
                    staging = selected_mode == "functional" and origin(candidate)[1] not in {"127.0.0.1", "::1"}
                    revision = STORE.staging_grants().get(candidate) if staging or options.get("concurrent_approval") else None
                    if staging and (not revision or displayed_grant != (candidate, revision) or not application.value):
                        update_scope()
                        raise ValueError("Allowlist the exact staging origin and confirm offline functional testing.")
                    if selected_mode != "passive" and not application.value:
                        raise ValueError("Confirm isolated loopback functional testing before starting." if selected_mode == "functional"
                                         else "Confirm read-only interactions for the displayed origin before starting.")
                    contracts = []
                    if selected_mode == "functional" and not staging and workflows.value.strip():
                        try:
                            contracts = json.loads(workflows.value)
                        except ValueError:
                            raise ValueError("Enter a JSON list of functional workflows.") from None
                    cfg = config(target, mission.value, requirements.value, authorized=True, allowed_origin=candidate,
                                 testing_mode=selected_mode, functional=bool(contracts), workflows=contracts,
                                 staging_approval=candidate if staging else "", staging_revision=revision or "",
                                 expected_paths=[path.strip() for path in expected.value.split(",") if path.strip()],
                                 **options)
                return CORE.start(cfg, demo=demo.value, bugs=() if bug_free.value else BUGS,
                                  capabilities=active, trial_seeds=trial_seeds, strategy=strategy.value, lab_origin=lab_origin,
                                  trial_size=int(trial_size.value) if "benchmark" in active else 2)

            if launch(start_run):
                permission.set_value(False)
                application.set_value(False)
                lab_consent.set_value(False)
            if snapshot is not None:
                update_scope()

        def reset_strategy():
            permission.set_value(False)
            application.set_value(False)
            lab_consent.set_value(False)
            if demo.value and strategy.value == "automatic":
                mode.set_value("deep")
                budget.set_value(50)
                requests.set_value(500)
                duration.set_value(500)
            update_scope()

        strategy.on_value_change(lambda _: reset_strategy())
        testing.on_value_change(lambda _: (application.set_value(False), update_scope()))
        application.on_value_change(lambda _: update_scope() if strategy.value == "automatic" else None)
        lab_consent.on_value_change(lambda _: update_scope() if strategy.value == "automatic" else None)
        def target_changed():
            application.set_value(False)
            lab_consent.set_value(False)
            testing.set_value("passive")
            update_scope()

        url.on_value_change(lambda _: target_changed())
        for box in choices.values():
            box.on_value_change(lambda _: (application.set_value(False), update_scope()))
        demo.on_value_change(lambda _: reset_strategy())
        permission.on_value_change(confirm)
        if JURY:
            demo.set_value(True)
            demo.disable()
            model.set_value(CORE.model)
            model.disable()
            if os.getenv("TESTPILOT_DIRECT") == "1":
                mission.set_visibility(False)
                requirements.set_visibility(False)
            reset_strategy()
        else:
            update_scope()

    def refresh():
        CORE.reconcile()
        if state.get("refresh_policy"):
            state["refresh_policy"]()
        runs = STORE.runs()
        run = state["run"]
        if run != journal["run"]:
            journal.update(run=run, seq=0, groups={}, elapsed=None)
        groups = journal["groups"]
        for event in STORE.events(run, after=journal["seq"]) if run else ():
            record(groups, event)
            journal["seq"] = event["seq"]
        current = next((row for row in runs if row["id"] == run), None)
        if state["page"] == "Agent Workspace":
            state["demo_button"].set_enabled(not any(
                row["id"] in CORE.processes and row["config"].get("fixture")
                and row["status"] in {"queued", "running", "paused"} for row in runs))
            state["controls"].set_visibility(bool(current and current["status"] in {"queued", "running", "paused"}))
        elapsed = mission_elapsed(current, groups)
        signature = (state["page"], run, journal["seq"], tuple((row["id"], row["status"]) for row in runs))
        if signature == state["signature"]:
            if journal["elapsed"] is not None:
                journal["elapsed"].set_text(elapsed)
            return
        state["signature"] = signature
        journal["elapsed"] = None
        content.clear()
        with content:
            lab = {"Multi-User Lab": "multi", "Chaos Lab": "chaos"}.get(state["page"])
            recorded = STORE.lab_runs(lab) if lab and runs else set()
            if runs and state["page"] != "Dashboard":
                choices = {row["id"]: f"{row['created'][:16]} UTC · {(row['config'].get('mission') or 'Automatic discovery')[:44]} · {row['status']}"
                           for row in runs}
                if lab:
                    for row in runs:
                        cfg = row["config"]
                        site = "Northstar demo" if cfg.get("fixture") else origin_url(cfg["url"])
                        marker = " · Has results" if row["id"] in recorded else ""
                        choices[row["id"]] = f"{site} · {choices[row['id']]}{marker}"
                ui.select(choices, value=run or None, label="Session", on_change=lambda event: select(event.value)).props(
                    "outlined dense").classes("w-full max-w-xl")
            if lab and run not in recorded:
                with panel():
                    if not current:
                        title("Choose a session to see results")
                    elif "capabilities" in current["config"] and lab not in current["config"]["capabilities"]:
                        title(f"{LABELS[lab]} was not selected for this mission.")
                        ui.label("Selected tests: " + " / ".join(
                            LABELS.get(key, key) for key in current["config"]["capabilities"]))
                    elif current["status"] in {"running", "queued", "paused"}:
                        title("Waiting for the first lab result")
                    else:
                        title("No lab scenario finished in this mission.")
                        ui.label("Check the execution log in Agent Workspace for skipped or interrupted checks.")
                    if lab == "multi":
                        ui.label("For a new run, select Multi-User Testing in Custom Testing on an approved "
                                 "environment, or run the isolated Northstar demo in Agent Workspace.")
                    saved = [row for row in runs if row["id"] in recorded]
                    if saved:
                        ui.label("Open results from another session").classes("font-semibold")
                        for row in saved[:3]:
                            ui.button(choices[row["id"]], on_click=lambda key=row["id"]: select(key)).props("outline no-caps")
                return
            if not run and state["page"] not in {"Dashboard", "Settings"}:
                ui.label("Start a new mission or choose a saved session above." if runs else
                         "Start a mission in Agent Workspace to see results.").classes("muted")
                return
            views = {"Dashboard": lambda: dashboard(runs, new_mission),
                     "Agent Workspace": lambda: workspace(run, groups, current, open_findings, elapsed),
                     "Test Cases": lambda: test_cases(run, groups), "Bug Center": lambda: bug_center(run, groups, state.get("focus")),
                     "Multi-User Lab": lambda: lab_view(run, groups, True, switch), "Chaos Lab": lambda: lab_view(run, groups, False, switch),
                     "Site Map": lambda: site_map(groups), "Benchmark": lambda: benchmark_view(run, groups),
                     "Reports": lambda: reports(run, groups), "Settings": lambda: None}
            result = views[state["page"]]()
            if state["page"] == "Agent Workspace":
                journal["elapsed"] = result

    switch("Dashboard")
    ui.timer(0.5, refresh)


def staging_settings():
    with panel():
        ui.link("Admin Dashboard", "/admin", new_tab=True)
        title("Authorized Testing Environments",
              "Administrator changes take effect immediately. Approve only disposable staging or test deployments "
              "with safe GET and HEAD behavior. Each mission still requires separate confirmation.")
        ui.label("The local operator can issue a key from the project folder with "
                 r".\.venv\Scripts\python.exe -m testpilot.admin. Enter it for each action.").classes("muted")
        key = ui.input("Staging administrator key", password=True).props("outlined dense autocomplete=off").classes("w-full")
        target = ui.input("Staging origin", placeholder="https://preview.example.test:8443").props("outlined dense").classes("w-full")
        ui.label("Use the exact scheme, lowercase host and non-default port. Paths and wildcards are excluded. "
                 "Removal stops active functional checks and overrides legacy environment entries.").classes("muted")
        confirmation = ui.checkbox("I am authorized to change staging access for this origin")
        target.on_value_change(lambda _: confirmation.set_value(False))
        feedback = ui.label().classes("text-sm")
        entries = ui.column().classes("w-full gap-1")

        def manage(action):
            secret = key.value or ""
            key.set_value("")
            entries.clear()
            try:
                grants = STORE.manage_staging(secret, action, target.value, confirmed=confirmation.value)
            except ValueError as error:
                feedback.set_text(str(error))
                return
            finally:
                confirmation.set_value(False)
            message = {"register": "Registered", "remove": "Removed", "list": "Current approved origins",
                       "allow_multi": "Concurrent reads enabled for", "disable_multi": "Concurrent reads disabled for"}
            feedback.set_text(message[action] + (" " + target.value.strip() if action != "list" else ""))
            with entries:
                if not grants:
                    ui.label("No authorized testing environments.")
                for site, revision in sorted(grants.items()):
                    with ui.row().classes("items-center"):
                        ui.label(site).classes("font-mono")
                        ui.badge("Environment" if revision == "environment" else "SQLite")
                        if revision.startswith("multi:"):
                            ui.badge("Concurrent reads approved", color="teal-8")
                        ui.button("Select", on_click=lambda site=site: target.set_value(site)).props("flat dense")
            if action != "list":
                target.set_value("")

        with ui.row().classes("items-center"):
            ui.button("List environments", on_click=lambda: manage("list")).props("outline")
            ui.button("Register origin", on_click=lambda: manage("register")).props("unelevated")
            ui.button("Remove origin", on_click=lambda: manage("remove"), color="negative").props("outline")
        ui.label("Only grant concurrency on registered test systems approved for 2–5 independent page reads. "
                 "Changing access invalidates existing mission approvals.").classes("muted")
        with ui.row():
            ui.button("Allow concurrent reads", on_click=lambda: manage("allow_multi")).props("outline")
            ui.button("Disable concurrent reads", on_click=lambda: manage("disable_multi")).props("outline")


def settings_form(current_run):
    staging_settings()
    settings = STORE.setting("app", {})
    with panel():
        title("Model and execution limits")
        model = ui.input("Local Ollama model", value=settings.get("model", ""),
                         placeholder="Leave blank for deterministic mode").props("outlined dense").classes("w-full")
        with ui.row():
            defaults = {"max_tests": ("Scenario limit", SCAN_MODES["smart"]["max_tests"]),
                        "max_duration_s": ("Mission time limit (seconds)", 120), "max_requests": ("Request limit", 500),
                        "requests_per_second": ("Requests per second", 18), "timeout_ms": ("Browser timeout (ms)", Config.model_fields["timeout_ms"].default)}
            fields = {key: ui.number(label, value=settings.get(key, default), step=1).props("outlined dense")
                      for key, (label, default) in defaults.items()}
        weights = ui.input("Weights · risk, history, coverage, efficiency",
                           value=", ".join(map(str, settings.get("weights", [0.4, 0.3, 0.2, 0.1])))).props(
                               "outlined dense").classes("w-full")
        recording = ui.checkbox("Record browser video", value=settings.get("recording", True))
        title("Business invariants", "Review and set approved to true before running a numeric DOM rule.")
        rules = ui.textarea("Business rules JSON", value=json.dumps(settings.get("rules", []), indent=2),
                            placeholder='[{"name":"Stock","path":"/catalog","selector":"#stock","op":"ge","expected":0,"approved":true}]'
                            ).props("outlined autogrow").classes("w-full")
        with ui.row():
            ui.button("Import model suggestions", on_click=lambda: import_rules()).props("flat")
            ui.button("Save settings", icon="save", on_click=lambda: save()).props("unelevated")

    def import_rules():
        try:
            existing = json.loads(rules.value)
            suggestions = [event["data"] for event in STORE.events(current_run()) if event["kind"] == "suggestion"]
            rules.set_value(json.dumps(existing + suggestions, indent=2))
            ui.notify(f"Imported {len(suggestions)} suggestions.")
        except (ValueError, TypeError) as error:
            ui.notify(str(error), type="negative")

    def save():
        try:
            if any(widget.value is None or widget.value != int(widget.value) for widget in fields.values()):
                raise ValueError("Limits must be whole numbers.")
            cfg = Config(url=DEMO, mission="Validate settings", model=model.value.strip(), rules=json.loads(rules.value),
                         recording=recording.value,
                         weights=tuple(float(value) for value in weights.value.split(",")),
                         **{key: int(widget.value) for key, widget in fields.items()})
            STORE.save("app", cfg.model_dump(mode="json", exclude={
                "url", "mission", "requirements", "users", "faults", "authorized", "allowed_origin",
                "testing_mode", "functional", "workflows", "expected_paths", "staging_approval", "staging_revision",
            }))
            ui.notify("Settings saved", type="positive")
        except ValidationError as error:
            ui.notify(validation_message(error), type="negative")
        except (ValueError, TypeError, OSError) as error:
            ui.notify(str(error), type="negative", multi_line=True)


def dashboard(runs, new_mission):
    summaries = STORE.dashboard_summaries(runs)
    latest = summaries[0] if summaries else {}
    metrics = [
        ("Tests executed", sum(row["tests"] for row in summaries)), ("Passed", sum(row["passed"] for row in summaries)),
        ("Failed", sum(row["failed"] for row in summaries)), ("Confirmed bugs", sum(len(row["confirmed"]) for row in summaries)),
        ("Known URLs visited", f"{latest['coverage']:g}%" if latest else "—"),
        ("Latest resilience", f"{latest['resilience']:g}%" if latest.get("resilience") is not None else "—"),
    ]
    with ui.row().classes("w-full items-center justify-between"):
        ui.label("Testing outcomes across saved sessions.").classes("muted")
        ui.button("New mission", icon="add", on_click=new_mission).props("unelevated")
    with ui.grid().classes("w-full grid-cols-2 sm:grid-cols-3 xl:grid-cols-6 gap-3"):
        for name, value in metrics:
            with panel():
                ui.label(name).classes("muted text-sm")
                ui.label(value).classes("kpi")
    with panel():
        title("Recent test outcomes")
        if summaries:
            rows = list(reversed(summaries[:8]))
            figure = go.Figure()
            for label, color in (("passed", "#75d3b4"), ("failed", "#ff9aab"), ("inconclusive", "#a7b5ca")):
                figure.add_bar(name=label.title(), x=[f"Run {n}" for n in range(1, len(rows) + 1)],
                               y=[row[label] for row in rows], marker_color=color)
            figure.update_layout(barmode="stack", yaxis_title="Scenarios")
            plot(figure)
        else:
            ui.label("Start a mission to collect browser test results.").classes("muted")
    with panel():
        title("Recent sessions")
        session_table(runs[:6])


def session_table(runs):
    table([("created", "Started (UTC)"), ("mission", "Mission"), ("status", "Status")],
          [{"created": row["created"][:16], "mission": row["config"].get("mission") or "Automatic discovery", "status": row["status"]}
           for row in runs])


def mission_elapsed(current, groups):
    if not current:
        return ""
    terminal = groups.get("finish") or groups.get("summary") or [{}]
    seconds = terminal[-1].get("seconds")
    if current["status"] in {"queued", "running"}:
        seconds = (datetime.now(timezone.utc) - datetime.fromisoformat(current["created"])).total_seconds()
    return f"Elapsed {max(0, int(seconds))} s" if seconds is not None else ""


FINISH_LABELS = {
    "incomplete_capabilities": "Some capabilities had no conclusive checks. Review coverage and skipped controls.",
    "approval_revoked": "Staging authorization changed. A new approved mission is required.",
    "entry_failed": "Entry page unavailable",
    "exploration_exhausted": "Navigation queue exhausted",
    "scenario_budget": "Scenario budget reached",
    "request_budget": "Request budget reached",
    "mission_timeout": "Mission time limit reached",
    "stopped": "Stopped by operator",
}


def workspace(run, groups, current, open_findings, elapsed):
    decisions = groups.get("decision", [])
    messages = groups.get("message", [])
    plans = groups.get("plan", [])
    screenshots = [item for item in groups.get("evidence", []) if item["type"] == "screenshot"]
    bugs = groups.get("bug", [])
    known = {bug.get("signature") for bug in bugs}
    pending = [{**item, "confirmed": False, "screenshot": result.get("screenshot")}
               for result in groups.get("result", []) for item in result.get("findings", [])
               if item["signature"] not in known]
    def set_open(event, key):
        if event.value:
            open_findings.add(key)
        else:
            open_findings.discard(key)

    clock = finish = None
    if current:
        with panel():
            with ui.row().classes("w-full justify-between items-center"):
                title("Mission progress")
                ui.badge(current["status"].replace("_", " ").capitalize(), color="blue-grey-8")
            if capabilities := current["config"].get("capabilities"):
                table([("name", "Capability"), ("status", "Status"), ("progress", "Progress"),
                       ("outcome", "Results"), ("bugs", "Findings")], list(per_capability(capabilities, groups, current["status"])))
            if groups.get("result"):
                last = groups["result"][-1]
                ui.label("Latest scenario: " + last["scenario"]["title"] + " | " + verdict(last))
                ui.label(describe(last)["purpose"])
                compare_result(last)
            coverage = document_coverage(groups.get("result", []))
            if coverage:
                ui.label("Document checks · observations across scenarios").classes("font-semibold")
                with ui.row().classes("gap-2"):
                    for label, count in coverage.items():
                        ui.badge(f"{label} · {count}", color="blue-grey-8")
            clock = ui.label(elapsed).classes("muted")
            finish = (groups.get("summary") or groups.get("finish") or [{}])[-1].get("finish_reason")
            if current.get("legacy_entry_failure"):
                finish = "entry_failed"
                ui.label("Archived report retains the original status.").classes("muted")
            if finish == "exploration_exhausted" and groups.get("phase") and capabilities != ["passive"]:
                ui.label("Selected phases finished. Review individual outcomes and coverage above.")
            elif finish == "exploration_exhausted" and current["config"].get("testing_mode", "passive") != "passive":
                ui.label("Authorized route and state exploration queue exhausted").classes("text-primary")
            elif finish == "exploration_exhausted" and not groups.get("summary", [{}])[-1].get("inconclusive", 1):
                ui.label("All discovered in-scope routes checked").classes("text-primary")
            elif finish in {"entry_failed", "entry_restricted"}:
                entry = groups.get("result", [{}])[0]
                if certificate_failure(entry):
                    ui.label("Check the site address. Changing scan settings will not resolve a certificate error.").classes("text-amber-4")
                    with ui.expansion("Connection details"):
                        ui.label(entry["actual"])
                else:
                    ui.label("Entry page unavailable: " + entry.get("actual", "")).classes("text-negative")
            elif current["status"] == "error" and messages:
                ui.label(messages[-1]["text"]).classes("text-negative")
            elif finish in FINISH_LABELS:
                ui.label(FINISH_LABELS[finish]).classes("text-primary")
            elif current["status"] in {"queued", "running"}:
                actions = groups.get("action", [])
                messages = groups.get("message", [])
                latest = actions[-1]["name"] if actions else "Open browser"
                if messages and messages[-1]["role"] == "Operator":
                    latest = messages[-1]["text"]
                ui.label(f"Current action · {latest}").classes("text-primary")
            if not current["config"].get("benchmark"):
                results = len(groups.get("result", [])) + len(groups.get("trial_result", []))
                limit = current["config"].get("max_tests", 14)
                ui.label(f"{results} scenarios executed · budget of {limit}")
                snapshot = (groups.get("summary") or groups.get("result") or [{}])[-1]
                if groups.get("phase") and not groups.get("summary"):
                    counters = {}
                    for event in groups.get("result", []) + groups.get("trial_result", []):
                        counters[event.get("trial", event["phase"])] = event.get("requests", 0)
                    for event in groups.get("phase_summary", []):
                        counters[event["phase"]] = event["requests"]
                    snapshot = {"requests": sum(counters.values())}
                if "requests" in snapshot:
                    ui.label(f"{snapshot['requests']} request attempts · budget of {current['config']['max_requests']}").classes("muted")
                progress = (0 if finish in {"entry_failed", "entry_restricted"} else
                            1 if current["status"] == "complete" else min(results / limit, 1))
                ui.label(f"Progress {progress:.0%}" if current["status"] != "partial"
                         else f"Scenario budget used {progress:.0%} (partial coverage)")
                ui.linear_progress(value=progress, show_value=False, size="10px",
                                   color="negative" if current["status"] == "error" else "primary").props("rounded")
            nodes = primary_graph(groups).get("nodes", [])
            confirmed = sum(bug["confirmed"] for bug in bugs)
            ui.label(f"{sum(bool(node['visited']) for node in nodes)} of {len(nodes)} discovered pages visited"
                     f" · {confirmed} confirmed bugs · {len(bugs) - confirmed} suspected").classes("muted")
    coverage = groups.get("state_progress", [{}])[-1]
    if coverage:
        with panel():
            title("Application coverage")
            for note in coverage_notes(groups):
                ui.label(note).classes("text-amber-4")
            navigation = coverage["navigation"]
            ui.label(f"{navigation['targets_checked']} of {navigation['targets']} navigation destinations visited")
            ui.label(f"{coverage['states']} distinct states observed · {coverage['transitions']} state transitions")
            focus_checks = sum(row.get("dropdown_focus_verified") is True for row in groups.get("result", []))
            if focus_checks:
                ui.label(f"Dropdown focus checks passed: {focus_checks}. No option was selected by these checks.").classes("muted")
            for key, label in (("interactions", "Controls"), ("functional", "Generated form and layout checks")):
                values = " · ".join(f"{count} {status}" for status, count in coverage[key].items())
                ui.label(f"{label} · {values}").classes("muted")
            if approved_checks := coverage.get("approved_checks"):
                with ui.expansion("Approved workflows and invariants").classes("w-full"):
                    table([("name", "Functional test"), ("status", "Status")], approved_checks)
            if graph := groups.get("state_graph", []):
                rows = [{"state": node["id"][:8], "page": node["url"], **check}
                        for node in graph[-1]["nodes"] for check in node["checks"].values()]
                columns = [("state", "State"), ("page", "State URL"), ("name", "Functionality"), ("outcome", "Outcome")]
                for status in ("tested", "skipped", "inaccessible", "untested"):
                    matching = [row for row in rows if row["status"] == status]
                    if matching:
                        with ui.expansion(f"{status.capitalize()} functionalities ({len(matching)})").classes("w-full"):
                            table(columns, matching)
                with ui.expansion("Observed state transitions").classes("w-full"):
                    transitions = [{**edge, "source": edge["source"][:8], "target": edge["target"][:8]}
                                   for edge in graph[-1]["edges"]]
                    table([("source", "From state"), ("action", "Interaction"), ("target", "To state")], transitions)
    with ui.grid().classes("w-full grid-cols-1 lg:grid-cols-2 gap-4"):
        with panel():
            title("Browser workspace")
            if screenshots:
                ui.label("Last capture: " + screenshots[-1]["scenario"]).classes("muted")
                ui.image(f"/evidence/{run}/{screenshots[-1]['file']}").classes("frame w-full").props("fit=contain")
            else:
                with ui.column().classes("frame w-full items-center justify-center muted"):
                    ui.icon("language", size="34px")
                    ui.label("No document captured." if finish == "entry_failed" else "Browser captures appear here.")
        with panel():
            title("Agent activity")
            if messages:
                mode = next((row["mode"] for row in reversed(messages) if row.get("mode")), "Deterministic")
                ui.badge(mode, color="blue-grey-8")
            if groups.get("summary"):
                ui.label(planning_summary(groups["summary"][-1]))
            for row in groups.get("hypothesis", [])[-2:]:
                ui.label(f"Unverified model hypothesis ({row['key']}) - {row['text']}").classes("muted")
            for row in messages[-5:]:
                ui.label(f"{row['role']} · {row['text']}").classes("log-row")
            if decisions:
                last = decisions[-1]
                ui.label(f"{last['agent']} · {last['scenario']} · priority {last['score']:.1f}").classes("text-primary")
                ui.label(" · ".join(f"{key.title()} {value:.0f}/100" for key, value in last["components"].items())).classes(
                    "muted text-sm")
            if not messages:
                ui.label("Launch a mission to see agent messages.").classes("muted")
        with panel():
            title("Current testing plan")
            for objective in groups.get("mission_plan", [{}])[-1].get("objectives", []):
                ui.label(objective).classes("muted")
            selected = {decision["key"] for decision in decisions}
            remaining = [item for item in plans[-1]["scenarios"] if item["key"] not in selected] if plans else []
            table([("title", "Scenario"), ("score", "Priority")], remaining[:10] if not finish else [])
        with panel():
            title("Detected bugs")
            if not bugs and not pending:
                ui.label(finding_placeholder(groups)).classes("muted")
            for bug in (bugs + pending)[-8:]:
                key = (run, bug.get("signature") or bug["key"])
                with ui.expansion(bug["title"], icon="bug_report", value=key in open_findings,
                                  on_value_change=lambda event, key=key: set_open(event, key)).classes("w-full"):
                    status = ("Awaiting replay" if bug.get("signature") and bug["signature"] not in known else
                              "Confirmed" if bug["confirmed"] else "Suspected")
                    ui.badge(status, color="blue-grey-8")
                    if bug.get("target"):
                        ui.label(bug["target"]).classes("mono")
                    if bug.get("source"):
                        ui.label(f"Discovered from {bug['source']}").classes("muted")
                    compare_result(bug)
                    if bug.get("screenshot"):
                        ui.image(f"/evidence/{run}/{bug['screenshot']}").classes("w-full").props("fit=contain")
        with panel():
            title("Discovered forms and functionality")
            show_inventory(groups)
        with panel():
            title("Execution log")
            for action in groups.get("action", [])[-12:]:
                ui.label(action["name"]).classes("log-row mono text-sm")
            if not groups.get("action"):
                ui.label("No browser actions recorded.").classes("muted")
    return clock


def show_inventory(groups):
    rows = []
    for result in reversed(groups.get("result", [])):
        page = result.get("page_title") or result.get("scenario", {}).get("title", "")
        for control in result.get("controls", []):
            if control["tag"] == "form" or control.get("label"):
                rows.append({
                    "page": page,
                    "kind": control.get("role") or control["tag"],
                    "label": control.get("label") or "Unlabeled form",
                    "method": control.get("method", ""),
                })
    table([("page", "Page"), ("kind", "Element"), ("label", "Name"), ("method", "Form method")], rows)


def test_cases(run, groups):
    with panel():
        title("Executed scenarios")
        scores = {(row.get("trial", row.get("phase")), row["key"]): row["score"]
                  for row in groups.get("decision", []) + groups.get("trial_decision", [])}
        rows = [{"phase": row.get("trial", row.get("phase", "")), "name": row["scenario"]["title"], "priority": scores.get((row.get("trial", row.get("phase")), row["scenario"]["key"])),
                 "status": verdict(row),
                 "expected": comparison(row)[0],
                 "seconds": row.get("duration"), "actual": comparison(row)[1], "why": describe(row)["purpose"],
                 "bugs": "See Benchmark" if row.get("trial") else ", ".join(
                     "Confirmed" if b.get("confirmed") else "Suspected" for b in related(row, groups)) or "None linked"}
                for row in groups.get("result", []) + groups.get("trial_result", [])]
        table([("phase", "Stage"), ("name", "Scenario"), ("status", "Status"), ("priority", "Priority"), ("seconds", "Seconds"),
               ("expected", "Expected"), ("actual", "Observed"), ("why", "Purpose"), ("bugs", "Findings")], rows)
        with ui.expansion("Execution steps and browser logs").classes("w-full"):
            for row in groups.get("result", []) + groups.get("trial_result", []):
                ui.label(row["scenario"]["title"] + " | " + row["scenario"]["url"])
                if row.get("document_checks"):
                    ui.label(" · ".join(f"{k}: {v}" for k, v in row["document_checks"].items() if v))
                if row.get("screenshot"):
                    download(run, row["screenshot"], "Scenario screenshot")
                for line in describe(row)["actions"] + row.get("logs", []):
                    ui.label(line)


def coverage_notes(groups):
    summary = groups.get("summary", [{}])[-1]
    if not summary.get("visited") or summary.get("testing_mode") not in {"interactive", "functional"}:
        return []
    if summary.get("checks_conclusive"):
        return []
    skipped = summary.get("state_coverage", {}).get("interactions", {}).get("skipped", 0)
    notes = [f"{summary['visited']} URLs visited. No conclusive functional checks. "
             f"{skipped} controls skipped. This does not establish that the application works."]
    for result in groups.get("result", []):
        state = result.get("state") or {}
        if not state.get("dialogs") and not state.get("modal"):
            continue
        buttons = [c["name"][:45] for c in state.get("controls", []) if c.get("role") == "button" and c.get("name")]
        detail = "Visible dialog on " + state["url"]
        if buttons:
            detail += " with controls " + ", ".join(buttons[:4])
        notes.append(detail + ". Check whether the dialog limits access. Consent is never granted automatically.")
        break
    notes.append("For deeper coverage, use an authorized test environment with the required state prepared.")
    return notes


def finding_placeholder(groups):
    summary = groups.get("summary", [{}])[-1]
    if not summary.get("visited") or summary.get("finish_reason") in {"entry_failed", "entry_restricted"}:
        return "No assessment available. Exploration has not produced a usable page."
    if summary.get("testing_mode") in {"interactive", "functional"}:
        checks = [item for item in groups.get("result", [])
                  if item["scenario"]["kind"] in {"interaction", "form_check", "layout_check", "workflow", "rule"}]
        if not checks:
            return "Pages inspected only. No eligible functional checks ran. Check skipped controls and access requirements."
        count = sum(item.get("passed") is None for item in checks)
        if count == len(checks):
            return (f"All {count} functional checks were inconclusive. "
                    "Review blocked requests and skipped controls in Test Cases.")
        if count:
            return f"No findings on completed checks. {count} of {len(checks)} functional checks were inconclusive."
    return "No findings recorded for the checks performed."


def bug_center(run, groups, focus=None):
    with panel():
        title("Bug reports")
        for note in coverage_notes(groups):
            ui.label(note).classes("text-amber-4")
        evidence = groups.get("evidence", [])
        for bug in sorted(groups.get("bug", []), key=lambda b: b is not focus):
            with ui.expansion(bug["title"], icon="bug_report", value=bug is focus).classes("w-full"):
                with ui.row():
                    ui.badge(bug["severity"], color="deep-orange-9")
                    ui.badge("Confirmed" if bug["confirmed"] else "Suspected", color="blue-grey-8")
                ui.label(f"{bug.get('phase', '')} {bug.get('category', 'Observation')} | {bug['url']}")
                if bug.get("target"):
                    ui.label(str(bug["target"]))
                for field in ("logs", "replay_logs"):
                    if bug.get(field):
                        with ui.expansion(field.replace("_", " ").title()):
                            for line in bug[field]:
                                ui.label(line)
                compare_result(bug)
                for row in groups.get("result", []):
                    if bug in related(row, groups):
                        detail = describe(row)
                        ui.label(detail["purpose"])
                        if detail["explanation"]:
                            ui.label(detail["explanation"])
                        ui.label("Potential impact: " + detail["impact"])
                        break
                ui.label("Possible cause: " + str(bug.get("possible_cause") or "Unverified"))
                ui.label("Suggested correction: " + str(bug.get("suggested_fix") or "Pending investigation"))
                ui.label("Reproduction steps").classes("font-semibold")
                for index, step in enumerate(bug["steps"], 1):
                    ui.label(f"{index}. {step}")
                if bug["reduced"]:
                    ui.label(f"Reduced sequence · {' → '.join(bug['reduced'])} · {bug['removed']} removed")
                ui.label(f"Independent replay · {bug['replay_success_rate']:.0%}")
                if bug.get("screenshot"):
                    ui.image(f"/evidence/{run}/{bug['screenshot']}").props("fit=contain").classes("max-w-lg")
                replay = bug.get("replay_screenshot")
                if replay:
                    download(run, replay, "Replay screenshot")
                    for item in evidence:
                        if (item.get("phase") == bug.get("phase") and replay.endswith(item["scenario"] + ".png")
                                and item["type"] == "video"):
                            download(run, item["file"], "Replay video")
        if not groups.get("bug"):
            ui.label(finding_placeholder(groups)).classes("muted")


def compare_result(row):
    expected, actual = comparison(row)
    with ui.row().classes("w-full gap-3"):
        for label, value in (("Expected", expected), ("Observed", actual)):
            with ui.column().classes("flex-1 min-w-48 rounded-lg p-3 bg-slate-800 gap-1"):
                ui.label(label).classes("text-xs uppercase text-blue-200")
                ui.label(value).classes("font-semibold break-all")


def lab_view(run, groups, multi, switch):
    kind = "multi" if multi else "chaos"
    rows = [r for r in groups.get("result", []) if r["scenario"]["kind"] == kind]
    findings = [b for row in rows for b in related(row, groups)]
    with panel():
        title("Concurrent sessions" if multi else "Recovery results",
              "Primary attempts only. Independent replays verify findings and do not count as new tests.")
        confirmed = sum(bool(b.get("confirmed")) for b in findings)
        with ui.row().classes("w-full gap-3"):
            for name, number, color in [
                ("Scenarios", len(rows), "text-blue-3"),
                ("Passed", sum(verdict(r) == "Passed" for r in rows), "text-teal-3"),
                ("Failed", sum(verdict(r) == "Failed" for r in rows), "text-red-3"),
                ("Confirmed bugs", confirmed, "text-orange-3")]:
                with ui.column().classes("flex-1 min-w-32 rounded-lg bg-slate-800 p-4 gap-1"):
                    ui.label(str(number)).classes("text-3xl font-semibold " + color)
                    ui.label(name)
        ui.label(f"{len(findings)-confirmed} suspected findings | " +
                 " | ".join(f"{sum(verdict(r)==v for r in rows)} {v.lower()}" for v in ("Inconclusive", "Skipped")))
        if not multi:
            score = (groups.get("summary") or [{}])[-1].get("resilience")
            if score is not None:
                ui.label(f"{score:g}% resilience across completed recovery checks")
    for row in rows:
        case, detail, status = row["scenario"], describe(row), verdict(row)
        bugs = related(row, groups)
        with panel():
            with ui.row().classes("items-center"):
                ui.badge(status, color={"Passed":"teal-8", "Failed":"red-8", "Skipped":"blue-grey-7",
                                        "Inconclusive":"orange-9"}[status])
                title(case["title"])
            ui.label(detail["purpose"])
            ui.label(f"Target: {case['url']} | Duration: {row.get('duration', 'unavailable')} s")
            if multi:
                ui.label(f"Simulated users: {detail['users'] or 'unknown'}").classes("font-semibold")
                title("Concurrent activity", "Event times in UTC, in recorded order")
                for time, user, action in detail["timeline"]:
                    with ui.row().classes("items-center border-l-2 border-blue-400 pl-3"):
                        ui.label(time).classes("font-mono text-xs")
                        ui.badge(f"User {user}", color="blue-grey-7")
                        ui.label(action)
                if not detail["timeline"]:
                    ui.label("Individual activity was not recorded.")
            if detail["actions"]:
                ui.label("Recorded steps").classes("font-semibold")
                for i, action in enumerate(detail["actions"], 1):
                    ui.label(f"{i}. {action}")
            compare_result(row)
            if detail["explanation"]:
                ui.label(detail["explanation"]).classes("text-blue-2")
            if not bugs:
                ui.label("No linked finding. A failed check alone does not confirm a defect.")
            for bug in bugs:
                label = "Confirmed" if bug.get("confirmed") else "Suspected"
                ui.label(f"{label} | {detail['issue']} | Severity: {bug.get('severity', 'Unknown')}").classes("font-semibold")
                ui.label("Potential impact: " + detail["impact"])
                ui.label("Reproduction steps").classes("font-semibold")
                for i, step in enumerate(bug.get("reduced") or bug.get("steps") or [], 1):
                    ui.label(f"{i}. {step}")
                ui.button("Open finding in Bug Center", icon="bug_report",
                          on_click=lambda b=bug: switch("Bug Center", b))
            shot = row.get("screenshot")
            if shot and (CORE.paths(run) / shot).is_file() and Path(shot).name == shot:
                with ui.expansion("Scenario screenshot", icon="image").classes("w-full"):
                    ui.image(f"/evidence/{run}/{shot}").props("fit=contain").classes("max-w-lg")
            for bug in bugs:
                for caption, image, clip in bug_files(bug, groups.get("evidence", []), CORE.paths(run)):
                    if clip:
                        download(run, clip, caption + " video")
                    if image and image != shot:
                        download(run, image, caption + " screenshot")
            with ui.expansion("Technical logs").classes("w-full"):
                for event in row.get("trace", []):
                    ui.label(str(event))
                for line in row.get("logs", []):
                    ui.label(line)
    with ui.expansion("All lab events including replays").classes("w-full"):
        for event in groups.get("participant" if multi else "fault", []):
            ui.label(str(event))


def site_map(groups):
    with panel():
        title("Discovered navigation", "Follow discovered routes to verify access. Visited means loaded. Tested means at least one conclusive check beyond navigation. Skipped checks do not establish correctness.")
        if not groups.get("graph") or not groups["graph"][-1]["nodes"]:
            ui.label("No pages discovered.").classes("muted")
            return
        data = primary_graph(groups)
        locations = {row["url"] for row in groups.get("bug", [])}
        graph = nx.DiGraph()
        graph.add_nodes_from(node["url"] for node in data["nodes"])
        graph.add_edges_from(edge for edge in data["edges"] if edge[0] != edge[1])
        distances = nx.shortest_path_length(graph, source=data["nodes"][0]["url"])
        rings = {}
        for node in graph:
            rings.setdefault(distances.get(node, max(distances.values()) + 1), []).append(node)
        pos = {}
        for depth, ring in rings.items():
            for index, node in enumerate(ring):
                angle = math.tau * index / len(ring)
                pos[node] = depth * math.cos(angle), depth * math.sin(angle)
        x, y = [], []
        for start, end in graph.edges:
            x.extend([pos[start][0], pos[end][0], None])
            y.extend([pos[start][1], pos[end][1], None])
        figure = go.Figure(go.Scatter(x=x, y=y, mode="lines", hoverinfo="skip", line=dict(color="#536e93")))
        nodes = data["nodes"]
        figure.add_scatter(x=[pos[node["url"]][0] for node in nodes], y=[pos[node["url"]][1] for node in nodes],
                           text=[node["url"] for node in nodes], mode="markers", hoverinfo="text",
                           marker=dict(size=15, color=["#ff9aab" if node["url"] in locations else
                                                       "#75d3b4" if node["visited"] else "#7396cd" for node in nodes]))
        figure.update_layout(showlegend=False, xaxis_visible=False, yaxis_visible=False)
        plot(figure, height=420)
        rows = list(page_results(nodes, groups.get("result", []), groups.get("bug", [])))
        table([("url", "Page"), ("stage", "Progress"), ("status", "HTTP status"),
               ("skipped", "Skipped checks"), ("checks", "Conclusive checks"), ("confirmed", "Confirmed"), ("suspected", "Suspected")], rows)


def benchmark_view(run, groups):
    with panel():
        title("Measured trial results")
        data = groups.get("benchmark", [])
        if not data:
            ui.label("Completed trials appear here.").classes("muted")
            return
        ui.label(benchmark_summary(data)).classes("text-blue-2")
        figure = go.Figure()
        for strategy, color in (("random", "#8db7ff"), ("static", "#b7a1ff"), ("adaptive", "#75d3b4")):
            rows = [row for row in data if row["strategy"] == strategy and row["variant"] == "seeded"]
            figure.add_bar(name=strategy.title(), x=[f"Seed {row['seed']}" for row in rows],
                           y=[row["true_positives"] for row in rows], marker_color=color)
        figure.update_layout(barmode="group", yaxis_title="Confirmed seeded defects")
        plot(figure)
        table([("strategy", "Strategy"), ("variant", "Fixture"), ("seed", "Seed"), ("true_positives", "Detected"),
               ("false_positives", "False positives"), ("detection_rate", "Detection rate"),
               ("false_positive_rate", "Reference FP rate"), ("coverage", "Known URLs %"), ("requests", "Requests"), ("actions", "Actions"),
               ("seconds", "Time (s)"), ("reproduction_rate", "Replay success")], data)
        download(run, "report.json", "Download benchmark JSON")


def reports(run, groups):
    with panel():
        if not run:
            ui.label("Start a mission to see the written report.")
            return
        directory = CORE.paths(run)
        document = result_document(STORE, run)
        body, files = render_report(document, directory, inline=True)
        title("Mission report")
        if document["session"]["status"] not in {"queued", "running"}:
            def export_html():
                report, _ = render_report(document, directory, standalone=True)
                ui.download.content(report.encode("utf8"), "report.html", "text/html")

            async def export_pdf():
                pdf.disable()
                try:
                    data = await background.io_bound(report_pdf, document, directory)
                    ui.download.content(data, "report.pdf", "application/pdf")
                except (OSError, PlaywrightError):
                    ui.notify("PDF export failed. Check Chromium installation and session files.", type="negative")
                finally:
                    pdf.enable()

            async def export_bundle():
                bundle.disable()
                try:
                    archive = await background.io_bound(report_bundle, document, directory)
                    ui.download.file(archive)
                except (OSError, PlaywrightError):
                    ui.notify("Cannot prepare the archive. Check the session files.", type="negative")
                finally:
                    bundle.enable()

            if JURY:
                if not (directory / "report.json").is_file():
                    ui.label("Preparing reports...")
                    return
                with ui.row():
                    ui.link("HTML report", f"/evidence/{run}/report.html")
                    ui.link("JSON report", f"/evidence/{run}/report.json")
            else:
                with ui.row():
                    pdf = ui.button("PDF report", on_click=export_pdf).props("unelevated")
                    if any(name.endswith(".webm") for name in files) and directory.is_dir():
                        bundle = ui.button("Report + bug evidence (ZIP)", on_click=export_bundle).props("unelevated")
                    ui.button("HTML report", on_click=export_html).props("outline")
                    download(run, "report.json", "JSON report")
                if any(name.endswith(".webm") for name in files):
                    ui.label("The ZIP includes report.pdf and available bug evidence. Extract it to open the files named in the report.").classes("muted")
        ui.html(body).classes("w-full")
        if groups.get("evidence"):
            with ui.expansion("All original recordings and screenshots").classes("w-full"):
                for item in groups["evidence"]:
                    download(run, item["file"], f"{item.get('phase', '')} {item['scenario']} / {item['type']}")
        if not JURY:
            download(run, "worker.log", "Worker log")


def main():
    if os.getenv("TESTPILOT_CLOUD") == "1":
        @app.get("/_health")
        def deployment_health():
            return {"ready": True}

    MEDIA.mkdir(parents=True, exist_ok=True)
    with fixture(port=DEMO_PORT):
        app.add_static_files("/evidence", str(MEDIA))
        ui.run(title="TestPilot AI", host=os.getenv("TESTPILOT_HOST", "127.0.0.1"),
               port=int(os.getenv("TESTPILOT_PORT") or os.getenv("PORT") or "8080"),
               show=False, reload=False, reconnect_timeout=30, favicon="✈")


if __name__ == "__main__":
    main()
