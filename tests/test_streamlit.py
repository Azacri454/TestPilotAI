"""Smoke test with a real isolated browser worker."""
from pathlib import Path

import pytest

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest


def test_workspace(monkeypatch):
    for key in ("TARGET_URL", "OLLAMA_URL", "WORKSPACE_URL", "ACCESS_CODE"):
        monkeypatch.setenv("TESTPILOT_" + key, "")
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=90)
    app.run()
    assert not app.exception
    app.radio[0].set_value("Custom").run()
    app.slider[0].set_value(2)
    app.button[0].click().run()
    assert not app.exception and not app.error
    core = app.session_state["core"]
    run, process = next(iter(core.processes.items()))
    process.wait(timeout=150)
    directory = core.paths(run)
    assert process.returncode == 0, (directory / "worker.log").read_text(errors="replace")[-1000:]
    assert core.store.runs()[0]["status"] in ("partial", "complete")
    assert (directory / "report.json").is_file()
    assert (directory / "report.html").is_file()
    from testpilot.report import result_document, render_report
    html, _ = render_report(result_document(core.store, run), directory, standalone=True)
    assert html.startswith("<!doctype html>")
    for page in app.sidebar.radio[0].options:
        app.sidebar.radio[0].set_value(page).run()
        assert not app.exception, page
        if page == "Reports":
            app.button[0].click().run()
            assert not app.exception
            assert (directory / "report-with-evidence.zip").is_file()
