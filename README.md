# TestPilot AI

TestPilot AI is a Python QA workspace for GenHacks 2026. It explores a website in Chromium, discovers scenarios from links and approved business rules, and updates the testing plan as evidence arrives. The Northstar demo includes fictional commerce and reservation workflows with selectable defects and a reference mode.

## Run on Windows

For a Linux deployment of the full operator workspace, see [Docker deployment](docs/DEPLOYMENT.md).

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
## Protected jury demonstration on Windows

Keep the operator UI (8080), the interactive fixture (8081) and Ollama (11434) private. Never tunnel the operator UI. The jury server runs the same Python NiceGUI dashboard and ten sections as the operator UI, with a separate journal for each launch. Settings are read-only. Only the operator UI accepts external URLs and manages approvals. Public missions and labs run on isolated Northstar fixtures.

After the Windows environment setup above, install missing programs only. Use [Ollama for Windows](https://docs.ollama.com/windows) and [Cloudflare Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/).

~~~powershell
winget install --source winget --id Ollama.Ollama --exact
winget install --source winget --id Cloudflare.cloudflared --exact
# Reopen PowerShell after installation
ollama --version
cloudflared --version
ollama list
ollama pull qwen2.5:1.5b
.\start_demo.ps1
~~~

If the Ollama desktop service is stopped, the launcher starts it on IPv4 loopback. The default model is qwen2.5:1.5b. Use -Model with another installed local tag and -Port with a free local application port. For the full operator UI set the model under Settings and optionally set TESTPILOT_OLLAMA_URL to http://127.0.0.1:11434/api/generate with a different local port. The jury launcher uses 11434. The planner ranks existing candidates and can propose numeric checks for human review. Site labels and model text are untrusted. Playwright executes application-defined scenarios. A suggested explanation is a hypothesis. The report records accepted plans, matching selections and fallbacks separately.

For a public demonstration, stop the local launcher with Ctrl+C first. Run the following in a dedicated PowerShell window and type PUBLIC when prompted after preflight.

~~~powershell
.\start_demo.ps1 -Public
~~~

The preflight runs an isolated mission and requires a real accepted Ollama plan, browser handshake, access checks, reports and a screenshot. Public mode repeats these checks through HTTPS before displaying the URL. Each check consumes one mission. The optional -ApprovedPublic switch is for an operator who has already explicitly approved publication. It skips the interactive prompt and prints no password. Retrieve the current shared jury password privately on the same Windows account with the following command, adjusting the port if needed.

~~~powershell
(Import-Clixml "$env:LOCALAPPDATA\TestPilotAI-18129.credential").GetNetworkCredential().Password
~~~

Share the password privately, separately from the URL. Open the URL, sign in and choose New mission from Dashboard. Run Hackathon Demo covers all seven capabilities. For a shorter run, use Custom Testing, select the capabilities and click Start mission. Open Reports for the selected session. Ollama assists exploration. Controlled lab and benchmark phases run deterministically. Download the HTML and PNG files into the same folder for offline evidence links. Partial means a budget or another stopping condition limited coverage. Check the JSON finish_reason. Never publish the local journal or tunnel logs.

One mission runs at a time with 30 seconds between starts and 12 starts per launcher. Each has up to 50 scenarios, 800 requests, 10 requests per second and 500 seconds. Benchmark allows up to two seeds and five scenarios per trial. Video recording, PDF, ZIP and worker logs stay private. Sessions last one hour. Login is limited globally to 8 attempts per minute. All jury members share the demonstration sessions for this launch. Restart to rotate the password. Keep the host awake. Quick Tunnel URLs change and service can be interrupted. Cloudflare limits Quick Tunnels to 200 in-flight requests and does not support SSE. NiceGUI uses WebSockets.

Wait for a mission to finish if you want to preserve its report. Press Ctrl+C in the launcher window to stop the tunnel then the jury process tree. For a background launch create the empty stop-demo file at the printed stop flag path. The launcher removes its encrypted credential on normal shutdown. Quit Ollama separately from its tray icon if desired. A separately started operator UI is unaffected.

### Direct public dashboard

Run in a dedicated PowerShell window with the environment installed as above.

~~~powershell
.\start_demo.ps1 -Public -Direct -Port 18131
~~~

Type PUBLIC when prompted. Direct mode opens the original Dashboard without a password. Anyone with the link can run isolated Northstar missions, control shared demo jobs and read shared demo results. Do not enter sensitive information. Automatic discovery is used for public runs. Admin, arbitrary website targets and the private operator journal stay off the tunnel. The session cookie is automatic and does not identify a user. Stop with Ctrl+C or create the printed stop flag. Do not proceed past browser security warnings.
