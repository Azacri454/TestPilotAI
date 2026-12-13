"""Portable session reports with local evidence links."""

import html
import json


def result_document(store, run):
    session = next(row for row in store.runs() if row["id"] == run)
    return {"session": session, "events": store.events(run)}


def write_reports(store, run, directory):
    document = result_document(store, run)
    json_path = directory / "report.json.tmp"
    json_path.write_text(json.dumps(document, indent=2, ensure_ascii=False), encoding="utf-8")
    json_path.replace(directory / "report.json")
    events = document["events"]
    items = []
    for event in events:
        data = event["data"]
        kind = event["kind"]
        if kind == "evidence":
            href = html.escape(data["file"], quote=True)
            items.append(f'<p>Evidence <a href="{href}">{href}</a></p>')
        if kind in {"bug", "result", "summary", "benchmark", "decision", "state_graph"}:
            details = html.escape(json.dumps(data, indent=2, ensure_ascii=False))
            items.append(f"<section><h2>{kind.title()}</h2><pre>{details}</pre></section>")
    status = html.escape(document["session"]["status"])
    report = f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>TestPilot AI report</title>
    <style>body{{background:#111a29;color:#e5ecf7;font:16px system-ui;max-width:900px;margin:3rem auto;padding:1rem}}
    a{{color:#9ac7ff}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:#1b273a;padding:1rem}}</style>
    <h1>TestPilot AI session report</h1><p>Session {run} · {status}</p>{''.join(items)}</html>"""
    html_path = directory / "report.html.tmp"
    html_path.write_text(report, encoding="utf-8")
    html_path.replace(directory / "report.html")
