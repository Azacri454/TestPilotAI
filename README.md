# TestPilot AI

TestPilot AI is a Python QA workspace for GenHacks 2026. It explores a website in Chromium, discovers scenarios from links and approved business rules, and updates the testing plan as evidence arrives. The Northstar demo includes fictional commerce and reservation workflows with selectable defects and a reference mode.

## Streamlit Community Cloud

Run `streamlit run app.py` from the repository root. See the [deployment guide](docs/STREAMLIT.md) for configuration, session storage and feature coverage.

## Run on Windows

Open PowerShell in the repository. Use Python 3.11 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $PWD '.browsers'
.\.venv\Scripts\python.exe -m playwright install chromium --only-shell
.\.venv\Scripts\python.exe -m testpilot.ui
```

Open http://127.0.0.1:8080. Enter a URL in **Agent Workspace**, keep Automatic Testing or choose capabilities with Custom Testing, review the checks and select **Authorize and start** for automatic website testing. Custom Testing and the isolated fixture use **Start mission**. See the [combined mission guide](docs/USER_GUIDE.md#combined-missions) for budgets, isolation and results. Leave the mission and business requirements blank for automatic discovery. The interactive fixture runs at http://127.0.0.1:8081. Select **Use an isolated Northstar demo fixture** to test a fresh instance of that fixture. In **Settings**, leave the model blank for deterministic planning. For local AI planning, start Ollama on port 11434 and enter an installed model name. TestPilot displays when it falls back to deterministic planning.

Start a separate reference fixture with `python -m testpilot.demo --port 8082 --bugs ""`. The fictional account is `guest@test.invalid`. The built-in fixture never asks for payment data.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Set `TESTPILOT_PORT`, `TESTPILOT_DEMO_PORT` or `TESTPILOT_DATA` before launch to override the local configuration. SQLite, browser captures, video and exports live under `.testpilot` by default.

## Windows network access

Launch the UI from a PowerShell session already authorized for the target network. Workers inherit the permissions of the server process. Opening a different browser tab cannot change those permissions. A diagnostic containing `connect EACCES` means the operating environment refused the connection before HTTP. Use an approved execution environment and keep TLS verification and the origin checks enabled.

If the demo port is busy, choose an unused local port before starting the server.

~~~powershell
$env:TESTPILOT_DEMO_PORT = "18081"
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $PWD '.browsers'
.\.venv\Scripts\python.exe -m testpilot.ui
~~~

An attempt counts against the request budget even when the server never receives it. A partial run reached a budget with work outstanding or could not inspect a discovered route. An inconclusive run lacked sufficient evidence, for example when the entry required authentication. The percentage for a partial run measures the scenario budget consumed.

## Authorized staging checks

Passive Inspection stays selected by default. The local operator provisions a staging administrator key once. Run this command in the project folder using the same TESTPILOT_DATA directory as the running server. The server can stay open.

```powershell
.\.venv\Scripts\python.exe -m testpilot.admin
```

Keep the displayed key private. The command stores only its digest in the local SQLite database. The local operator can invalidate a lost key and issue a replacement with `python -m testpilot.admin --rotate` from the same environment. Anyone with write access to the application database is trusted as a local operator. Protect that directory and keep the UI bound to loopback.

1. In **Agent Workspace**, enter the target URL. Open **Request additional access** to request staging checks. An administrator can review requests in **Settings > Admin Dashboard** or register the environment directly in **Settings > Authorized Testing Environments**. For direct registration, E