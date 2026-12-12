"""Mission-aware scenario generation and explainable priority selection."""

import json
import random
import re
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, build_opener, ProxyHandler

from pydantic import ValidationError

from .model import Rule, Scenario

DEMO_CONTRACTS = (
    ("discount", "10% promotion on a $50 bag", "/cart", "total", "eq", 45, 78, ("catalog", "add", "cart", "discount")),
    ("order", "One order per cart", "/checkout", "orders", "le", 1, 95, ("catalog", "add", "checkout", "order", "order")),
    ("stock", "Inventory stays nonnegative after an order", "/catalog", "stock", "ge", 0, 91, ("catalog", "add", "checkout", "order", "catalog")),
    ("validation", "Cart quantity stays nonnegative", "/cart", "cart", "ge", 0, 67, ("catalog", "invalid_quantity", "add")),
)
RACE = Rule(name="One room may be reserved", path="/hotel", selector='[data-metric="reservations"]',
            op="le", expected=1, approved=True)
CART = Rule(name="Cart quantity survives reconnection", path="/cart", selector='[data-metric="cart"]',
            op="eq", expected=1, approved=True)
SESSION = Rule(name="Demo guest can recover an expired session", path="/account",
               selector='[data-metric="signed_in"]', op="eq", expected=1, approved=True)


class Planner:
    def __init__(self, config, demo, strategy="adaptive", seed=1, memory=None):
        self.config = config
        self.demo = demo
        self.strategy = strategy
        self.random = random.Random(seed)
        self.pending = {}
        self.completed = set()
        self.history = dict(memory or {})
        self.path_attempts = {}
        self.priorities = {}
        self.mode = "Deterministic"
        self.offer(Scenario("entry", "Inspect entry page", "visit", config.url, 65))
        for index, rule in enumerate(config.rules):
            if rule.approved:
                self.offer(Scenario(f"rule-{index}", rule.name, "rule", urljoin(config.url, rule.path),
                                    85, data=rule.model_dump()))

    def offer(self, scenario):
        if scenario.key not in self.completed:
            self.pending.setdefault(scenario.key, scenario)

    def discover(self, links):
        for link in links:
            if len(self.pending) + len(self.completed) >= 60:
                break
            url = link["url"]
            if url != self.config.url:
                path = urlsplit(url).path or "/"
                self.offer(Scenario("visit:" + path, link["label"] or path, "visit", url, 37))
            if not self.demo:
                continue
            workflow = link["workflow"]
            for key, title, path, metric, op, bound, risk, steps in DEMO_CONTRACTS:
                if urlsplit(url).path == path:
                    rule = Rule(name=title, path=path, selector=f'[data-metric="{metric}"]',
                                op=op, expected=bound, approved=True)
                    self.offer(Scenario(key, title, "fixture_rule", url, risk, steps, rule.model_dump()))
            if workflow == "hotel":
                self.offer(Scenario("reservation", RACE.name, "multi", url, 98, data=RACE.model_dump()))
            for fault in self.config.faults:
                if workflow == "cart" and fault == "offline":
                    self.offer(Scenario(fault, CART.name, "chaos", url, 81, data=CART.model_dump()))
                elif workflow == "account" and fault == "session_expiry":
                    self.offer(Scenario(fault, SESSION.name, "chaos", url, 80, data=SESSION.model_dump()))
                elif workflow == "health" and fault in {"slow", "api_error", "timeout"}:
                    self.offer(Scenario(fault, f"Inventory API recovery after {fault.replace('_', ' ')}",
                                        "chaos", url, 62))

    def components(self, scenario):
        path = urlsplit(scenario.url).path
        terms = set(re.findall(r"[a-z0-9]+", (self.config.mission + " " + self.config.requirements).lower()))
        title = set(re.findall(r"[a-z0-9]+", (scenario.title + " " + path).lower()))
        base = self.priorities.get(scenario.key, scenario.risk)
        return (min(100, base + 8 * len(terms & title)), self.history.get(path, 0),
                100 / (1 + self.path_attempts.get(path, 0)),
                100 / (1 + 0.22 * len(scenario.steps) + (0.65 if scenario.kind in {"multi", "chaos"} else 0)))

    def scores(self, scenario):
        parts = self.components(scenario)
        return round(sum(weight * value for weight, value in zip(self.config.weights, parts)), 2), parts

    def choose(self):
        if "entry" in self.pending:
            choice = self.pending["entry"]
        elif self.strategy == "random":
            choice = self.random.choice(list(self.pending.values()))
        elif self.strategy == "static":
            choice = max(self.pending.values(), key=lambda case: case.risk)
        else:
            choice = max(self.pending.values(), key=lambda case: self.scores(case)[0])
        del self.pending[choice.key]
        self.completed.add(choice.key)
        return choice

    def observe(self, scenario, result):
        path = urlsplit(scenario.url).path
        self.path_attempts[path] = self.path_attempts.get(path, 0) + 1
        if result.get("passed") is False:
            self.history[path] = min(100, self.history.get(path, 0) + 55)

    def ollama(self, scenario_keys, recent, timeout=8):
        """The model can rank existing typed scenarios and suggest reviewable business contracts."""
        prompt = {
            "mission": self.config.mission,
            "requirements": self.config.requirements,
            "scenarios": scenario_keys,
            "recent_results": recent,
            "instruction": "Return JSON with priorities (scenario key to integer 0-100) and rules "
                           "(name, path, selector, op eq/le/ge/lt, expected numeric). "
                           "Only rank listed scenarios. Rules are suggestions for human review.",
        }
        payload = {"model": self.config.model, "prompt": json.dumps(prompt), "format": "json",
                   "stream": False, "options": {"temperature": 0, "num_predict": 400}}
        request = Request("http://127.0.0.1:11434/api/generate", json.dumps(payload).encode(),
                          {"Content-Type": "application/json"})
        with build_opener(ProxyHandler({})).open(request, timeout=timeout) as response:
            answer = json.loads(json.loads(response.read(256_000))["response"])
        if not isinstance(answer, dict) or not isinstance(answer.get("priorities", {}), dict):
            raise ValueError("Model returned an invalid plan")
        self.priorities.update({key: value for key, value in answer.get("priorities", {}).items()
                                if key in scenario_keys and type(value) is int and 0 <= value <= 100})
        suggestions = []
        suggested_rules = answer.get("rules", [])
        for row in suggested_rules[:10] if isinstance(suggested_rules, list) else ():
            try:
                rule = Rule.model_validate(row)
                suggestions.append(rule.model_copy(update={"approved": False}).model_dump())
            except ValidationError:
                continue
        self.mode = "Ollama · " + self.config.model
        return suggestions
