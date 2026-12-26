"""LangGraph coordinates one bounded QA run and persists decisions as they happen."""

import asyncio
from contextlib import suppress
from dataclasses import asdict
from time import monotonic
from typing import TypedDict
from urllib.parse import urlsplit

import httpx
import networkx as nx
from langgraph.graph import END, START, StateGraph

from .browser import Browser
from .execution import Executor, minimize
from .interactions import StateCoverage
from .model import SCAN_MODES, Scenario
from .navigation import page_url, route_key
from .planner import Planner


class State(TypedDict, total=False):
    count: int
    selected: list[Scenario]


GUIDANCE = {
    "discount": ("Promotion arithmetic or rounding", "Compute the promotion from the documented 10% rate."),
    "order": ("Repeated submission reaches the order handler", "Use a per-cart idempotency key and return the existing order."),
    "stock": ("Inventory decrement differs from the purchased quantity", "Apply the quantity once and enforce a nonnegative balance."),
    "validation": ("Quantity validation may be missing in the cart handler", "Validate positive quantities before updating the cart."),
    "reservation": ("Availability check and reservation may be uncoordinated", "Enforce one booking per room and date in the transaction."),
    "offline": ("Recovery may overwrite the last saved cart", "Restore the persisted cart before applying pending changes."),
    "session_expiry": ("The expiration flow may discard recoverable guest state", "Preserve the demo session handoff through recovery."),
}


async def watch_mission(directory, deadline, approved=None):
    while not (directory / "stop").exists():
        if approved is not None and not approved():
            return "approval_revoked"
        remaining = deadline - monotonic()
        if remaining <= 0:
            return "mission_timeout"
        await asyncio.sleep(min(0.1, remaining))
    return "stopped"


