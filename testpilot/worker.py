"""Process entry point. Windows Playwright gets its own subprocess-capable event loop."""

import argparse
import os
import asyncio
from contextlib import AsyncExitStack, suppress
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic

from playwright.async_api import Error as BrowserError, async_playwright

from .demo import BUGS, fixture
from .engine import Engine, watch_mission
from .model import Config
from .mission import Journal, schedule, orchestrate
from .report import write_reports
from .store import Store

BROWSER_ARGS = ["--disable-background-networking", "--disable-sync", "--disable-features=DnsOverHttps",
                "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"]


async def benchmark(chromium, config, store, run, directory, seeds, deadline=None):
    expected = set(BUGS) - {"cart", "session"} | {"offline", "session_expiry"}
    cases = []
    config = config.model_copy(update={"model": "", "rules": [], "recording": False})
    for seed in seeds:
        for strategy in ("random", "static", "adaptive"):
            for variant, inventory in (("seeded", BUGS), ("reference", frozenset())):
                if (directory / "stop").exists() or deadline is not None and monotonic() >= deadline:
                    return cases
                with fixture(inventory) as (url, state):
                    trial = config.model_copy(update={"url": url})
                    trial_store = Journal(store.store, "benchmark", f"{seed}/{strategy}/{variant}") if isinstance(store, Journal) else store
                    summary = await Engine(chromium, trial, trial_store, run, directory, state,
                                           strategy=strategy, seed=seed, benchmark=True, deadline=deadline).execute()
                detected = set(summary["confirmed"])
                positives = detected & expected if variant == "seeded" else set()
                false = detected - positives
                row = {**summary, "strategy": strategy, "seed": seed, "variant": variant,
                       "true_positives": len(positives), "false_positives": len(false),
                       "detection_rate": len(positives) / len(expected) if variant == "seeded" else None,
                       "false_positive_rate": len(false) / summary["tests"] if variant == "reference" and summary["tests"] else None}
                cases.append(row)
                store.add(run, "benchmark", **row)
    return cases


async def start_chromium(stack, config):
    # route.fetch runs in the Playwright Node driver. Use the Windows
    # trust store as well as bundled roots, respecting operator overrides.
    if os.name == "nt":
        os.environ.setdefault("NODE_USE_SYSTEM_CA", "1")
    playwright = await stack.enter_async_context(async_playwright())
    # A short page timeout must not cap a cold Chromium launch at 2-3 seconds.
    # The mission monitor still cancels startup at the overall deadline.
    return await playwright.chromium.launch(headless=True, args=BROWSER_ARGS, timeout=max(15000, config.timeout_ms * 2))


def mission_status(reason, summary=None):
    terminal = {"approval_revoked": "stopped", "entry_failed": "error", "entry_restricted": "inconclusive",
                "mission_timeout": "timed_out", "stopped": "stopped"}
    if reason in terminal:
        return terminal[reason]
    if (summary and summary.get("testing_mode") == "functional" and summary.get("checks_conclusive") == 0
            and not summary["failed"]):
        return "inconclusive"
    if summary and summary["tests"] == summary["inconclusive"]:
        return "inconclusive"
    if reason in {"scenario_budget", "request_budget"} or summary and summary.get("unresolved_visits"):
        return "partial"
    return "complete"


async def run_worker(database, directory, run):
    store = Store(database)
    # Keep the WAL open between short event transactions. Closing the last
    # connection after every event forces a checkpoint on the worker loop.
    with store.connection():
        await execute_run(store, directory, run)


async def execute_run(store, directory, run):
    result = None
    unified_status = None
    row = next(item for item in store.runs() if item["id"] == run)
    options = row["config"]
    directory.mkdir(parents=True, exist_ok=True)
    try:
        config = Config.model_validate(options, context={"staging_grants": store.staging_grants()})
        if os.getenv("TESTPILOT_CLOUD") == "1":
            from .cloud import validate_target
            validate_target(config.url)
        if "capabilities" in options:
            schedule(config, options)
        lab = options.get("lab")
        if lab is not None and (not options.get("fixture") or options.get("benchmark")
                                or lab not in ("multi", "chaos") or lab == "chaos" and not config.faults):
            raise ValueError("Invalid isolated lab configuration.")
        if config.staging and (options.get("fixture") or options.get("benchmark")):
            raise ValueError("Staging permissions cannot be used for a fixture or benchmark.")
    except ValueError:
        store.status(run, "error")
        store.add(run, "message", role="Worker", text="Mission configuration or target approval is no longer valid.")
        write_reports(store, run, directory)
        raise
    store.status(run, "running")
    store.add(run, "message", role="Worker", text="Starting Chromium.")
    created = datetime.fromisoformat(row["created"])
    elapsed = (datetime.now(timezone.utc) - created).total_seconds()
    deadline = monotonic() + max(0, config.max_duration_s - elapsed)
    stack = AsyncExitStack()
    launch = asyncio.create_task(start_chromium(stack, config))
    monitor = asyncio.create_task(watch_mission(directory, deadline))
    chromium = None
    try:
        done, _ = await asyncio.wait({launch, monitor}, return_when=asyncio.FIRST_COMPLETED)
        if monitor in done:
            reason = monitor.result()
        else:
            chromium = launch.result()
            store.add(run, "message", role="Worker", text="Chromium is ready.")
            monitor.cancel()
            if "capabilities" in options:
                reason, unified_status = await orchestrate(chromium, config, options, store, run, directory,
                                                          deadline, benchmark, mission_status)
            elif options.get("benchmark"):
                await benchmark(chromium, config, store, run, directory, options["seeds"], deadline)
                reason = "mission_timeout" if monotonic() >= deadline else ""
            elif options.get("fixture"):
                with fixture(options["bugs"]) as (url, state):
                    local = config.model_copy(update={"url": url})
                    result = await Engine(chromium, local, store, run, directory, state, deadline=deadline, lab=lab).execute()
                reason = result["finish_reason"]
            else:
                result = await Engine(chromium, config, store, run, directory, deadline=deadline).execute()
                reason = result["finish_reason"]
        if (directory / "stop").exists():
            reason = "stopped"
        status = "stopped" if reason == "stopped" else unified_status or mission_status(reason, result)
        store.status(run, status)
        store.add(run, "finish", finish_reason=reason,
                  seconds=round((datetime.now(timezone.utc) - created).total_seconds(), 3))
    except Exception as error:
        store.status(run, "error")
        store.add(run, "message", role="Worker", text=f"{type(error).__name__}: {str(error)[:900]}")
        raise
    finally:
        monitor.cancel()
        launch.cancel()
        for task in (monitor, launch):
            with suppress(asyncio.CancelledError, Exception):
                await task
        if chromium is not None:
            with suppress(TimeoutError, BrowserError):
                async with asyncio.timeout(2):
                    await chromium.close()
        with suppress(TimeoutError, BrowserError):
            async with asyncio.timeout(2):
                await stack.aclose()
        write_reports(store, run, directory)
        store.add(run, "report_ready", files=["report.html", "report.json"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("database", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("run")
    args = parser.parse_args()
    asyncio.run(run_worker(args.database, args.directory, args.run))
