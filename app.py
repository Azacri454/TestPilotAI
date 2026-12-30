"""Streamlit Community Cloud entry point."""
import hmac
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import streamlit as st

from testpilot.cloud import prepare_browser, public_url, setting
from testpilot.controller import Controller
from testpilot.demo import BUGS
from testpilot.mission import LABELS, automatic_plan, mode_for, primary_graph
from testpilot.model import Config, FAULTS, SCAN_MODES, origin_url
from testpilot.presentation import benchmark_summary, verdict
from testpilot.report import bug_files, report_bundle, result_document, render_report

st.set_page_config(page_title="TestPilot AI", layout="wide")
prepare_browser()
state = st.session_state
if "core" not in state:
    state.directory = TemporaryDirectory(prefix="testpilot-")
    state.core = Controller(Path(state.directory.name))
core = state.core
core.reconcile()
runs = core.store.runs()
active = any(r["status"] in ("queued", "running") for r in runs)

st.sidebar.title("TestPilot AI")
pages = ["Agent Workspace", "Dashboard", "Test Cases", "Bug Center", "Multi-User Lab",
         "Chaos Lab", "Site Map", "Benchmark", "Reports", "Settings"]
page = st.sidebar.radio("Workspace", pages, label_visibility="collapsed")
st.sidebar.caption("Session storage · Download reports before closing this tab.")
try:
    target = public_url(setting("TESTPILOT_TARGET_URL"))
    if target:
        origin_url(target)
    endpoint = public_url(setting("TESTPILOT_OLLAMA_URL"))
    workspace = public_url(setting("TESTPILOT_WORKSPACE_URL"))
except ValueError:
    st.error("Check the configured HTTPS addresses in Streamlit Secrets.")
    st.stop()
access_code = setting("TESTPILOT_ACCESS_CODE")
if access_code:
    entered = st.sidebar.text_input("Access code", type="password")
    if not hmac.compare_digest(entered.encode(), access_code.encode()):
        st.info("Enter the workspace access code in the sidebar.")
        st.stop()
elif target or endpoint:
    st.warning("Set TESTPILOT_ACCESS_CODE to enable external services.")
    target = endpoint = ""
if workspace:
    st.sidebar.link_button("Full NiceGUI workspace", workspace)
if endpoint:
    os.environ["TESTPILOT_OLLAMA_URL"] = endpoint
st.title(page)

if page == "Settings":
    st.subheader("Runtime")
    st.write("SQLite · private to this session")
    st.write("Browser · Chromium via Playwright")
    st.write("Planner ·", "Ollama available" if endpoint else "Deterministic")
    st.write("Approved website ·", target or "Demo only")
    st.caption("Mission limits and optional capabilities are set in Agent Workspace.")
    st.stop()

if page == "Agent Workspace":
    with st.container(border=True):
        site = st.selectbox("Target", ["Northstar · isolated demo"] + ([target] if target else []))
        demo = site != target
        staging = not demo and origin_url(target) in core.store.staging_grants()
        choices = ["passive", "interactive", "map"] + (["functional"] if staging else [])
        strategy = st.radio("Testing plan", ["Automatic", "Custom"], horizontal=True)
        if strategy == "Automatic":
            caps = automatic_plan(demo, "functional" if demo else "passive")
            st.caption("  ·  ".join(LABELS[k] for k in caps))
        else:
            caps = st.multiselect("Capabilities", list(LABELS) if demo else choices,
                                  default=["passive", "map"], format_func=LABELS.get)
        mission = st.text_input("Testing mission", max_chars=2000)
        requirements = st.text_area("Business requirements", max_chars=4000)
        with st.expander("Mission settings"):
            left, right = st.columns(2)
            scan = left.selectbox("Scan mode", list(SCAN_MODES), index=1)
            budget = right.slider("Scenario budget", 1, 120, 50)
            duration = left.slider("Time limit (seconds)", 10, 500, 300)
            requests = right.slider("Request budget", 10, 1000, 800)
            expected = st.text_input("Expected paths (comma separated)")
            recording = st.checkbox("Record video")
            bugs = st.multiselect("Seeded defects", sorted(BUGS), default=sorted(BUGS)) if demo else []
            users = st.slider("Concurrent users", 2, 5, 2) if "multi" in caps else 2
            faults = st.multiselect("Recovery conditions", FAULTS, default=FAULTS) if "chaos" in caps else []
            seed = st.number_input("Benchmark seed", 0, 100000, 7)
            size = st.slider("Scenarios per trial", 2, 15, 2)
            rules = st.text_area("Approved numeric rules (JSON array)", "[]", max_chars=8000)
            model = ""
            if endpoint and st.checkbox("Send planning data to Ollama"):
                model = setting("TESTPILOT_MODEL")
                if not model:
                    st.warning("Set TESTPILOT_MODEL to enable Ollama planning.")
        authorized = demo or st.checkbox("I have permission to test this website and the selected actions.")
        if st.button("Start mission", type="primary", disabled=active or not authorized):
            # The worker replaces this placeholder with a fresh in-process fixture.
            url = "http://127.0.0.1/" if demo else target
            try:
                config = Config(url=url, authorized=True, allowed_origin=origin_url(url),
                                staging_approval=origin_url(url) if staging and "functional" in caps else "",
                                expected_paths=[p.strip() for p in expected.split(",") if p.strip()],
                                mission=mission, requirements=requirements, model=model,
                                testing_mode=mode_for(caps), scan_mode=scan, max_tests=budget,
                                max_duration_s=duration, max_requests=requests, users=users,
                                faults=faults, recording=recording, rules=json.loads(rules))
                state.selected = core.start(config, demo=demo, bugs=bugs, capabilities=caps,
                                            strategy=strategy.lower(), trial_size=size, trial_seeds=[seed])
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.rerun()

