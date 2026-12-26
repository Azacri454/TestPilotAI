"""One bounded mission with shared exploration and independent fixture experiments."""

import os
from time import monotonic

from .demo import fixture
from .model import FAULTS, TESTING_MODES, Scenario, origin, origin_url

LABELS = {**TESTING_MODES, "multi": "Multi-User Testing", "chaos": "Chaos Testing",
          "benchmark": "Benchmark", "map": "Site Mapping"}
ISOLATED = {"multi", "chaos", "benchmark"}


LOCAL_FAULTS = ("offline", "slow", "api_error", "timeout")


def isolated_target(site):
    """Only deployment-approved, exact IP loopback origins may run local labs."""
    if not site or origin(site)[1] not in {"127.0.0.1", "::1"}:
        return False
    canonical = origin_url(site)
    return any(item.strip() in {canonical, canonical + "/"}
               for item in os.getenv("TESTPILOT_ISOLATED_ORIGINS", "").split(","))


def automatic_plan(demo, mode, labs=False, *, external_multi=False):
    if demo:
        return list(LABELS)
    keys = ["passive"]
    if mode in {"interactive", "functional"}:
        keys.append("interactive")
    if mode == "functional":
        keys.append("functional")
    if labs:
        keys.extend(["multi", "chaos"])
    elif external_multi:
        keys.append("multi")
    return keys + ["map"]


def mode_for(selected):
    return "functional" if "functional" in selected else "interactive" if "interactive" in selected else "passive"


def schedule(config, options):
    selected = options["capabilities"]
    if (not isinstance(selected, list) or not selected or any(not isinstance(k, str) or k not in LABELS for k in selected)
            or len(set(selected)) != len(selected)):
        raise ValueError("Select one or more distinct testing capabilities.")
    demo = options.get("fixture") is True
    if options.get("lab") or options.get("benchmark") or options.get("seeds"):
        raise ValueError("Legacy jobs cannot override a unified mission.")
    if type(options.get("fixture", False)) is not bool or (demo and not config.isolated):
        raise ValueError("Invalid fixture selection.")
    labs = bool({"multi", "chaos"}.intersection(selected))
    external_multi = "multi" in selected and not config.isolated
    if bool(config.concurrent_approval) != external_multi:
        raise ValueError("External Multi-User requires a separate concurrent read approval.")
    if not demo:
        if "benchmark" in selected:
            raise ValueError("Benchmark requires fresh seeded and reference fixtures.")
        if external_multi and ("chaos" in selected or config.concurrent_approval != origin_url(config.url)
                               or not config.staging_revision.startswith("multi:")):
            raise ValueError("Only approved concurrent reads are available on staging. Chaos remains isolated.")
        if labs and ((not external_multi and not isolated_target(config.url))
                     or options.get("lab_origin") != origin_url(config.url)):
            raise ValueError("Local labs require an approved isolated origin and separate mission consent.")
        if "chaos" in selected and not set(config.faults).issubset(LOCAL_FAULTS):
            raise ValueError("Session expiry requires a fixture contract.")
    strategy = options.get("strategy", "custom")
    if strategy not in ("automatic", "custom"):
        raise ValueError("Unknown testing strategy.")
    if strategy == "automatic" and selected != automatic_plan(
            demo, config.testing_mode, bool(options.get("lab_origin")) and not external_multi,
            external_multi=external_multi):
        raise ValueError("Automatic plan does not match mission permissions.")
    if config.testing_mode != mode_for(selected) or not config.authorized or not config.allowed_origin:
        raise ValueError("Confirm permission for the target and selected testing scope.")
    if (config.functional or config.workflows) and ("functional" not in selected or demo):
        raise ValueError("Workflows require an explicitly authorized local application.")
    phases = []
    if demo and "functional" in selected:
        phases.append(("contracts", 5, 1))
    if "multi" in selected:
        phases.append(("multi", 2, 1))
    if "chaos" in selected:
        if not config.faults or len(set(config.faults)) != len(config.faults):
            raise ValueError("Choose distinct recovery conditions.")
        phases.append(("chaos", 1 + len(config.faults), 1))
    if "benchmark" in selected:
        seeds, size = options.get("trial_seeds"), options.get("trial_size")
        if (not isinstance(seeds, list) or not 1 <= len(seeds) <= 10 or any(type(s) is not int for s in seeds)
                or len(set(seeds)) != len(seeds) or type(size) is not int or not 2 <= size <= 15):
            raise ValueError("Use 1-10 distinct integer seeds and 2-15 scenarios per trial.")
        phases.append(("benchmark", size, 6 * len(seeds)))
    scan = bool(set(selected) - ISOLATED - ({"functional"} if demo else set()))
    reserved = sum(size * count for _, size, count in phases)
    if reserved + int(scan) > config.max_tests:
        raise ValueError(f"Increase the scenario budget to at least {reserved + int(scan)} or reduce the selection.")
    if scan:
        phases.insert(0, ("explore", config.max_tests - reserved, 1))
    if config.max_requests < 10 * sum(count for _, _, count in phases):
        raise ValueError("Reserve at least ten requests for each phase and each benchmark trial.")
    return phases


