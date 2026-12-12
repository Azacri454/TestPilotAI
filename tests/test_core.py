import asyncio
from dataclasses import replace

import pytest

from testpilot.execution import minimize
from testpilot.model import Config, Rule, Scenario
from testpilot.planner import Planner
from testpilot.store import Store


def test_scope_requires_explicit_matching_origin():
    with pytest.raises(ValueError):
        Config(url="https://example.com", mission="Check links")
    with pytest.raises(ValueError):
        Config(url="https://example.com", mission="Check links", authorized=True, allowed_origin="https://example.org")
    assert Config(url="https://example.com", mission="Check links", authorized=True, allowed_origin="https://example.com")
    with pytest.raises(ValueError):
        Config(url="https://guest:secret@example.com", mission="Check links", authorized=True, allowed_origin="https://example.com")


def test_rule_review_and_adaptive_selection():
    url = "http://127.0.0.1:8081"
    planned = Config(url=url, mission="inventory stock", rules=[
        Rule(name="Approved", path="/one", selector="strong", op="ge", expected=0, approved=True),
        Rule(name="Unapproved", path="/two", selector="strong", op="ge", expected=0),
    ])
    planner = Planner(planned, demo=False)
    assert set(planner.pending) == {"entry", "rule-0"}
    assert planner.choose().key == "entry"
    first = Scenario("first", "Stock verification", "visit", url + "/stock", 70)
    second = replace(first, key="second", url=url + "/catalog")
    planner.offer(first)
    planner.offer(second)
    before = planner.scores(first)[0]
    planner.observe(first, {"passed": False})
    assert planner.scores(first)[0] > before
    assert planner.choose().key == "first"


def test_seeded_random_selection_reproducible():
    cfg = Config(url="http://127.0.0.1:8081", mission="review")
    choices = []
    for _ in range(2):
        planner = Planner(cfg, demo=False, strategy="random", seed=19)
        for key in "abcdef":
            planner.offer(Scenario(key, key, "visit", cfg.url + "/" + key, 40))
        choices.append([planner.choose().key for _ in range(7)])
    assert choices[0] == choices[1]


def test_delta_debugging_removes_steps():
    async def reproduces(steps):
        return "necessary" in steps
    reduced, attempts, matches = asyncio.run(minimize(("one", "necessary", "two", "three"), reproduces))
    assert reduced == ("necessary",)
    assert 0 < matches <= attempts <= 5


def test_sqlite_history_survives_reopen(tmp_path):
    database = tmp_path / "testpilot.sqlite"
    store = Store(database)
    run = store.create({"mission": "test"})
    store.status(run, "complete")
    store.add(run, "agent", score=42)
    store.save("settings", {"model": "example"})
    reopened = Store(database)
    assert reopened.runs()[0]["status"] == "complete"
    assert reopened.events(run)[0]["data"] == {"score": 42}
    assert reopened.setting("settings")["model"] == "example"


def test_ollama_only_ranks_known_scenarios_and_suggests_unapproved_rules(monkeypatch):
    import io
    import json

    request_data = {}

    class LocalResponse:
        def open(self, request, timeout):
            request_data.update(url=request.full_url, body=json.loads(request.data), timeout=timeout)
            answer = {"priorities": {"entry": 75, "unlisted": 99, "unknown": 900}, "rules": [
                {"name": "Visible stock", "path": "/catalog", "selector": "#stock",
                 "op": "ge", "expected": 0, "approved": True},
                {"name": "Invalid", "path": "//another.example", "selector": "#stock",
                 "op": "ge", "expected": 0},
            ]}
            return io.BytesIO(json.dumps({"response": json.dumps(answer)}).encode())

    monkeypatch.setattr("testpilot.planner.build_opener", lambda *_: LocalResponse())
    config = Config(url="http://127.0.0.1:8081/", mission="Check stock", model="local-model")
    planner = Planner(config, demo=False)
    suggested = planner.ollama({"entry": "Discover"}, [])
    assert request_data["url"] == "http://127.0.0.1:11434/api/generate"
    assert request_data["body"]["model"] == "local-model"
    assert planner.priorities == {"entry": 75}
    assert len(suggested) == 1 and suggested[0]["approved"] is False
    assert planner.mode.startswith("Ollama")
