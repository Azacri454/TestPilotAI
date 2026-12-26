from testpilot.presentation import benchmark_summary, comparison, describe, record, related, verdict
from testpilot.report import page_results


def test_replay_is_not_another_participant():
    groups = {}
    def emit(kind, **data):
        record(groups, dict(kind=kind, data=dict(phase="multi", **data), created="2026-01-01T11:12:13+00:00"))

    emit("decision", key="quota")
    emit("participant", user=1, status="ready")
    emit("participant", user=2, status="submitted")
    emit("result", scenario=dict(kind="multi", key="quota", data={"selector": '[data-metric="credits"]'}),
         passed=False, rule="quota", expected="le 5", actual=6.0, screenshot="primary.png")
    emit("participant", user=3, status="ready")
    emit("bug", scenario_key="quota", screenshot="other.png")
    emit("bug", scenario_key="quota", screenshot="primary.png", confirmed=False)
    row = groups["result"][0]
    detail = describe(row)
    assert detail["users"] == 2 and len(detail["timeline"]) == 2
    assert "11:12:13 UTC" in detail["timeline"][0][0]
    assert "credits" in detail["explanation"]
    assert comparison(row) == ("At most 5", "6")
    assert verdict(row) == "Failed"
    assert related(row, groups) == [groups["bug"][1]]
    assert not related(dict(row, phase="chaos"), groups)
    assert "unverified" in detail["impact"]


def test_incomplete_and_skipped_are_not_successes():
    row = dict(scenario=dict(kind="multi", key="read", url="x"))
    assert verdict(row) == "Inconclusive"
    assert describe(row)["users"] is None
    assert verdict(dict(row, interaction_status="skipped")) == "Skipped"
    pages = list(page_results([dict(url="x", visited=True), dict(url="y", visited=False)],
                              [dict(row, interaction_status="skipped"),
                               dict(scenario=dict(kind="visit", url="y"), restricted=True)], []))
    assert [p["stage"] for p in pages] == ["Skipped", "Inaccessible"]


def test_compare_matching_conditions_only():
    rows = [dict(strategy=name, variant=v, seed=1, true_positives=2, false_positives=0)
            for name in ("a", "b") for v in ("seeded", "reference")]
    assert "Tie" in benchmark_summary(rows)
    assert "No ranking" in benchmark_summary(rows[:-1])
    rows[-1]["false_positives"] = 1
    assert "Best measured strategy: a." in benchmark_summary(rows)
    assert "Incomplete" in benchmark_summary([{}])

def test_tls_failure_is_not_a_completed_visit():
    from testpilot.presentation import comparison
    row = {"scenario": {"kind": "visit"}, "passed": None,
           "actual": "Route.fetch: unable to verify the first certificate"}
    assert "not tested" in comparison(row)[1]
    assert row["actual"].startswith("Route.fetch")


