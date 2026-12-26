"""Read-only projections of mission events for NiceGUI and printable reports."""
from collections import defaultdict
import re


def record(groups, event):
    kind, data = event["kind"], event["data"]
    phase = data.get("phase")
    # A decision starts a primary attempt. Replay traffic after a result stays separate.
    pending = groups.setdefault("_attempts", {})
    if kind == "decision":
        pending[phase] = (data.get("key"), [])
    elif kind in {"action", "participant", "fault"} and phase in pending:
        pending[phase][1].append(dict(data, time=event.get("created"), event=kind))
    elif kind == "result":
        key, trace = pending.pop(phase, (None, []))
        if key and key == data["scenario"]["key"]:
            data = dict(data, trace=trace)
    groups.setdefault(kind, []).append(data)


def verdict(row):
    if row.get("interaction_status") == "skipped":
        return "Skipped"
    return {True: "Passed", False: "Failed", None: "Inconclusive"}[row.get("passed")]


def certificate_failure(row):
    return (row.get("passed") is None and row.get("scenario", {}).get("kind") == "visit"
            and any(marker in str(row.get("actual", "")).lower() for marker in (
                "https certificate verification failed", "unable to verify the first certificate",
                "unable to get local issuer certificate", "self-signed certificate")))


def comparison(row):
    expected, actual = row.get("expected"), row.get("actual")
    if certificate_failure(row):
        return ("A verified HTTPS connection", "The browser could not verify the website certificate. "
                "The page was not tested.")
    match = re.fullmatch(r"(le|ge|eq|lt|gt|ne) (.+)", str(expected))
    if match:
        op, limit = match.groups()
        words = dict(le="At most", ge="At least", eq="Exactly", lt="Less than", gt="More than", ne="Different from")
        expected = f"{words[op]} {limit}"
    if isinstance(actual, float):
        actual = str(int(actual)) if actual.is_integer() else str(actual)
    return tuple(str(x) if x is not None else "Not recorded" for x in (expected, actual))


def document_coverage(results):
    """Observed samples per primary scenario, excluding replays and benchmark trials."""
    totals = defaultdict(int)
    for row in results:
        for label, count in row.get("document_checks", {}).items():
            if count:
                totals[label] += count
    return dict(totals)


def related(row, groups):
    if row.get("trial"):
        return []
    return [b for b in groups.get("bug", []) if b.get("phase") == row.get("phase")
            and b.get("scenario_key") == row["scenario"]["key"]
            and (not b.get("screenshot") or b.get("screenshot") == row.get("screenshot"))]


def describe(row):
    case = row["scenario"]
    kind = case["kind"]
    trace = row.get("trace", [])
    participants = [e for e in trace if e["event"] == "participant"]
    users = row.get("users") or len({e["user"] for e in participants}) or None
    actions = [e["name"] for e in trace if e["event"] == "action"]
    metric = re.fullmatch(r"""\[data-metric=["']([\w -]+)["']\]""", (case.get("data") or {}).get("selector", ""))
    measure = metric[1].replace("_", " ").replace("-", " ") if metric else None
    expected, actual = comparison(row)
    explanation = ""
    if measure and isinstance(row.get("actual"), (int, float)) and row.get("rule"):
        explanation = f"The rule requires {expected.lower()} for {measure}. The measured value was {actual}."
    elif kind == "multi" and "HTTP [" in actual:
        explanation = "Each browser requested the page independently. Review each response below."
    timeline = []
    for item in participants:
        status = item["status"]
        action = {"ready": "Session ready", "submitted": "Submitted the action (acceptance checked separately)"}.get(status)
        if status == "submitted":
            prefix = f"User {item['user']} "
            matching = [name for name in actions if name.startswith(prefix)]
            if len(matching) == 1:
                action = matching[0] + " (submitted, individual acceptance unknown)"
        if status.startswith("HTTP "):
            action = "Requested the page and received " + status if status != "HTTP None" else "No response status recorded"
        timeline.append(((item["time"] or "Time unavailable").replace("T", " ").replace("+00:00", " UTC"),
                         item["user"], action or status))
    purpose = {
        "visit": "Check whether the browser can load the page.",
        "interaction": "Check how the interface responds to a permitted action.",
        "layout_check": "Check whether content fits the tested viewport.",
        "form_check": "Check form behavior against its declared constraints.",
        "multi": "Check whether independent browser sessions can use the same functionality concurrently.",
        "chaos": "Check whether normal behavior returns after a temporary failure.",
    }.get(kind, "Compare observed behavior with the scenario's expected result.")
    if kind == "chaos":
        fault = case["key"]
        purpose += " Planned disturbance: " + {
            "offline": "connection loss", "timeout": "request timeout", "slow": "delayed response",
            "api_error": "service unavailable (HTTP 503)"}.get(fault, fault.replace("_", " ")) + "."
    issue, impact = "No classification recorded", "No business impact established."
    if verdict(row) == "Failed":
        if kind == "multi" and row.get("rule"):
            issue = "Concurrent rule violation"
            impact = "Simultaneous actions may leave shared data inconsistent with the rule."
            if str(row.get("expected")).startswith(("le ", "lt ")):
                impact = "Concurrent actions may exceed the permitted limit. A race condition is possible, but the cause is unverified."
        elif kind == "multi":
            issue, impact = "Concurrent access failure", "Some users may be unable to load the page during simultaneous access."
        elif kind == "chaos":
            issue, impact = "Recovery failure", "Users may see incorrect state or lose access after service resumes."
    return dict(purpose=purpose, users=users, actions=actions, timeline=timeline, issue=issue,
                impact=impact, explanation=explanation)


def benchmark_summary(rows):
    if any(any(r.get(field) is None for field in ("seed", "variant", "strategy", "true_positives",
                                                  "false_positives")) for r in rows):
        return "Incomplete trial measurements. No reliable ranking."
    trials = defaultdict(dict)
    for row in rows:
        key = row["seed"], row["variant"]
        if key in trials[row["strategy"]]:
            return "Duplicate trial conditions prevent a reliable ranking."
        trials[row["strategy"]][key] = row
    keys = set().union(*trials.values())
    if (len(trials) < 2 or any(set(t) != keys for t in trials.values())
            or any((seed, v) not in keys for seed, _ in keys for v in ("seeded", "reference"))):
        return "No ranking yet. Compare strategies on matching seeds with both seeded and reference runs."
    scores = {}
    for strategy, trial in trials.items():
        hits = sum(r["true_positives"] for (_, variant), r in trial.items() if variant == "seeded")
        false = sum(r["false_positives"] for (_, variant), r in trial.items() if variant == "reference")
        scores[strategy] = hits, -false
    best = max(scores.values())
    names = [name for name, score in scores.items() if score == best]
    return ("Tie: " if len(names) > 1 else "Best measured strategy: ") + ", ".join(names) + ". " + " | ".join(
        f"{name}: {hits} seeded detections, {-fp} reference false positives" for name, (hits, fp) in scores.items()
    ) + ". Ranked by detections across matched trials, then fewer false positives. This comparison applies only to these trials."