class Engine:
    def __init__(self, chromium, config, store, run, directory, fixture_state=None,
                 strategy="adaptive", seed=1, benchmark=False, deadline=None, lab=None):
        self.store = store
        self.run = run
        self.config = config
        self.directory = directory
        self.fixture = fixture_state is not None
        self.benchmark = benchmark
        namespace = "demo" if self.fixture else str(urlsplit(config.url).netloc)
        self.memory_key = "history:" + namespace
        history = {} if benchmark else store.setting(self.memory_key, {})
        self.planner = Planner(config, self.fixture, strategy, seed, history, lab=lab)
        self.browser = Browser(chromium, config, directory, self.emit, fixture=self.fixture,
                               staging_policy=store.staging_grants if config.staging else None)
        self.executor = Executor(self.browser, fixture_state)
        self.graph = nx.DiGraph()
        self.graph.add_node(page_url(config.url), visited=False)
        self.results = []
        self.surfaces = StateCoverage("passive" if self.fixture else config.testing_mode, config.restricted_interaction)
        self.approved_checks = {case.key: {"name": case.title, "status": "untested"}
                                for case in self.planner.pending.values() if case.kind in {"rule", "workflow"}}
        self.bugs = {}
        self.verification = []
        self.last_model_count = -100
        self.ai = dict(accepted=0, fallbacks=0, selected=0, hypotheses=0, suggested_rules=0)
        self.started = 0.0
        self.deadline = deadline
        self.finish_reason = ""
        self.parallel = 1 if benchmark or self.fixture or config.functional or config.testing_mode != "passive" else SCAN_MODES[config.scan_mode]["parallel"]

    def emit(self, kind, **data):
        self.store.add(self.run, kind, **data)

    async def plan(self, state):
        count = state["count"]
        while (self.directory / "pause").exists() and not (self.directory / "stop").exists():
            await asyncio.sleep(0.2)
        if (self.directory / "stop").exists():
            self.finish_reason = "stopped"
        elif self.finish_reason in {"entry_failed", "entry_restricted"}:
            return {"selected": []}
        elif self.browser.requests >= self.config.max_requests:
            self.finish_reason = "request_budget"
        elif not self.planner.pending:
            self.finish_reason = "exploration_exhausted"
        elif count >= self.config.max_tests:
            self.finish_reason = "scenario_budget"
        if self.finish_reason:
            return {"selected": []}
        observed_issue = bool(self.results and self.results[-1]["findings"])
        since_model = count - self.last_model_count
        if self.config.model and (count == 1 or count > 1 and (since_model >= 4 or observed_issue and since_model >= 2)):
            self.last_model_count = count
            try:
                candidates = sorted(self.planner.pending.values(), key=lambda case: self.planner.scores(case)[0], reverse=True)
                options = {case.key: {"title": case.title[:70], "kind": case.kind,
                                      "signals": self.planner.signals.get(case.key, 0),
                                      "state": case.data.get("state"),
                                      "control": case.data.get("action", {}).get("role")}
                           for case in candidates[:14]}
                self.emit("message", role="Planner", text="Local Ollama is evaluating the observed evidence.")
                suggestions = await self.planner.ollama_async(options, self.results[-3:])
                self.ai["accepted"] += 1
                self.ai["suggested_rules"] += len(suggestions)
                note = self.planner.grounded_hypothesis(self.results[-3:])
                if note:
                    self.ai["hypotheses"] += 1
                    self.emit("hypothesis", model=self.config.model, verified=False, **note)
                recommendation = self.planner.recommendation
                text = ("Ollama proposed " + recommendation["scenario"] + ". " + recommendation["reason"]
                        if recommendation else "Ollama ranked available scenarios using current observations.")
                self.emit("message", role="Planner", text=text, mode=self.planner.mode)
                for rule in suggestions:
                    self.emit("suggestion", **rule)
            except (httpx.HTTPError, OSError, KeyError, TypeError, ValueError) as error:
                self.ai["fallbacks"] += 1
                self.planner.mode = "Deterministic"
                self.planner.priorities.clear()
                self.planner.recommendation = {}
                self.emit("message", role="Planner", text=f"Ollama unavailable ({type(error).__name__}). Using deterministic planning.",
                          mode=self.planner.mode)
        choices = [{"key": case.key, "title": case.title, "score": self.planner.scores(case)[0]}
                   for case in self.planner.pending.values()]
        self.emit("plan", scenarios=sorted(choices, key=lambda case: case["score"], reverse=True))
        capacity = 1 if count == 0 else self.parallel
        batch = [self.planner.choose() for _ in range(min(capacity, len(self.planner.pending),
                                                         self.config.max_tests - count))]
        for scenario in batch:
            self.record_decision(scenario)
        return {"selected": batch}

    def record_decision(self, scenario):
        if scenario.key == self.planner.recommendation.get("scenario"):
            self.ai["selected"] += 1
        score, components = self.planner.scores(scenario)
        self.emit("decision", key=scenario.key, scenario=scenario.title, agent={"visit": "Explorer",
                  "multi": "Multi-User", "chaos": "Chaos", "rule": "Invariant",
                  "fixture_rule": "Execution", "workflow": "Functional testing",
                  "interaction": "State Explorer", "form_check": "Form testing",
                  "layout_check": "Responsive check"}[scenario.kind], score=score,
                  observation_signal=self.planner.signals.get(scenario.key, 0),
                  components=dict(zip(("business risk", "bug history", "coverage", "efficiency"), components)),
                  strategy=self.planner.strategy, mode=self.planner.mode,
                  model_rationale=self.planner.recommendation.get("reason", "")
                  if self.planner.recommendation.get("scenario") == scenario.key else "")

    async def act(self, state):
        async def run(index, case):
            result = await self.executor.run(case, f"case-{index + 1}", capture=not self.benchmark)
            return index, case, result

        finished = []
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(run(index, case)) for index, case in enumerate(state["selected"], state["count"])]
            for task in asyncio.as_completed(tasks):
                index, case, result = await task
                self.observe(case, result)
                finished.append((index, case, result))
        for index, case, result in finished:
            if monotonic() >= self.deadline or (self.directory / "stop").exists():
                break
            await self.verify(case, result, index)
        return {"count": state["count"] + len(finished)}

    def observe(self, case, result):
        if (case.key == "entry" and not result.get("partial_document")
                and (not result.get("status_code") or not self.fixture and not result.get("state"))):
            self.finish_reason = "entry_restricted" if result.get("restricted") else "entry_failed"
            self.emit("message", role="Explorer", text="Entry unavailable: " + result["actual"])
        if case.kind == "visit" and result.get("status_code"):
            source = page_url(result.get("document_url") or case.url)
            status = result["status_code"]
            visited = not result.get("restricted") and status not in {204, 205}
            self.graph.add_node(source, visited=visited, status=status, controls=result.get("controls", []))
        surface = result.get("state")
        if surface and surface.get("modal") and case.kind == "visit":
            self.emit("message", role="Explorer", text="A modal limits interaction to its visible controls. "
                      "Consent and account decisions are left to the operator.")
        links = result.get("links", [])
        if surface and case.kind == "visit" and page_url(case.url) != surface["url"]:
            alias = "visit:" + route_key(surface["url"])
            self.planner.completed.add(alias)
            self.planner.pending.pop(alias, None)
        if links:
            source = surface["url"] if surface else page_url(result.get("document_url") or case.url)
            for link in links:
                url = link["url"]
                if url not in self.graph:
                    self.graph.add_node(url, visited=False)
                self.graph.add_edge(source, url, label=link["label"])
            self.planner.discover(links, result.get("findings", ()), source=source)
        if case.key in self.approved_checks:
            self.approved_checks[case.key]["status"] = "inaccessible" if result.get("passed") is None else "tested"
        for url, status in self.browser.visits.items():
            self.graph.add_node(url, visited=True, status=status)
        for source, target in sorted(self.browser.transitions):
            for url in (source, target):
                if url not in self.graph:
                    self.graph.add_node(url, visited=False)
            self.graph.add_edge(source, target)
        if surface or case.kind in {"interaction", "form_check", "layout_check", "rule", "workflow"}:
            self.surfaces.observe(case, result, self.planner)
            self.emit("state_progress", navigation=self.navigation_coverage(),
                      approved_checks=list(self.approved_checks.values()), **self.surfaces.summary())
        self.emit("graph", nodes=self.graph_as_rows(), edges=list(self.graph.edges))
        self.planner.observe(case, result)
        if (result.get("interaction_status") == "skipped" and self.planner.pending
                and self.planner.balance_checks):
            self.emit("message", role="Planner",
                      text=f"Skipped {case.title[:80]}. {result['actual'][:150]} "
                           "Other eligible checks remain subject to the mission limits.")
        self.results.append({"key": case.key, "kind": case.kind, "passed": result.get("passed"),
                             "expected": result.get("expected"), "actual": result.get("actual"), "duration": result["duration"],
                             "findings": [item["category"] for item in result.get("findings", [])]})
        self.emit("result", scenario=asdict(case), requests=self.browser.requests, **result)

    async def verify(self, case, result, index):
        findings = list({item["signature"]: item for item in result.get("findings", [])
                         if item["signature"] not in self.bugs}.values())
        if findings:
            self.emit("message", role="Bug Analyzer", text=f"Checking {len(findings)} new observations in a fresh browser.")
            replay = await self.executor.run(case, f"replay-{index + 1}", capture=not self.benchmark)
            replayed = {item["signature"] for item in replay.get("findings", [])}
            for item in findings:
                confirmed = result.get("passed") is False and replay.get("passed") is False and item["signature"] in replayed
                self.verification.append(confirmed)
                bug = {
                    **item, "key": item["signature"], "url": case.url, "confirmed": confirmed,
                    "severity": "Medium", "screenshot": result.get("screenshot"),
                    "replay_screenshot": replay.get("screenshot"),
                    "possible_cause": "Inspect the browser evidence for the affected document or resource.",
                    "suggested_fix": item["expected"], "steps": self.reproduction(case),
                    "reduced": [], "removed": 0, "replay_success_rate": float(confirmed),
                }
                instructions = {
                    "fragment": "Compare the link fragment with the IDs and named anchors on the page.",
                    "form_owner": "Inspect the control's form attribute and its form property in the browser.",
                    "ambiguous_id": "Count the elements with this ID and inspect the references to it.",
                }
                if item["category"] in instructions:
                    bug["steps"] = [*self.reproduction(case), f"Locate {item['target']} in the rendered document.",
                                    instructions[item["category"]]]
                if item["category"] == "accessible_name":
                    bug["steps"] = [*self.reproduction(case), f"Inspect {item['target']} in the rendered document.",
                                    "Check each aria-labelledby ID against the elements present in the page."]
                if item["category"] in {"label", "constraints"}:
                    bug["steps"] = [f"Open {case.url}.", f"Inspect {item['target']} in the rendered document.",
                                    "Check the label association in the browser." if item["category"] == "label"
                                    else "Compare the declared minimum and maximum bounds."]
                self.bugs[item["signature"]] = bug
                self.emit("bug", scenario_key=case.key, logs=result.get("logs", []), replay_logs=replay.get("logs", []), **bug)
        elif result.get("passed") is False and result.get("signature") and result["signature"] not in self.bugs:
            await self.analyze(case, result, index)

    async def analyze(self, case, result, index):
        self.emit("message", role="Bug Analyzer", text=f"Replaying {case.title} in a fresh browser context.")
        signature = result["signature"]

        def matches(candidate):
            return candidate.get("signature") == signature and candidate.get("passed") is False

        replay = await self.executor.run(case, f"replay-{index + 1}", capture=not self.benchmark)
        confirmed = matches(replay)
        self.verification.append(confirmed)
        steps = case.steps
        reduced, attempts, successes = steps, 0, 0
        if confirmed and steps and self.fixture and not self.benchmark:
            async def reproduces(candidate):
                outcome = await self.executor.run(case, capture=False, steps=candidate)
                return matches(outcome) and outcome.get("actual") == result.get("actual")
            reduced, attempts, successes = await minimize(steps, reproduces)
        hint, fix = GUIDANCE.get(case.key, ("Inspect the server response and the captured browser behavior.",
                                          "Compare the observed result with the documented behavior."))
        bug = {
            "key": case.key, "title": case.title, "url": case.url, "category": case.kind, "severity": "High" if case.risk >= 85 else "Medium",
            "actual": result["actual"], "expected": result["expected"], "confirmed": confirmed,
            "possible_cause": hint, "suggested_fix": fix, "screenshot": result.get("screenshot"),
            "replay_screenshot": replay.get("screenshot"),
            "steps": list(steps) or self.reproduction(case), "reduced": list(reduced),
            "removed": len(steps) - len(reduced), "replay_success_rate": float(confirmed),
            "reduction_attempts": attempts, "reduction_matches": successes,
        }
        self.bugs[signature] = bug
        self.emit("bug", scenario_key=case.key, logs=result.get("logs", []), replay_logs=replay.get("logs", []), **bug)

    def reproduction(self, case):
        if case.kind in {"interaction", "form_check", "layout_check"}:
            trail = [f"Activate {entry['action']['name']}." for entry in case.data["trail"]]
            steps = [f"Open {case.url}."]
            if self.config.staging:
                steps.append("Disable network access in the disposable browser context.")
            steps.extend(trail)
            if case.kind == "form_check":
                action = case.data["action"]
                if action["required"]:
                    steps.append(f"Clear {case.title} and inspect validity.valueMissing without submitting.")
                if action["type"] in {"email", "url"}:
                    steps.append(f"Enter invalid-example in {case.title} and inspect validity.typeMismatch.")
            elif case.kind == "layout_check":
                steps.append("Resize to 390 x 844 and compare scrollWidth to innerWidth.")
            else:
                steps.append(f"Activate {case.title} and check the announced state.")
            return steps
        if case.kind == "multi" and not self.fixture:
            return [f"Open {case.url} simultaneously in {self.config.users} separate contexts.",
                    "Compare the HTTP status of each document."]
        if case.kind == "multi":
            return [f"Open {case.url} in {self.config.users} independent browser contexts.",
                    "Submit Reserve demo room simultaneously.", "Reload and read confirmed reservations."]
        if case.kind == "chaos":
            return [f"Open {case.url}.", f"Apply condition {case.key}.", "Restore connectivity or session and check the outcome."]
        return [f"Open {case.url}.", "Compare the observed result with the reported expectation."]

    def graph_as_rows(self):
        return [{"url": url, **data} for url, data in self.graph.nodes(data=True)]

    def navigation_coverage(self):
        targets = {target for _, target in self.graph.edges}
        return {"links": self.graph.number_of_edges(),
                "targets_checked": sum(self.graph.nodes[node]["visited"] for node in targets),
                "targets": len(targets)}

    def summary(self):
        recovered = [case["passed"] for case in self.results if case["kind"] == "chaos" and case["passed"] is not None]
        visited = sum(data["visited"] for _, data in self.graph.nodes(data=True))
        checks = [case for case in self.results if case["kind"] in
                  {"interaction", "form_check", "layout_check", "workflow", "rule", "fixture_rule", "multi", "chaos"}]
        return {"checks_attempted": len(checks),
                "checks_conclusive": sum(case["passed"] is not None for case in checks),
                "tests": len(self.results), "passed": sum(case["passed"] is True for case in self.results),
                "failed": sum(case["passed"] is False for case in self.results),
                "inconclusive": sum(case["passed"] is None for case in self.results),
                "unresolved_visits": sum(case["kind"] == "visit" and case["passed"] is None
                                         for case in self.results),
                "confirmed": [bug["key"] for bug in self.bugs.values() if bug["confirmed"]],
                "coverage": round(100 * visited / max(1, len(self.graph)), 1),
                "visited": visited, "discovered": len(self.graph), "actions": self.browser.actions, "requests": self.browser.requests,
                "seconds": round(monotonic() - self.started, 3),
                "reproduction_rate": sum(self.verification) / len(self.verification) if self.verification else None,
                "resilience": round(100 * sum(recovered) / len(recovered), 1) if recovered else None,
                "chaos_samples": len(recovered), "mode": self.planner.mode, "ai": dict(self.ai),
                "sequence": [result["key"] for result in self.results],
                "finish_reason": self.finish_reason, "scan_mode": self.config.scan_mode,
                "testing_mode": self.config.testing_mode, "state_coverage": self.surfaces.summary(),
                "approved_checks": list(self.approved_checks.values()),
                "navigation": self.navigation_coverage()}

    async def execute(self):
        self.started = monotonic()
        if self.deadline is None:
            self.deadline = self.started + self.config.max_duration_s
        if self.config.mission:
            self.emit("message", role="User", text=self.config.mission, mode=self.planner.mode)
        else:
            self.emit("mission_plan", objectives=self.planner.objectives())
            self.emit("message", role="Planner", text="Building an automatic plan as the browser discovers the site.",
                      mode=self.planner.mode)
        graph = StateGraph(State)
        for name in ("plan", "act"):
            graph.add_node(name, getattr(self, name))
        graph.add_edge(START, "plan")
        graph.add_conditional_edges("plan", lambda state: "act" if state["selected"] else END, ["act", END])
        graph.add_edge("act", "plan")
        scan = asyncio.create_task(graph.compile().ainvoke(
            {"count": 0}, {"recursion_limit": self.config.max_tests * 2 + 6}))
        policy = self.browser.approved if self.config.staging else None
        monitor = asyncio.create_task(watch_mission(self.directory, self.deadline, policy))
        try:
            done, _ = await asyncio.wait({scan, monitor}, return_when=asyncio.FIRST_COMPLETED)
            if scan in done:
                await scan
                if monotonic() >= self.deadline:
                    self.finish_reason = "mission_timeout"
            else:
                self.finish_reason = monitor.result()
        finally:
            monitor.cancel()
            scan.cancel()
            with suppress(asyncio.CancelledError):
                await monitor
            with suppress(asyncio.CancelledError):
                await scan
        if policy and not policy():
            self.finish_reason = "approval_revoked"
            self.emit("message", role="Worker", text="Staging authorization changed. Start a new approved mission.")
        if self.finish_reason == "exploration_exhausted":
            ending = ("The authorized navigation queue is empty. Controls without declared routes were inventoried."
                      if self.config.testing_mode == "passive" else
                      "The authorized route and state exploration queue is empty. Coverage records remaining controls.")
            self.emit("message", role="Explorer", text=ending)
        if not self.benchmark:
            self.store.save(self.memory_key, self.planner.history)
        if self.surfaces.states:
            self.emit("state_graph", **self.surfaces.graph())
        summary = self.summary()
        self.emit("summary", **summary)
        return summary
