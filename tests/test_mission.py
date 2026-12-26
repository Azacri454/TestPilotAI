import asyncio

import pytest

from testpilot.controller import Controller
from testpilot.mission import LABELS, per_capability, schedule
from testpilot.model import Config
from testpilot.worker import run_worker


def local(**values):
    site = "http://127.0.0.1:8888"
    return Config(url=site, allowed_origin=site, authorized=True, **values)


@pytest.mark.parametrize("capabilities", [[], ["bad"], ["map", "map"], ["multi"], ["chaos"], ["benchmark"],
                                           ["passive", "functional"], ["interactive"]])
def test_reject_invalid_scope(tmp_path, capabilities):
    controller = Controller(tmp_path)
    with pytest.raises(ValueError):
        controller.start(local(), capabilities=capabilities)
    assert not controller.store.runs()


def test_worker_rejects_tampered_external_lab_before_launch(tmp_path):
    store = Controller(tmp_path).store
    site = "https://preview.example.test"
    cfg = Config(url=site, authorized=True, allowed_origin=site)
    run = store.create(dict(cfg.model_dump(), capabilities=["map", "chaos"], fixture=False))
    with pytest.raises(ValueError, match="isolated"):
        asyncio.run(run_worker(store.path, tmp_path/run, run))
    assert store.runs()[0]["status"] == "error"
    assert not any(e["kind"] == "result" for e in store.events(run))


def test_combined_budget_and_discovery():
    opts = dict(capabilities=list(LABELS), fixture=True, trial_size=2, trial_seeds=[7])
    cfg = local(testing_mode="functional", max_tests=50)
    plan = schedule(cfg, opts)
    assert plan == [("explore", 25, 1), ("contracts", 5, 1), ("multi", 2, 1), ("chaos", 6, 1), ("benchmark", 2, 6)]
    with pytest.raises(ValueError, match="budget"):
        schedule(cfg.model_copy(update={"max_tests": 25}), opts)
    with pytest.raises(ValueError, match="requests"):
        schedule(cfg.model_copy(update={"max_requests": 99}), opts)
    with pytest.raises(ValueError, match="seeds"):
        schedule(cfg, dict(opts, trial_seeds=[7, 7]))
    assert schedule(local(), dict(capabilities=["map", "passive"])) == [("explore", 14, 1)]


def test_not_run_is_not_success():
    groups = {"phase": [{"phase": "explore", "status": "error"}, {"phase": "multi", "status": "queued"}]}
    assert [r["status"] for r in per_capability(["map", "multi"], groups, "error")] == ["error", "not started"]


def test_automatic_isolated_application(tmp_path, monkeypatch):
    from tests.test_interactions import application
    from testpilot.mission import LOCAL_FAULTS, automatic_plan
    import json
    with application(documents=True) as (url, writes):
        site = url.rstrip("/")
        config = Config(url=url, authorized=True, allowed_origin=site, faults=list(LOCAL_FAULTS),
                        recording=False, max_tests=20, max_requests=80)
        spec = dict(config.model_dump(), capabilities=automatic_plan(False, "passive", True),
                    lab_origin=site, strategy="automatic", fixture=False)
        monkeypatch.setenv("TESTPILOT_ISOLATED_ORIGINS", "https://example.org," + site + "/bad")
        with pytest.raises(ValueError):
            schedule(config, spec)
        monkeypatch.setenv("TESTPILOT_ISOLATED_ORIGINS", site)
        with pytest.raises(ValueError):
            schedule(config, dict(spec, lab_origin=""))
        with pytest.raises(ValueError):
            schedule(config, dict(spec, capabilities=["passive"]))
        store = Controller(tmp_path).store
        run = store.create(spec)
        asyncio.run(run_worker(store.path, tmp_path/run, run))
        doc = json.loads((tmp_path/run/"report.json").read_text(encoding="utf8"))
        cases = [e["data"] for e in doc["events"] if e["kind"] == "result"]
        print([(r["scenario"]["key"], r["actual"]) for r in cases])
        assert not writes and doc["session"]["status"] == "complete"
        assert all(r["passed"] for r in cases)
        assert len([r for r in cases if r["scenario"]["kind"] == "chaos"]) == 4
        assert len([r for r in cases if r["scenario"]["kind"] == "multi"]) == 1
        assert all(r["status"] == "complete" for r in doc["capabilities"])


def test_auto_plan_never_grants_staging_labs(monkeypatch):
    from testpilot.mission import automatic_plan, isolated_target
    monkeypatch.setenv("TESTPILOT_ISOLATED_ORIGINS", "https://example.org, *")
    assert not isolated_target("https://example.org")
    assert automatic_plan(False, "passive") == ["passive", "map"]
    assert automatic_plan(False, "functional") == ["passive", "interactive", "functional", "map"]
    assert automatic_plan(True, "functional") == list(LABELS)
