import asyncio
from dataclasses import replace

import pytest

from testpilot.execution import minimize
from testpilot.model import Config, Rule, Scenario, origin_url
from testpilot.planner import Planner
from testpilot.store import Store


def test_repeated_network_blocks_defer_similar_checks():
    url = "http://127.0.0.1:8081/"
    cfg = Config(url=url, allowed_origin=origin_url(url), authorized=True, testing_mode="functional", max_tests=14)
    planner = Planner(cfg, demo=False)
    planner.observe(planner.choose(), {"passed": True})
    for i in range(8):
        planner.offer(Scenario(f"page{i}", "Page", "visit", url + str(i), 37))
        planner.offer(Scenario(f"layout{i}", "Mobile viewport", "layout_check", url + str(i), 78))
    for _ in range(2):
        check = planner.choose()
        assert check.kind == "layout_check"
        planner.observe(check, {"interaction_status": "skipped", "blocked_request": "GET script"})
        for _ in range(2):
            page = planner.choose()
            assert page.kind == "visit"
            planner.observe(page, {"passed": True})
    assert planner.choose().kind == "visit"
    planner.offer(Scenario("field", "Email", "form_check", url, 82))
    assert planner.choose().kind == "form_check"


def test_scope_requires_explicit_matching_origin():
    with pytest.raises(ValueError):
        Config(url="https://example.com", mission="Check links")
    with pytest.raises(ValueError):
        Config(url="https://example.com", mission="Check links", authorized=True, allowed_origin="https://example.org")
    assert Config(url="https://example.com", mission="Check links", authorized=True, allowed_origin="https://example.com")
    with pytest.raises(ValueError):
        Config(url="https://guest:secret@example.com", mission="Check links", authorized=True, allowed_origin="https://example.com")


@pytest.mark.parametrize(("url", "expected"), [
    ("https://Example.COM:443/catalog?sort=name#latest", "https://example.com"),
    ("http://example.com:8080/catalog", "http://example.com:8080"),
    ("http://[0:0:0:0:0:0:0:1]:8181/page", "http://[::1]:8181"),
    ("https://bücher.example/", "https://xn--bcher-kva.example"),
])
def test_origin_is_canonical_and_excludes_path(url, expected):
    assert origin_url(url) == expected


@pytest.mark.parametrize("url", [
    "example.com", "file:///tmp/page", "https://guest:secret@example.com",
    "https://example.com:0", "https://example.com:99999", "https://example.com\\other",
    "http://127.1", "https://[::1]unexpected",
])
def test_invalid_url_has_a_friendly_error(url):
    with pytest.raises(ValueError):
        origin_url(url)


def test_functional_mode_requires_an_approved_loopback_and_contract():
    contract = {"name": "Preview", "path": "/form", "button": "#preview",
                "outcome": "#result", "expected_text": "Ready"}
    with pytest.raises(ValueError, match="loopback"):
        Config(url="https://example.test", authorized=True, allowed_origin="https://example.test",
               functional=True, workflows=[contract])
    with pytest.raises(ValueError, match="approval|approved"):
        Config(url="http://127.0.0.1:8081", functional=True, workflows=[contract])


