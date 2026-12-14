# TestPilot AI

TestPilot AI is a Python QA workspace for GenHacks 2026. It explores a website in Chromium, discovers scenarios from links and approved business rules, and updates the testing plan as evidence arrives. The Northstar demo includes fictional commerce and reservation workflows with selectable defects and a reference mode.

## Run on Windows

Open PowerShell in the repository. Use Python 3.11 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $PWD '.browsers'
.\.venv\Scripts\python.exe -m playwright install chromium --only-shell
.\.venv\Scripts\python.exe -m testpilot.ui
```

Open http://127.0.0.1:8080. Enter a URL in **Agent Workspace**, confirm permission for the displayed origin, and select **Start mission**. Leave the mission and business requirements blank for automatic discovery. The interactive fixture runs at http://127.0.0.1:8081. Select **Use an isolated Northstar demo fixture** to test a fresh instance of that fixture. In **Settings**, leave the model blank for deterministic planning. For local AI planning, start Ollama on port 11434 and enter an installed model name. TestPilot displays when it falls back to deterministic planning.

Start a separate reference fixture with `python -m testpilot.demo --port 8082 --bugs ""`. The fictional account is `guest@test.invalid`. The built-in fixture never asks for payment data.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Set `TESTPILOT_PORT`, `TESTPILOT_DEMO_PORT` or `TESTPILOT_DATA` before launch to override the local configuration. SQLite, browser captures, video and exports live under `.testpilot` by default.

## Scope

Passive website inspection supports exact-origin navigation, browser evidence and approved numeric invariants. In Agent Workspace, enter a website URL, select Safe Interactive Exploration and confirm both permissions for the displayed origin. The agent follows declared links and explores browser-local menus, tabs, dialogs and SPA routes. External control activation runs in a disposable browser context with network access blocked. Controls that need an additional request to open a state may be skipped. Functional Testing remains limited to explicitly authorized isolated loopback apps and adds native form, layout and optional workflow checks. Fixture workflows implement form interactions, concurrent users, network fault injection and test state reset. Pause takes effect between scenarios. Stop and the mission deadline can cancel an active scenario. Reports export HTML and JSON.

- [Architecture](ARCHITECTURE.md)
- [User guide](docs/USER_GUIDE.md)
- [Algorithm](docs/ALGORITHM.md)
- [Innovation](docs/INNOVATION.md)
- [Benchmark](docs/BENCHMARK.md)
- [Three-minute video script](docs/DEMO_SCRIPT.md)
- [Devpost description](docs/DEVPOST.md)
- [Progress and verification](PROGRESS.md)

Project status: In active development for GenHacks 2026.

