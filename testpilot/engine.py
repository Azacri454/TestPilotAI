"""LangGraph coordinates one bounded QA run and persists decisions as they happen."""

import asyncio
from dataclasses import asdict
from time import monotonic
from typing import TypedDict
from urllib.parse import urlsplit

import networkx as nx
from langgraph.graph import END, START, StateGraph

from .browser import Browser
from .execution import Executor, minimize
from .model import Scenario
from .planner import Planner


class State(TypedDict, total=False):
    count: int
    selected: Scenario | None
    observation: dict


GUIDANCE = {
    "discount": ("Promotion arithmetic or rounding", "Compute the promotion from the documented 10% rate."),
    "order": ("Repeated submission reaches the order handler", "Use a per-cart idempotency key and return the existing order."),
    "stock": ("Inventory decrement differs from the purchased quantity", "Apply the quantity once and enforce a nonnegative balance."),
    "validation": ("Quantity validation may be missing in the cart handler", "Validate positive quantities before updating the cart."),
    "reservation": ("Availability check and reservation may be uncoordinated", "Enforce one booking per room and date in the transaction."),
    "offline": ("Recovery may overwrite the last saved cart", "Restore the persisted cart before applying pending changes."),
    "session_expiry": ("The expiration flow may discard recoverable guest state", "Preserve the demo session handoff through recovery."),
}