class Journal:
    """Keep the parent ID, separate trial data and avoid publishing intermediate totals."""

    def __init__(self, store, phase, trial=None):
        self.store, self.phase, self.trial = store, phase, trial

    def __getattr__(self, name):
        return getattr(self.store, name)

    def add(self, run, kind, **data):
        if self.trial:
            kind = "trial_" + kind
            data["trial"] = self.trial
        elif kind == "summary":
            kind = "phase_summary"
        self.store.add(run, kind, phase=self.phase, **data)


def primary_graph(groups):
    graphs = groups.get("graph", [])
    return next((g for g in reversed(graphs) if g.get("phase") == "explore"), graphs[-1] if graphs else {})


def per_capability(selected, groups, parent="running"):
    phases = {e["phase"]: e for e in groups.get("phase", [])}
    cases = groups.get("result", [])
    bugs = groups.get("bug", [])
    for key in selected:
        phase = key if key in ISOLATED else "explore"
        if key == "functional" and "contracts" in phases:
            phase = "contracts"
        stage = phases.get(phase, {})
        status = stage.get("status", "queued")
        if phase == "contracts" and status == "queued" and phases.get("explore", {}).get("status") == "running":
            status = "running"
        if parent not in {"queued", "running"}:
            if status == "queued":
                status = "not started"
            elif status == "running":
                status = parent
        rows = [r for r in cases if r.get("phase") == phase]
        if phase == "explore":
            kinds = {"passive": {"visit", "rule"}, "map": {"visit"}, "interactive": {"interaction"},
                     "functional": {"form_check", "layout_check", "workflow", "rule", "interaction"}}[key]
            rows = [r for r in rows if r["scenario"]["kind"] in kinds]
        elif key != "benchmark":
            rows = [r for r in rows if r["scenario"]["kind"] != "visit"]
        if phase == "contracts":
            rows += [r for r in cases if r.get("phase") == "explore" and r["scenario"]["kind"] in
                     {"form_check", "layout_check", "rule", "workflow"}]
        ids = {(r.get("phase"), r["scenario"]["key"]) for r in rows}
        related = [b for b in bugs if (b.get("phase"), b.get("scenario_key")) in ids]
        if key == "benchmark":
            trials = groups.get("benchmark", [])
            progress = f"{len(trials)}/{stage.get('count', '?')} trials"
            outcome = f"{sum(t['tests'] for t in trials)} scenarios"
            titles = sorted({name for t in trials for name in t["confirmed"]})
        else:
            passed = sum(r.get("passed") is True for r in rows)
            failed = sum(r.get("passed") is False for r in rows)
            progress = f"{len(rows)} evaluated"
            if phase in {"multi", "chaos"} and stage.get("budget"):
                progress = f"{len(rows)}/{stage['budget'] - 1} checks"
            outcome = f"{passed} passed, {failed} failed, {len(rows)-passed-failed} unresolved"
            if key == "map":
                nodes = primary_graph(groups).get("nodes", [])
                progress = f"{sum(bool(n.get('visited')) for n in nodes)}/{len(nodes)} URLs visited"
            if status == "complete" and passed + failed == 0:
                status = "inconclusive"
                if not rows:
                    outcome = "No eligible scenarios executed. Review skipped controls in Workspace."
            titles = [b["title"] + (f" ({b['target']})" if b.get("target") else "")
                      + ("" if b["confirmed"] else " (suspected)") for b in related]
        yield dict(name=LABELS[key], status=status, progress=progress, outcome=outcome, bugs=", ".join(titles))


