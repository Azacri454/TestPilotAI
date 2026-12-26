"""Serve the original TestPilot workspace with a restricted jury role."""
import os
import time
import re
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from nicegui import ui

from .controller import Controller
from .jury_auth import Guard


class JuryController(Controller):
    def __init__(self, directory, model):
        super().__init__(directory)
        self.model = model
        self.starts = []

    def start(self, config, **options):
        self.reconcile()
        if os.getenv("TESTPILOT_DIRECT") == "1" and (config.mission or config.requirements):
            raise ValueError("Public sessions use automatic discovery only.")
        if (options.get("demo") is not True or not config.isolated or not options.get("capabilities")
                or options.get("lab_origin") or config.workflows or config.rules or config.staging):
            raise ValueError("Only the isolated Northstar fixture is available.")
        if len(options.get("trial_seeds", [])) > 2 or options.get("trial_size", 2) > 5:
            raise ValueError("Use up to two benchmark seeds and five scenarios per trial.")
        if config.max_tests > 50 or config.max_requests > 800 or config.max_duration_s > 500:
            raise ValueError("Session limits are 50 tests, 800 requests and 500 seconds.")
        now = time.monotonic()
        if self.processes or len(self.starts) >= 12 or self.starts and now - self.starts[-1] < 30:
            raise ValueError("One mission at a time. 30 s cooldown. 12 missions per session.")
        config = config.model_copy(update={"model": self.model, "recording": False, "requests_per_second": 10})
        run = super().start(config, **options)
        self.starts.append(now)
        return run


def create(directory, password, port, model):
    os.environ["TESTPILOT_DATA"] = str(directory)
    os.environ["TESTPILOT_STAGING_ORIGINS"] = ""
    from . import ui as workspace

    controller = JuryController(directory, model)
    workspace.CORE = controller
    workspace.STORE = controller.store
    workspace.JURY = True
    api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @api.get("/admin")
    def unavailable():
        raise HTTPException(404)

    @api.get("/evidence/{run}/{name}")
    def evidence(run: str, name: str):
        if re.fullmatch(r"[a-zA-Z0-9_.-]+", name) and any(row["id"] == run for row in controller.store.runs()):
            path = controller.paths(run) / name
            if (path.parent == controller.paths(run) and path.is_file()
                    and (name in {"report.json", "report.html"} or path.suffix == ".png")):
                return FileResponse(path, filename=name if path.suffix != ".png" else None)
        raise HTTPException(404)

    ui.run_with(api, title="TestPilot AI", reconnect_timeout=30, show_welcome_message=False)
    return Guard(api, password, f"127.0.0.1:{port}", directory / "public-host",
                 direct=os.getenv("TESTPILOT_DIRECT") == "1")


if __name__ == "__main__":
    port = int(os.environ["JURY_PORT"])
    app = create(Path(os.environ["JURY_DIR"]), os.environ.pop("JURY_PASSWORD"), port,
                 os.getenv("TESTPILOT_MODEL", "qwen2.5:1.5b"))
    uvicorn.run(app, host="127.0.0.1", port=port, proxy_headers=False, access_log=False,
                ws="websockets", ws_max_size=65536, limit_concurrency=48)
