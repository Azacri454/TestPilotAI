import json
import pytest

from testpilot.controller import Controller
from testpilot.model import Config
from testpilot.showcase import workshop


@pytest.mark.parametrize("broken", [True, False])
def test_workshop_as_regular_url(tmp_path, broken):
    controller = Controller(tmp_path)
    with workshop(broken) as site:
        config = Config(url=site, authorized=True, allowed_origin=site.rstrip("/"),
                        testing_mode="interactive", recording=False)
        run = controller.start(config, capabilities=["passive", "interactive", "map"], strategy="automatic")
        assert controller.processes[run].wait(timeout=150) == 0
    folder = controller.paths(run)
    report = json.loads((folder / "report.json").read_text(encoding="utf8"))
    bugs = [e["data"] for e in report["events"] if e["kind"] == "bug"]
    print(report["session"]["status"], [b["title"] for b in bugs])
    assert {b["category"] for b in bugs} == ({"constraints", "label", "interaction"} if broken else set())
    assert len(bugs) == (3 if broken else 0)
    for bug in bugs:
        assert bug["confirmed"] and bug["steps"]
        for key in ("screenshot", "replay_screenshot"):
            assert (folder / bug[key]).read_bytes().startswith(b"\x89PNG")
    assert any(e["kind"] == "result" and e["data"]["scenario"]["kind"] == "interaction" for e in report["events"])
