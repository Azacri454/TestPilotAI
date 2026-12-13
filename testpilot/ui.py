"""Python-authored NiceGUI workspace."""
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

import networkx as nx
import plotly.graph_objects as go
from nicegui import app, ui
from pydantic import ValidationError

from .controller import ROOT, Controller
from .demo import BUGS, fixture
from .model import Config, FAULTS, SCAN_MODES, TESTING_MODES, origin_url

DATA = Path(os.environ.get("TESTPILOT_DATA", ROOT / ".testpilot")).resolve()
DEMO_PORT = int(os.getenv("TESTPILOT_DEMO_PORT", "8081"))
DEMO = f"http://127.0.0.1:{DEMO_PORT}/"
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
    ui.plotly(figure).classes("w-full")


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
    settings.update(overrides)
    return Config.model_validate({**settings, "url": url, "mission": mission, "requirements": requirements})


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


@ui.page("/")
def home():
    ui.colors(primary="#8db7ff", secondary="#75d3b4", accent="#b7a1ff", positive="#75d3b4", negative="#ff9aab")
    ui.dark_mode(True)
    ui.add_css(STYLE)
    state = {"page": "Dashboard", "run": "", "signature": None}
    open_findings = set()
    journal = {"run": "", "seq": 0, "groups": {}, "elapsed": None}
    nav = {}
    with ui.header().classes("items-center h-16 px-5 gap-4"):
        ui.button(icon="menu", on_click=lambda: drawer.toggle()).props("flat round dense").tooltip("Toggle navigation")
        ui.icon("flight_takeoff", size="25px").classes("text-primary")
        ui.label("TestPilot AI").classes("text-lg font-bold")
        ui.space()
        ui.link("Open demo site", DEMO, new_tab=True).classes("text-sm text-primary")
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
        state["run"] = run
        refresh()

    def switch(name):
        state.update(page=name, signature=None)
        heading.set_text(name)
        for key, item in nav.items():
            item.classes(add="active" if key == name else "", remove="active" if key != name else "")
        top.clear()
        with top:
            if name == "Agent Workspace":
                workspace_form()
            elif name == "Benchmark":
                benchmark_form()
            elif name == "Settings":
                settings_form(lambda: state["run"])
            elif name in {"Multi-User Lab", "Chaos Lab"}:
                lab_form(name)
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
        with panel():
            title("Launch a testing mission")
            demo = ui.checkbox("Use an isolated Northstar demo fixture")
            with ui.column().classes("w-full gap-2") as website:
                url = ui.input("Website URL", placeholder="https://example.com").props("outlined dense").classes("w-full")
                scope = ui.label().classes("muted")
                permission = ui.checkbox("I have permission to inspect this origin")
                testing_mode = ui.select(TESTING_MODES, value="passive", label="Testing mode").props("outlined dense").classes("w-72")
                application = ui.checkbox().bind_visibility_from(
                    testing_mode, "value", backward=lambda value: value != "passive")
                ui.label("External interactions explore state in the browser with network access blocked during clicks. "
                         "Forms and actions that may change data are skipped.").classes("muted").bind_visibility_from(
                    testing_mode, "value", backward=lambda value: value == "interactive")
                with ui.column().classes("w-full gap-2").bind_visibility_from(
                        testing_mode, "value", backward=lambda value: value == "functional"):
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
                duration = ui.number("Time limit (seconds)", value=120, min=1, max=1800, step=1
                                     ).props("outlined dense").classes("w-40")
                model = ui.input("Ollama model (optional)", value=defaults.get("model", ""),
                                 placeholder="Deterministic mode").props("outlined dense")
            bug_free = ui.checkbox("Bug-free fixture").bind_visibility_from(demo, "value")
            with ui.row():
                ui.button("Start mission", icon="play_arrow", on_click=lambda: start()).props("unelevated")
                for label, icon in (("Pause", "pause"), ("Resume", "play_circle"), ("Stop", "stop")):
                    ui.button(label, icon=icon, on_click=lambda action=label.lower(): control(action)).props("flat")

        approved = ""

        def update_scope():
            nonlocal approved
            website.set_visibility(not demo.value)
            candidate = ""
            message = "Enter a URL to see the origin this mission will inspect."
            if not demo.value and url.value.strip():
                try:
                    candidate = origin_url(url.value.strip())
                    message = f"Mission scope · {candidate} · {TESTING_MODES[testing_mode.value]}"
                except ValueError as error:
                    message = str(error)
            if not candidate or approved != candidate:
                approved = ""
                application.set_value(False)
                permission.set_value(False)
            permission.set_enabled(bool(candidate))
            application.set_text("Authorize isolated loopback functional testing" if testing_mode.value == "functional"
                                 else "Authorize read-only interactions on this origin")
            scope.set_text(message)

        def confirm(event):
            nonlocal approved
            try:
                approved = origin_url(url.value.strip()) if event.value and not demo.value else ""
            except ValueError:
                approved = ""
                permission.set_value(False)

        def change_mode(event):
            profile = SCAN_MODES[event.value]
            budget.set_value(profile["max_tests"])
            requests.set_value(profile["max_requests"])
            duration.set_value(profile["max_duration_s"])

        mode.on_value_change(change_mode)

        def start():
            def start_run():
                if any(value is None or value != int(value) for value in (budget.value, requests.value, duration.value)):
                    raise ValueError("Enter whole numbers for both budgets and the time limit.")
                options = {"max_tests": int(budget.value), "max_requests": int(requests.value),
                           "max_duration_s": int(duration.value), "scan_mode": mode.value, "model": model.value.strip()}
                if demo.value:
                    cfg = config(DEMO, mission.value, requirements.value, **options)
                else:
                    target = url.value.strip()
                    candidate = origin_url(target)
                    if not permission.value or approved != candidate:
                        raise ValueError("Confirm you have permission to inspect the displayed origin.")
                    selected_mode = testing_mode.value
                    if selected_mode != "passive" and not application.value:
                        raise ValueError("Confirm isolated loopback functional testing before starting." if selected_mode == "functional"
                                         else "Confirm read-only interactions for the displayed origin before starting.")
                    contracts = []
                    if selected_mode == "functional" and workflows.value.strip():
                        try:
                            contracts = json.loads(workflows.value)
                        except ValueError:
                            raise ValueError("Enter a JSON list of functional workflows.") from None
                    cfg = config(target, mission.value, requirements.value, authorized=True, allowed_origin=candidate,
                                 testing_mode=selected_mode, functional=bool(contracts), workflows=contracts,
                                 expected_paths=[path.strip() for path in expected.value.split(",") if path.strip()],
                                 **options)
                return CORE.start(cfg, demo=demo.value, bugs=() if bug_free.value else BUGS)

            if launch(start_run):
                permission.set_value(False)
                application.set_value(False)

        url.on_value_change(lambda _: update_scope())
        testing_mode.on_value_change(lambda _: (application.set_value(False), update_scope()))
        demo.on_value_change(lambda _: update_scope())
        permission.on_value_change(confirm)
        update_scope()

    def lab_form(name):
        multi = name == "Multi-User Lab"
        with panel():
            if multi:
                count = ui.number("Independent browser sessions", value=2, min=2, max=5, step=1).props("outlined dense")
            else:
                faults = ui.select(list(FAULTS), value=list(FAULTS), multiple=True,
                                   label="Network and session conditions").props("outlined").classes("w-full")
            reference = ui.checkbox("Bug-free fixture")
            ui.button("Run concurrency lab" if multi else "Run resilience lab", icon="science",
                      on_click=lambda: launch(start)).props("unelevated")
        def start():
            settings = {"users": int(count.value), "faults": [], "max_tests": 2} if multi else {
                "faults": faults.value, "max_tests": 15}
            mission = "Prioritize hotel room reservations" if multi else "Prioritize inventory API and cart session recovery"
            return CORE.start(config(DEMO, mission, model="", **settings), demo=True,
                              bugs=() if reference.value else BUGS)

    def benchmark_form():
        with panel():
            title("Compare testing strategies", "Each seed runs random, static and adaptive planning on seeded and reference fixtures.")
            with ui.row().classes("items-center"):
                seeds = ui.input("Random seeds", value="7").props("outlined dense")
                budget = ui.number("Scenarios per trial", value=8, min=2, max=15, step=1).props("outlined dense")
                ui.button("Run benchmark", icon="science", on_click=lambda: launch(start)).props("unelevated")
                ui.button("Stop", icon="stop", on_click=lambda: control("stop")).props("flat")
        def start():
            values = [int(part.strip()) for part in seeds.value.split(",") if part.strip()]
            if not values:
                raise ValueError("Enter at least one integer seed.")
            cfg = config(DEMO, "Prioritize checkout, reservations, stock, recovery and discount", max_tests=int(budget.value),
                         max_duration_s=1800, faults=list(FAULTS), users=2, model="", rules=[])
            return CORE.start(cfg, seeds=values)

    def refresh():
        CORE.reconcile()
        runs = STORE.runs()
        if not state["run"] and runs:
            state["run"] = runs[0]["id"]
        run = state["run"]
        if run != journal["run"]:
            journal.update(run=run, seq=0, groups={}, elapsed=None)
        groups = journal["groups"]
        for event in STORE.events(run, after=journal["seq"]) if run else ():
            groups.setdefault(event["kind"], []).append(event["data"])
            journal["seq"] = event["seq"]
        current = next((row for row in runs if row["id"] == run), None)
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
            if runs and state["page"] != "Dashboard":
                choices = {row["id"]: f"{row['created'][:16]} UTC · {(row['config'].get('mission') or 'Automatic discovery')[:44]} · {row['status']}"
                           for row in runs}
                ui.select(choices, value=run, label="Session", on_change=lambda event: select(event.value)).props(
                    "outlined dense").classes("w-full max-w-xl")
            views = {"Dashboard": lambda: dashboard(runs, switch),
                     "Agent Workspace": lambda: workspace(run, groups, current, open_findings, elapsed),
                     "Test Cases": lambda: test_cases(groups), "Bug Center": lambda: bug_center(run, groups),
                     "Multi-User Lab": lambda: lab_view(groups, True), "Chaos Lab": lambda: lab_view(groups, False),
                     "Site Map": lambda: site_map(groups), "Benchmark": lambda: benchmark_view(run, groups),
                     "Reports": lambda: reports(run, groups), "Settings": lambda: None}
            result = views[state["page"]]()
            if state["page"] == "Agent Workspace":
                journal["elapsed"] = result

    switch("Dashboard")
    ui.timer(0.5, refresh)


