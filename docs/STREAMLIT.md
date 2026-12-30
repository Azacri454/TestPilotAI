# TestPilot AI on Streamlit

Use the repository root, branch `main`, entry point `app.py` and Python 3.11.
Community Cloud reads `requirements.txt` and `packages.txt`. The Linux worker uses system Chromium and FFmpeg.
For a local checkout install requirements, run `python -m playwright install chromium --only-shell` and start `streamlit run app.py`.
The bundled Windows distribution already includes a browser.

The default demo uses an internal Northstar server on a random port for each phase.
No external site or AI service is needed. Each browser session owns a temporary SQLite database,
captures and reports. Export results before refreshing or closing the tab.
Concurrent sessions consume separate worker and browser resources.
Set an access code before distributing a link if you need to limit use.

## Optional settings

Use Streamlit Secrets or server environment variables. Keep all values out of Git.
Environment variables take priority.

| Name | Purpose |
| --- | --- |
| TESTPILOT_ACCESS_CODE | Shared workspace code. Required to enable external testing or Ollama. |
| TESTPILOT_TARGET_URL | Single operator-approved HTTPS website, without credentials, query string or fragment. Only use a target whose contents may be viewed by all authorized operators. |
| TESTPILOT_STAGING_ORIGINS | Existing comma-separated list of approved exact origins. Enables custom functional checks for a configured target. Requires operator confirmation. |
| TESTPILOT_OLLAMA_URL | HTTPS endpoint including /api/generate, reachable from the cloud worker. |
| TESTPILOT_MODEL | Model already installed at the endpoint. Planning is opt-in. |
| TESTPILOT_WORKSPACE_URL | Optional HTTPS link to an independently secured NiceGUI deployment. |

The Streamlit app uses the same controller, mission scheduler, subprocess worker and reports.
The legacy NiceGUI app remains the interface for managing staging approvals, custom local workflows,
email notifications, persistent cross-session history and advanced settings. Keep the Windows launcher
for those features or host that workspace separately with access control and persistent storage.
The Streamlit link to NiceGUI does not transfer session data.
