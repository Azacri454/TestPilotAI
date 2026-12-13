"""Own worker processes independently of the UI event loop."""
import os
import subprocess
import sys
from pathlib import Path

from .demo import BUGS
from .store import Store

ROOT = Path(__file__).resolve().parents[1]


class Controller:
    def __init__(self, data):
        self.data = data
        self.store = Store(data / "testpilot.sqlite")
        self.processes = {}

    def paths(self, run):
        return self.data / "evidence" / run

    def start(self, config, *, demo=False, bugs=BUGS, seeds=None):
        if not set(bugs) <= BUGS:
            raise ValueError("Unknown demo fixture defect.")
        if seeds and (len(seeds) > 10 or len(set(seeds)) != len(seeds)):
            raise ValueError("Use up to ten distinct seeds.")
        data = config.model_dump(mode="json")
        data.update(fixture=demo, bugs=[] if seeds else sorted(bugs), benchmark=bool(seeds), seeds=seeds or [])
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