if not runs:
    st.info("Start a mission in Agent Workspace to see results here.")
    st.stop()
labels = {r["id"]: f"{r['created'][:19]} · {r['status']} · {r['id'][:8]}" for r in runs}
run = st.sidebar.selectbox("Mission", list(labels), format_func=labels.get, key="selected")
directory = core.paths(run)


@st.fragment(run_every=3 if active else None)
def results():
    core.reconcile()
    current = core.store.runs()
    if active and not any(r["status"] in ("queued", "running") for r in current):
        st.rerun()
    document = result_document(core.store, run)
    status = document["session"]["status"]
    groups = {}
    for event in document["events"]:
        groups.setdefault(event["kind"], []).append(event["data"])
    cases = groups.get("result", []) + groups.get("trial_result", [])
    bugs = groups.get("bug", [])
    for col, label, value in zip(st.columns(4), ["Status", "Cases", "Passed", "Findings"],
                                 [status, len(cases), sum(verdict(c) == "Passed" for c in cases), len(bugs)]):
        col.metric(label, value, border=True)
    if status in ("queued", "running"):
        for col, action in zip(st.columns(3), ["pause", "resume", "stop"]):
            if col.button(action.title()):
                core.control(run, action)
    if page == "Dashboard":
        st.dataframe([{k: r[k] for k in ("created", "id", "status")} for r in current])
    elif page == "Agent Workspace":
        if document.get("capabilities"):
            st.dataframe(document["capabilities"])
        captures = [e for e in groups.get("evidence", []) if e["type"] == "screenshot"]
        if captures:
            shot = directory / captures[-1]["file"]
            if shot.is_file() and shot.resolve().parent == directory.resolve():
                st.image(str(shot), caption=captures[-1]["scenario"])
        for item in groups.get("message", [])[-8:]:
            st.text(item.get("text", ""))
    elif page == "Site Map":
        graph = primary_graph(groups)
        if graph.get("nodes"):
            import networkx as nx
            import plotly.graph_objects as go
            network = nx.DiGraph()
            network.add_nodes_from(n["url"] for n in graph["nodes"])
            network.add_edges_from(graph["edges"])
            positions = nx.spring_layout(network, seed=7)
            x, y = [], []
            for a, b in network.edges:
                x.extend([positions[a][0], positions[b][0], None])
                y.extend([positions[a][1], positions[b][1], None])
            fig = go.Figure(go.Scatter(x=x, y=y, mode="lines", line_color="#536e93", hoverinfo="skip"))
            fig.add_scatter(x=[p[0] for p in positions.values()], y=[p[1] for p in positions.values()],
                            mode="markers", marker=dict(size=13, color="#8db7ff"),
                            text=list(positions), hoverinfo="text")
            fig.update_layout(showlegend=False, xaxis_visible=False, yaxis_visible=False)
            st.plotly_chart(fig)
        st.dataframe(graph.get("nodes", []))
        st.dataframe([{"From": a, "To": b} for a, b in graph.get("edges", [])])
    elif page == "Benchmark":
        data = groups.get("benchmark", [])
        if data:
            st.write(benchmark_summary(data))
            st.bar_chart([{"Strategy": r["strategy"], "Detected": r["true_positives"]}
                          for r in data if r["variant"] == "seeded"], x="Strategy", y="Detected")
            st.dataframe(data)
        else:
            st.info("No completed trials.")
    elif page == "Reports":
        if status in ("running", "queued"):
            st.info("Reports will be available when the mission ends.")
            return
        st.download_button("JSON", json.dumps(document, indent=2), "report.json", "application/json")
        html, _ = render_report(document, directory, standalone=True)
        st.download_button("HTML", html, "report.html", "text/html")
        bundle = directory / "report-with-evidence.zip"
        if st.button("Prepare PDF and evidence"):
            report_bundle(document, directory)
        if bundle.exists():
            st.download_button("PDF + evidence", bundle.read_bytes(), bundle.name, "application/zip")
    else:
        kind = {"Multi-User Lab": "multi", "Chaos Lab": "chaos"}.get(page)
        rows = bugs if page == "Bug Center" else [c for c in cases if not kind or c["scenario"]["kind"] == kind]
        if not rows:
            st.info("No matching results in this mission.")
        for item in rows:
            label = item.get("title", "Finding") if page == "Bug Center" else verdict(item) + " · " + item["scenario"]["title"]
            with st.expander(label):
                for caption, image, clip in bug_files(item, groups.get("evidence", []), directory):
                    if image:
                        st.image(str(directory / image), caption=caption)
                    if clip:
                        st.video((directory / clip).read_bytes(), format="video/webm")
                st.json(item, expanded=False)


results()
