"""Run reproducible benchmark trials without a NiceGUI session."""

import argparse
import json

from .controller import ROOT, Controller
from .model import Config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, nargs="+", default=[7])
    parser.add_argument("--budget", type=int, default=8)
    parser.add_argument("--data", type=lambda value: (ROOT / value).resolve(), default=ROOT / ".testpilot")
    args = parser.parse_args()
    controller = Controller(args.data)
    config = Config(url="http://127.0.0.1:8081/", max_tests=args.budget, recording=False,
                    mission="Prioritize checkout, reservations, stock, recovery and discount")
    run = controller.start(config, seeds=args.seeds)
    print(f"Benchmark session {run}", flush=True)
    try:
        status = controller.processes[run].wait()
    except KeyboardInterrupt:
        controller.control(run, "stop")
        status = controller.processes[run].wait()
    trials = [event["data"] for event in controller.store.events(run) if event["kind"] == "benchmark"]
    for trial in trials:
        print(json.dumps(trial))
    print(controller.paths(run) / "report.json")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