def test_automatic_plan_accepts_empty_inputs():
    cfg = Config(url="https://example.com", mission="  ", authorized=True, allowed_origin="https://example.com")
    assert cfg.mission == cfg.requirements == ""
    planner = Planner(cfg, demo=False)
    assert planner.choose().key == "entry"
    planner.discover([
        {"url": cfg.url + "/search", "label": "Product search"},
        {"url": cfg.url + "/about", "label": "About"},
    ])
    assert planner.choose().key == "visit:/search"
    assert any("forms" in objective for objective in planner.objectives())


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
            answer = {"priorities": {"entry": 75, "unlisted": 99, "unknown": 900},
                      "next": "entry", "reason": "The entry page has not been observed.", "rules": [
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
    assert planner.recommendation == {"scenario": "entry", "reason": "The entry page has not been observed."}


def test_report_coverage_and_ai_accounting():
    from testpilot.report import page_results, planning_summary
    nodes = [{"url": key, "visited": key in "ab"} for key in "abcd"]
    results = [{"scenario": {"kind": kind, "url": url}, "passed": verdict}
               for kind, url, verdict in [("form_check", "a", False), ("rule", "b", None), ("visit", "c", None)]]
    rows = list(page_results(nodes, results, [{"url": "a", "confirmed": False}]))
    assert [r["stage"] for r in rows] == ["Tested", "Visited", "Inaccessible or inconclusive", "Discovered"]
    assert rows[0]["confirmed"] == 0 and rows[0]["suspected"] == rows[0]["checks"] == 1
    ai = dict(accepted=1, selected=0, fallbacks=1, suggested_rules=0, hypotheses=1)
    assert "AI assisted" in planning_summary({"mode": "Deterministic", "ai": ai})
    assert "Deterministic" in planning_summary({"ai": dict(ai, accepted=0, hypotheses=0)})


def test_hypothesis_schema_only_references_failed_observations():
    planner = Planner(Config(url="http://127.0.0.1:8081/"), demo=False)
    recent = [{"key": "unknown", "passed": None}, {"key": "success", "passed": True}]
    assert "failure" not in planner.ollama_payload({"next": {}}, recent)["format"]["properties"]
    recent.append({"key": "failed", "passed": False})
    schema = planner.ollama_payload({"next": {}}, recent)["format"]
    assert schema["properties"]["failure"]["enum"] == ["failed"]

    import json
    for note, retained in [("stock", False), ("Check the quantity before and after saving.", True)]:
        response = dict(next="next", reason="Follow up", failure="failed", hypothesis=note)
        planner.accept_ollama({"next": {}}, {"response": json.dumps(response)})
        assert bool(planner.hypothesis) is retained


def test_lab_queue_is_scoped_even_with_custom_weights(tmp_path):
    from testpilot.controller import Controller
    cfg = Config(url="http://127.0.0.1:8081/", weights=(0, 0, 0, 1), faults=["slow"])
    links = [{"url": cfg.url + path, "label": path, "workflow": path}
             for path in ("hotel", "health", "cart")]
    for lab, key in (("multi", "reservation"), ("chaos", "slow")):
        planner = Planner(cfg, True, lab=lab)
        planner.discover(links)
        assert set(planner.pending) == {"entry", key}
        with pytest.raises(ValueError):
            Controller(tmp_path).start(cfg, lab=lab)
    with pytest.raises(ValueError):
        Controller(tmp_path).start(cfg.model_copy(update={"faults": []}), demo=True, lab="chaos")


def test_model_explanation_requires_matching_numeric_evidence():
    planner = Planner(Config(url="http://127.0.0.1:8081/"), demo=False)
    recent = [{"key": "check", "passed": False, "expected": "eq 45", "actual": 40.0}]
    planner.hypothesis = {"key": "check", "text": "Investigate the slow service and retry logic."}
    assert planner.grounded_hypothesis(recent) is None
    planner.hypothesis["text"] = "Observed 40 instead of 45. Check the calculation."
    assert planner.grounded_hypothesis(recent)["actual"] == 40
    assert planner.grounded_hypothesis([dict(recent[0], passed=None)]) is None
    assert planner.grounded_hypothesis([dict(recent[0], actual=-40)]) is None


def test_address_defaults_to_https_without_changing_scope():
    from testpilot.model import website_url

    assert website_url(" Example.TEST ") == "https://example.test/"
    assert website_url("//example.test:8443/help?tab=2#/notes") == "https://example.test:8443/help?tab=2#/notes"
    assert website_url("http://127.0.0.1:8000") == "http://127.0.0.1:8000/"
    assert website_url("example.test:443/path") == "https://example.test/path"
    for invalid in ("ftp://example.test", "user@example.test", "https://user:pw@example.test",
                    "javascript:alert(1)", "/page", "bad address", "example.test:99999", "https://"):
        with pytest.raises(ValueError):
            website_url(invalid)