def settings_form(current_run):
    settings = STORE.setting("app", {})
    with panel():
        title("Model and execution limits")
        model = ui.input("Local Ollama model", value=settings.get("model", ""),
                         placeholder="Leave blank for deterministic mode").props("outlined dense").classes("w-full")
        with ui.row():
            defaults = {"max_tests": ("Scenario limit", 14), "max_requests": ("Request limit", 500),
                        "requests_per_second": ("Requests per second", 18), "timeout_ms": ("Browser timeout (ms)", 5000)}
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
            cfg = Config(url=DEMO, mission="Validate settings", model=model.value.strip(), rules=json.loads(rules.value),
                         recording=recording.value,
                         weights=tuple(float(value) for value in weights.value.split(",")),
                         **{key: int(widget.value) for key, widget in fields.items()})
            STORE.save("app", cfg.model_dump(mode="json", exclude={
                "url", "mission", "requirements", "users", "faults", "authorized", "allowed_origin",
                "testing_mode", "functional", "workflows", "expected_paths",
            }))
            ui.notify("Settings saved", type="positive")
        except ValidationError as error:
            ui.notify(validation_message(error), type="negative")
        except (ValueError, TypeError, OSError) as error:
            ui.notify(str(error), type="negative", multi_line=True)


def dashboard(runs, switch):
    summaries = []
    for row in runs:
        if not row["config"].get("benchmark"):
            observations = [event["data"] for event in STORE.events(row["id"]) if event["kind"] == "summary"]
            summaries.extend(observations[-1:])
    latest = summaries[0] if summaries else {}
    metrics = [
        ("Tests executed", sum(row["tests"] for row in summaries)), ("Passed", sum(row["passed"] for row in summaries)),
        ("Failed", sum(row["failed"] for row in summaries)), ("Confirmed bugs", sum(len(row["confirmed"]) for row in summaries)),
        ("Known URLs visited", f"{latest['coverage']:g}%" if latest else "—"),
        ("Latest resilience", f"{latest['resilience']:g}%" if latest.get("resilience") is not None else "—"),
    ]
    with ui.row().classes("w-full items-center justify-between"):
        ui.label("Testing outcomes across saved sessions.").classes("muted")
        ui.button("New mission", icon="add", on_click=lambda: switch("Agent Workspace")).props("unelevated")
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
    "exploration_exhausted": "All discovered in-scope routes checked",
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

    clock = None
    if current:
        with panel():
            with ui.row().classes("w-full justify-between items-center"):
                title("Mission progress")
                ui.badge(current["status"].replace("_", " ").capitalize(), color="blue-grey-8")
            clock = ui.label(elapsed).classes("muted")
            finish = (groups.get("summary") or groups.get("finish") or [{}])[-1].get("finish_reason")
            if finish == "exploration_exhausted" and current["config"].get("testing_mode", "passive") != "passive":
                ui.label("Authorized route and state exploration queue exhausted").classes("text-primary")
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
                results = len(groups.get("result", []))
                limit = current["config"].get("max_tests", 14)
                ui.label(f"{results} scenarios executed · budget of {limit}")
                snapshot = (groups.get("summary") or groups.get("result") or [{}])[-1]
                if "requests" in snapshot:
                    ui.label(f"{snapshot['requests']} requests used · budget of {current['config']['max_requests']}").classes("muted")
                ui.linear_progress(value=min(results / limit, 1)).props("rounded")
            nodes = groups.get("graph", [{}])[-1].get("nodes", [])
            confirmed = sum(bug["confirmed"] for bug in bugs)
            ui.label(f"{sum(bool(node['visited']) for node in nodes)} of {len(nodes)} discovered pages visited"
                     f" · {confirmed} confirmed bugs · {len(bugs) - confirmed} suspected").classes("muted")
    coverage = groups.get("state_progress", [{}])[-1]
    if coverage:
        with panel():
            title("Application coverage")
            navigation = coverage["navigation"]
            ui.label(f"{navigation['targets_checked']} of {navigation['targets']} navigation destinations visited")
            ui.label(f"{coverage['states']} distinct states observed · {coverage['transitions']} observed interactions")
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
                ui.image(f"/evidence/{run}/{screenshots[-1]['file']}").classes("frame w-full").props("fit=contain")
            else:
                with ui.column().classes("frame w-full items-center justify-center muted"):
                    ui.icon("language", size="34px")
                    ui.label("Browser captures appear here.")
        with panel():
            title("Agent activity")
            if messages:
                mode = next((row["mode"] for row in reversed(messages) if row.get("mode")), "Deterministic")
                ui.badge(mode, color="blue-grey-8")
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
            table([("title", "Scenario"), ("score", "Priority")], plans[-1]["scenarios"][:10] if plans else [])
        with panel():
            title("Detected bugs")
            if not bugs and not pending:
                ui.label("No bugs detected for this mission yet.").classes("muted")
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
                    ui.label(f"Observed · {bug['actual']}")
                    ui.label(f"Expected · {bug['expected']}")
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