async def orchestrate(chromium, config, options, store, run, directory, deadline, benchmark, mission_status):
    from .engine import Engine

    phases = schedule(config, options)
    for name, size, count in phases:
        store.add(run, "phase", phase=name, status="queued", count=count, budget=size * count)
    started = monotonic()
    summaries, statuses = [], []
    remaining = config.max_requests
    units = sum(count for _, _, count in phases)
    reason = "exploration_exhausted"
    for name, size, count in phases:
        if (directory / "stop").exists() or monotonic() >= deadline:
            reason = "stopped" if (directory / "stop").exists() else "mission_timeout"
            break
        # Reserve an equal minimum for later trials. Business workflows include
        # replay and minimization and may use more requests than simple visits.
        units -= count
        limit = remaining // count if name == "benchmark" else remaining - 10 * units
        if name == "explore" and units:
            limit = max(10, limit // 2)
        journal = Journal(store, name)
        journal.add(run, "phase", status="running", count=count, budget=size * count, requests=limit * count)
        cfg = config.model_copy(update={"max_tests": size, "max_requests": limit})
        if name == "explore" and options["capabilities"] == ["map"]:
            cfg = cfg.model_copy(update={"rules": []})
        if name != "explore":
            cfg = cfg.model_copy(update={"rules": [], "model": "", "testing_mode": "passive", "functional": False,
                                         "workflows": [], "faults": list(FAULTS) if name == "benchmark" else cfg.faults,
                                         "users": 2 if name == "benchmark" else cfg.users})
        if name == "benchmark":
            rows = await benchmark(chromium, cfg, journal, run, directory, options["trial_seeds"], deadline)
            status = "complete" if len(rows) == count and all(
                row["tests"] == size and row["finish_reason"] in {"scenario_budget", "exploration_exhausted"}
                for row in rows) else "partial"
        else:
            if name == "multi" and not cfg.isolated:
                cfg = cfg.model_copy(update={"staging_approval": "", "requests_per_second": min(4, cfg.requests_per_second)})
                cfg.require_staging_approval(store.staging_grants())
            async def execute(local, state=None):
                engine = Engine(chromium, local, journal, run, directory, state, deadline=deadline,
                                lab="fixture_rule" if name == "contracts" else name if state else None)
                if not options.get("fixture") and name in {"multi", "chaos"}:
                    # Keep generic request guards and exclude every fixture action.
                    engine.planner.lab = name
                    if name == "multi":
                        engine.planner.offer(Scenario("concurrent-read", "Concurrent page availability",
                                                      "multi", local.url, 75))
                    else:
                        for fault in local.faults:
                            engine.planner.offer(Scenario(fault, f"Page recovery after {fault}", "chaos", local.url, 65))
                engine.browser.capture_prefix = name + "-"
                return await engine.execute()

            if options.get("fixture"):
                with fixture(options["bugs"]) as (url, state):
                    local = cfg.model_copy(update={"url": url, "allowed_origin": url})
                    row = await execute(local, None if name == "explore" else state)
            else:
                row = await execute(cfg)
            rows = [row]
            status = mission_status(row["finish_reason"], row)
            if name != "explore" and status == "complete" and row["checks_conclusive"] < size - 1:
                status = "inconclusive"
        remaining -= sum(row["requests"] for row in rows)
        summaries.extend(rows)
        if (directory / "stop").exists() or monotonic() >= deadline:
            status = "stopped" if (directory / "stop").exists() else "timed_out"
        statuses.append(status)
        journal.add(run, "phase", status=status, count=count, budget=size * count,
                    consumed=sum(r["requests"] for r in rows))
        if status != "complete":
            reason = rows[-1]["finish_reason"] if rows else "mission_timeout"
        if status in {"error", "stopped", "timed_out"}:
            reason = {"error": "entry_failed", "timed_out": "mission_timeout"}.get(status, reason)
            if status == "stopped" and reason != "approval_revoked":
                reason = "stopped"
            break
    if not summaries:
        return reason, mission_status(reason)
    summary = dict(summaries[0])
    for field in ("tests", "passed", "failed", "inconclusive", "requests", "actions", "checks_attempted",
                  "checks_conclusive", "unresolved_visits"):
        summary[field] = sum(row[field] for row in summaries)
    summary["benchmark_tests"] = sum(r["tests"] for r in summaries if "variant" in r)
    summary["confirmed"] = [key for row in summaries if "variant" not in row for key in row["confirmed"]]
    summary["resilience"] = next((r["resilience"] for r in summaries if "variant" not in r and r["chaos_samples"]), None)
    summary["chaos_samples"] = sum(r["chaos_samples"] for r in summaries if "variant" not in r)
    summary.update(seconds=round(monotonic() - started, 3), finish_reason=reason,
                   testing_mode=config.testing_mode, sequence=[key for r in summaries for key in r["sequence"]])
    if len(summaries) > 1:
        summary["reproduction_rate"] = None
    if phases[0][0] == "benchmark":
        summary.update(visited=0, discovered=0, coverage=0, navigation={}, state_coverage={})
        for key in ("strategy", "variant", "seed", "true_positives", "false_positives", "detection_rate", "false_positive_rate"):
            summary.pop(key, None)
    groups = {}
    for event in store.events(run):
        if event["kind"] in {"result", "bug", "phase", "graph", "benchmark"}:
            groups.setdefault(event["kind"], []).append(event["data"])
    outcomes = list(per_capability(options["capabilities"], groups))
    if reason == "exploration_exhausted" and any(r["status"] == "inconclusive" for r in outcomes):
        reason = summary["finish_reason"] = "incomplete_capabilities"
        statuses = [r["status"] for r in outcomes]
    store.add(run, "summary", **summary)
    if reason in {"stopped", "approval_revoked", "mission_timeout", "entry_failed", "entry_restricted"}:
        return reason, mission_status(reason)
    return reason, ("complete" if all(s == "complete" for s in statuses) else
                    "inconclusive" if all(s == "inconclusive" for s in statuses) else "partial")
