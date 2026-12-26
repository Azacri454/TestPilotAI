"""Own worker processes independently of the UI event loop."""
import os
import subprocess
import sys
from pathlib import Path

from .demo import BUGS
from .mission import schedule
from .store import Store

ROOT = Path(__file__).resolve().parents[1]


class Controller:
    def __init__(self, data):
        self.data = data
        self.store = Store(data / "testpilot.sqlite")
        self.processes = {}

    def paths(self, run):
        return self.data / "evidence" / run

    def start(self, config, *, demo=False, bugs=BUGS, seeds=None, lab=None, capabilities=None, trial_size=2, trial_seeds=None,
              strategy="custom", lab_origin=""):
        if os.getenv("TESTPILOT_CLOUD") == "1":
            from .cloud import validate_target
            validate_target(config.url)
            if any(process.poll() is None for process in self.processes.values()):
                raise ValueError("Wait for the current cloud mission to finish.")
        if lab is not None and (not demo or seeds or lab not in ("multi", "chaos")):
            raise ValueError("Labs require an isolated demo fixture.")
        if lab == "chaos" and not config.faults:
            raise ValueError("Select at least one recovery condition.")
        if not set(bugs) <= BUGS:
            raise ValueError("Unknown demo fixture defect.")
        if seeds and (len(seeds) > 10 or len(set(seeds)) != len(seeds)):
            raise ValueError("Use up to ten distinct seeds.")
        if config.staging:
            config.require_staging_approval(self.store.staging_grants())
            if demo or seeds:
                raise ValueError("Staging permissions cannot be used for a fixture or benchmark.")
        data = config.model_dump(mode="json")
        data.update(fixture=demo, lab=lab, bugs=[] if seeds else sorted(bugs), benchmark=bool(seeds), seeds=seeds or [])
        if capabilities is not None:
            data.update(capabilities=capabilities, strategy=strategy, lab_origin=lab_origin, trial_size=trial_size, trial_seeds=[7] if trial_seeds is None else trial_seeds)
            schedule(config, data)
        run = self.store.create(data)
        directory = self.paths(run)
        directory.mkdir(parents=True, exist_ok=True)
        command = [sys.executable, "-m", "testpilot.worker", str(self.store.path), str(directory), run]
        environment = os.environ.copy()
        environment.update(LANGSMITH_TRACING="false", LANGCHAIN_TRACING_V2="false")
        if (ROOT / ".browsers").exists():
            environment.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(ROOT / ".browsers"))
        try:
            with (directory / "worker.log").open("wb") as log:
                self.processes[run] = subprocess.Popen(command, cwd=ROOT, env=environment, stdout=log,
                    stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        except OSError:
            self.store.status(run, "error")
            raise
        return run

    def reconcile(self):
        for run, process in list(self.processes.items()):
            if process.poll() is None:
                continue
            self.processes.pop(run)
            row = next(item for item in self.store.runs() if item["id"] == run)
            if row["status"] in {"queued", "running"}:
                self.store.status(run, "error")
                self.store.add(run, "message", role="Worker", text=f"Worker exited with code {process.returncode}.")

    def control(self, run, action):
        process = self.processes.get(run)
        if process is not None and process.poll() is not None:
            return False
        if not any(row["id"] == run and row["status"] in {"queued", "running"} for row in self.store.runs()):
            return False
        directory = self.paths(run)
        if not directory.is_dir():
            return False
        if action == "resume":
            (directory / "pause").unlink(missing_ok=True)
        elif action in {"pause", "stop"}:
            (directory / action).touch()
        self.store.add(run, "message", role="Operator", text=f"{action.title()} requested.")
        return True