class Engine:
    def __init__(self, chromium, config, store, run, directory, fixture_state=None,
                 strategy="adaptive", seed=1, benchmark=False):
        self.store = store
        self.run = run
        self.config = config
        self.directory = directory
        self.fixture = fixture_state is not None
        self.benchmark = benchmark
        namespace = "demo" if self.fixture else str(urlsplit(config.url).netloc)
        self.memory_key = "history:" + namespace
        history = {} if benchmark else store.setting(self.memory_key, {})
        self.planner = Planner(config, self.fixture, strategy, seed, history)
        self.browser = Browser(chromium, config, directory, self.emit, fixture=self.fixture)
        self.executor = Executor(self.browser, fixture_state)
        self.graph = nx.DiGraph()
        self.graph.add_node(config.url, visited=False)
        self.results = []
        self.bugs = {}
        self.verification = []
        self.last_model_count = -100
        self.started = 0.0

    def emit(self, kind, **data):
        self.store.add(self.run, kind, **data)

    async def plan(self, state):
        count = state["count"]
        while (self.directory / "pause").exists() and not (self.directory / "stop").exists():
            await asyncio.sleep(0.2)
        if ((self.directory / "stop").exists() or count >= self.config.max_tests
                or not self.planner.pending or self.browser.requests >= self.config.max_requests):
            return {"selected": None}
        if self.config.model and (count == 1 or count - self.last_model_count >= 4 and count > 1):
            self.last_model_count = count
            try:
                options = {key: case.title for key, case in self.planner.pending.items()}
                suggestions = await asyncio.to_thread(self.planner.ollama, options, self.results[-3:])
                self.emit("message", role="Planner", text="Ollama ranked available scenarios.", mode=self.planner.mode)
                for rule in suggestions:
                    self.emit("suggestion", **rule)
            except (OSError, KeyError, TypeError, ValueError) as error:
                self.planner.mode = "Deterministic"
                self.emit("message", role="Planner", text=f"Ollama unavailable ({type(error).__name__}). Using deterministic planning.",
                          mode=self.planner.mode)
        choices = [{"key": case.key, "title": case.title, "score": self.planner.scores(case)[0]}
                   for case in self.planner.pending.values()]
        self.emit("plan", scenarios=sorted(choices, key=lambda case: case["score"], reverse=True))
        scenario = self.planner.choose()
        score, components = self.planner.scores(scenario)
        self.emit("decision", key=scenario.key, scenario=scenario.title, agent={"visit": "Explorer",
                  "multi": "Multi-User", "chaos": "Chaos", "rule": "Invariant",
                  "fixture_rule": "Execution"}[scenario.kind], score=score,
                  components=dict(zip(("business risk", "bug history", "coverage", "efficiency"), components)),
                  strategy=self.planner.strategy)
        return {"selected": scenario}

    async def act(self, state):
        case = state["selected"]
        result = await self.executor.run(case, f"case-{state['count'] + 1}", capture=not self.benchmark)
        return {"observation": result}

    async def observe(self, state):
        case, result = state["selected"], state["observation"]
        if case.kind == "visit" and result.get("status_code"):
            self.graph.add_node(case.url, visited=True, status=result.get("status_code"),
                                controls=result.get("controls", []))
            links = result.get("links", [])
            for link in links:
                url = link["url"]
                if url not in self.graph:
                    self.graph.add_node(url, visited=False)
                self.graph.add_edge(case.url, url, label=link["label"])
            self.planner.discover(links)
        for url, status in self.browser.visits.items():
            self.graph.add_node(url, visited=True, status=status)
        self.graph.add_edges_from(sorted(self.browser.transitions))
        self.emit("graph", nodes=self.graph_as_rows(), edges=list(self.graph.edges))
        self.planner.observe(case, result)
        self.results.append({"key": case.key, "kind": case.kind, "passed": result.get("passed"),
                             "actual": result.get("actual"), "duration": result["duration"]})
        self.emit("result", scenario=asdict(case), **result)
        return {}

    async def verify(self, state):
        case, result = state["selected"], state["observation"]
        if result.get("passed") is False and result.get("signature") and result["signature"] not in self.bugs:
            await self.analyze(case, result, state["count"])
        return {"count": state["count"] + 1}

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
            "key": case.key, "title": case.title, "url": case.url, "severity": "High" if case.risk >= 85 else "Medium",
            "actual": result["actual"], "expected": result["expected"], "confirmed": confirmed,
            "possible_cause": hint, "suggested_fix": fix, "screenshot": result.get("screenshot"),
            "replay_screenshot": replay.get("screenshot"),
            "steps": list(steps) or self.reproduction(case), "reduced": list(reduced),
            "removed": len(steps) - len(reduced), "replay_success_rate": float(confirmed),
            "reduction_attempts": attempts, "reduction_matches": successes,
        }
        self.bugs[signature] = bug
        self.emit("bug", **bug)

    def reproduction(self, case):
        if case.kind == "multi":
            return [f"Open {case.url} in {self.config.users} independent browser contexts.",
                    "Submit Reserve demo room simultaneously.", "Reload and read confirmed reservations."]
        if case.kind == "chaos":
            return [f"Open {case.url}.", f"Apply condition {case.key}.", "Restore connectivity or session and check the outcome."]
        return [f"Open {case.url}.", "Compare the observed result with the reported expectation."]

    def graph_as_rows(self):
        return [{"url": url, **data} for url, data in self.graph.nodes(data=True)]

    def summary(self):
        recovered = [case["passed"] for case in self.results if case["kind"] == "chaos" and case["passed"] is not None]
        visited = sum(data["visited"] for _, data in self.graph.nodes(data=True))
        return {"tests": len(self.results), "passed": sum(case["passed"] is True for case in self.results),
                "failed": sum(case["passed"] is False for case in self.results),
                "inconclusive": sum(case["passed"] is None for case in self.results),
                "confirmed": [bug["key"] for bug in self.bugs.values() if bug["confirmed"]],
                "coverage": round(100 * visited / max(1, len(self.graph)), 1),
                "visited": visited, "discovered": len(self.graph), "actions": self.browser.actions,
                "seconds": round(monotonic() - self.started, 3),
                "reproduction_rate": sum(self.verification) / len(self.verification) if self.verification else None,
                "resilience": round(100 * sum(recovered) / len(recovered), 1) if recovered else None,
                "chaos_samples": len(recovered), "mode": self.planner.mode,
                "sequence": [result["key"] for result in self.results]}

    async def execute(self):
        self.started = monotonic()
        self.emit("message", role="User", text=self.config.mission, mode=self.planner.mode)
        graph = StateGraph(State)
        for name in ("plan", "act", "observe", "verify"):
            graph.add_node(name, getattr(self, name))
        graph.add_edge(START, "plan")
        graph.add_conditional_edges("plan", lambda state: "act" if state["selected"] else END, ["act", END])
        graph.add_edge("act", "observe")
        graph.add_edge("observe", "verify")
        graph.add_edge("verify", "plan")
        await graph.compile().ainvoke({"count": 0}, {"recursion_limit": self.config.max_tests * 4 + 6})
        if not self.benchmark:
            self.store.save(self.memory_key, self.planner.history)
        summary = self.summary()
        self.emit("summary", **summary)
        return summary
