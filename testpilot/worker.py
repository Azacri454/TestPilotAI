"""Process entry point. Windows Playwright gets its own subprocess-capable event loop."""

import argparse
import asyncio
from pathlib import Path

from playwright.async_api import async_playwright

from .demo import BUGS, fixture
from .engine import Engine
from .model import Config
from .report import write_reports
from .store import Store

BROWSER_ARGS = ["--disable-background-networking", "--disable-sync", "--disable-features=DnsOverHttps"]


async def benchmark(chromium, config, store, run, directory, seeds):
    expected = set(BUGS) - {"cart", "session"} | {"offline", "session_expiry"}
    cases = []
    config = config.model_copy(update={"model": "", "rules": [], "recording": False})
    for seed in seeds:
        for strategy in ("random", "static", "adaptive"):
            for variant, inventory in (("seeded", BUGS), ("reference", frozenset())):
                if (directory / "stop").exists():
                    return cases
                with fixture(inventory) as (url, state):
                    trial = config.model_copy(update={"url": url})
                    summary = await Engine(chromium, trial, store, run, directory, state,
                                           strategy=strategy, seed=seed, benchmark=True).execute()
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


async def run_worker(database, directory, run):
    store = Store(database)
    row = next(item for item in store.runs() if item["id"] == run)
    options = row["config"]
    config = Config.model_validate(options)
    directory.mkdir(parents=True, exist_ok=True)
    store.status(run, "running")
    try:
        async with async_playwright() as playwright:
            chromium = await playwright.chromium.launch(headless=True, args=BROWSER_ARGS)
            try:
                if options.get("benchmark"):
                    await benchmark(chromium, config, store, run, directory, options["seeds"])
                elif options.get("fixture"):
                    with fixture(options["bugs"]) as (url, state):
                        local = config.model_copy(update={"url": url})
                        await Engine(chromium, local, store, run, directory, state).execute()
                else:
                    await Engine(chromium, config, store, run, directory).execute()
            finally:
                await chromium.close()
        store.status(run, "stopped" if (directory / "stop").exists() else "complete")
    except Exception as error:
        store.status(run, "error")
        store.add(run, "message", role="Worker", text=f"{type(error).__name__}: {str(error)[:900]}")
        raise
    finally:
        write_reports(store, run, directory)
        store.add(run, "report_ready", files=["report.html", "report.json"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("database", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("run")
    args = parser.parse_args()
    asyncio.run(run_worker(args.database, args.directory, args.run))