def test_cases(groups):
    with panel():
        title("Executed scenarios")
        scores = {row["key"]: row["score"] for row in groups.get("decision", [])}
        rows = [{"name": row["scenario"]["title"], "priority": scores.get(row["scenario"]["key"]),
                 "status": {True: "Passed", False: "Failed", None: "Inconclusive"}[row.get("passed")],
                 "seconds": row["duration"], "actual": row.get("actual"), "logs": " | ".join(row.get("logs", []))}
                for row in groups.get("result", [])]
        table([("name", "Scenario"), ("status", "Status"), ("priority", "Priority"), ("seconds", "Seconds"),
               ("actual", "Observed"), ("logs", "Browser log")], rows)


def bug_center(run, groups):
    with panel():
        title("Bug reports")
        evidence = groups.get("evidence", [])
        for bug in groups.get("bug", []):
            with ui.expansion(bug["title"], icon="bug_report").classes("w-full"):
                with ui.row():
                    ui.badge(bug["severity"], color="deep-orange-9")
                    ui.badge("Confirmed" if bug["confirmed"] else "Suspected", color="blue-grey-8")
                for caption, field in (("Expected", "expected"), ("Observed", "actual"), ("Possible cause", "possible_cause"),
                                       ("Suggested correction", "suggested_fix")):
                    ui.label(f"{caption} · {bug[field]}")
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
                        if item["scenario"] == replay.removesuffix(".png") and item["type"] == "video":
                            download(run, item["file"], "Replay video")
        if not groups.get("bug"):
            ui.label("No bugs recorded for this session.").classes("muted")


