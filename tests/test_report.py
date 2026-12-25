import zipfile

from testpilot.report import render_report, report_bundle


def test_report_scopes_evidence_and_escapes_observations(tmp_path):
    session = {"id": "test", "config": {"url": "https://example.test/"}, "status": "partial"}
    bug = {"title": "<script>alert(1)</script>", "phase": "multi", "confirmed": True,
           "screenshot": "multi-case-1.png", "expected": 1, "actual": 2,
           "steps": ["Open <button>"], "logs": ["<iframe>"]}
    doc = {"session": session, "events": [{"kind": "bug", "data": bug}]}
    for phase, name, kind in [("multi", "multi-case-1.png", "screenshot"),
                              ("multi", "correct.webm", "video"), ("chaos", "another.webm", "video")]:
        (tmp_path / name).write_bytes(b"test")
        doc["events"].append({"kind": "evidence", "data": dict(phase=phase, scenario="case-1", type=kind, file=name)})
    html, files = render_report(doc, tmp_path, inline=True)
    assert "Sc\u00e9narios" in html and "Confirm\u00e9 par rejeu" in html
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "<iframe>" not in html and "&lt;button&gt;" in html
    assert '/evidence/test/correct.webm' in html and 'another.webm' not in html
    assert files == {"correct.webm", "multi-case-1.png"}
    with zipfile.ZipFile(report_bundle(doc, tmp_path)) as archive:
        assert set(archive.namelist()) == {"correct.webm", "report.pdf"}
        assert archive.read("report.pdf").startswith(b"%PDF-")
    doc["events"][-1]["data"]["phase"] = "multi"
    html, files = render_report(doc, tmp_path)
    assert "<video" not in html and files == {"multi-case-1.png"}


def test_failed_entry_report(tmp_path):
    doc = {"session": {"id": "a", "status": "error", "config": {}},
           "events": [{"kind": "finish", "data": {"finish_reason": "entry_failed"}},
                      {"kind": "message", "data": {"role": "Worker", "text": "Connection refused"}}]}
    html, files = render_report(doc, tmp_path)
    assert "Connection refused" in html and not files and "<video" not in html
    assert "Bilan des tests" in html and "<pre>" not in html