def lab_view(groups, multi):
    with panel():
        if multi:
            title("Independent browser contexts")
            table([("user", "User"), ("status", "Activity")], groups.get("participant", []))
            for row in groups.get("result", []):
                if row["scenario"]["kind"] == "multi":
                    ui.label(f"{row['scenario']['title']} · observed {row.get('actual')} · expected {row.get('expected')}")
        else:
            summary = groups.get("summary", [{}])[-1]
            score = summary.get("resilience")
            title("Recovery results", "Resilience is the share of completed experiments whose recovery check passed.")
            ui.label("Awaiting completed experiments" if score is None else f"{score:g}% resilience")
            table([("name", "Condition"), ("stage", "Stage"), ("actual", "Observation")], groups.get("fault", []))


def site_map(groups):
    with panel():
        title("Discovered navigation")
        if not groups.get("graph"):
            ui.label("No pages discovered.").classes("muted")
            return
        data = groups["graph"][-1]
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
        table([("url", "Page"), ("visited", "Visited"), ("status", "HTTP status")], nodes)


def benchmark_view(run, groups):
    with panel():
        title("Measured trial results")
        data = groups.get("benchmark", [])
        if not data:
            ui.label("Completed trials appear here.").classes("muted")
            return
        figure = go.Figure()
        for strategy, color in (("random", "#8db7ff"), ("static", "#b7a1ff"), ("adaptive", "#75d3b4")):
            rows = [row for row in data if row["strategy"] == strategy and row["variant"] == "seeded"]
            figure.add_bar(name=strategy.title(), x=[f"Seed {row['seed']}" for row in rows],
                           y=[row["true_positives"] for row in rows], marker_color=color)
        figure.update_layout(barmode="group", yaxis_title="Confirmed seeded defects")
        plot(figure)
        table([("strategy", "Strategy"), ("variant", "Fixture"), ("seed", "Seed"), ("true_positives", "Detected"),
               ("false_positives", "False positives"), ("detection_rate", "Detection rate"),
               ("false_positive_rate", "Reference FP rate"), ("coverage", "Coverage %"), ("actions", "Actions"),
               ("seconds", "Time (s)"), ("reproduction_rate", "Replay success")], data)
        download(run, "report.json", "Download benchmark JSON")


def reports(run, groups):
    with panel():
        title("Session report and evidence")
        with ui.row():
            download(run, "report.html", "HTML report")
            download(run, "report.json", "JSON report")
            download(run, "worker.log", "Worker log")
        for item in groups.get("evidence", []):
            download(run, item["file"], f"{item['scenario']} · {item['type']}")
        if not run:
            ui.label("Run a mission to generate reports.").classes("muted")


def main():
    MEDIA.mkdir(parents=True, exist_ok=True)
    with fixture(port=DEMO_PORT):
        app.add_static_files("/evidence", str(MEDIA))
        ui.run(title="TestPilot AI", host="127.0.0.1", port=int(os.getenv("TESTPILOT_PORT", "8080")),
               show=False, reload=False, favicon="✈")


if __name__ == "__main__":
    main()
