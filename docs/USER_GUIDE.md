# User guide

1. Open **Agent Workspace**. Keep the isolated demo selected, describe what matters, and start a mission.
2. Inspect the agent activity, testing plan and latest screenshot. Use **Test Cases** for decisions and browser logs. Pause or stop is applied when the engine reaches its next planning step.
3. In **Bug Center**, expand a finding to inspect expected and observed values, replay status, reproduction actions and captured evidence. Suggested causes are hypotheses.
4. Use **Multi-User Lab** to set the browser context count or **Chaos Lab** to choose fault types. Switch on the reference fixture to compare clean behavior.
5. Use **Site Map** to inspect visited, unvisited and affected locations. Use **Reports** to download the local HTML/JSON export and evidence.
6. Under **Settings**, configure the optional local model, limits, risk weights, approved external origin and invariant rules. Return to the workspace and clear the fixture checkbox to inspect a website URL.
7. In **Benchmark**, enter one or more comma-separated integer seeds and a scenario budget. Download detailed trial metrics in JSON.

Example approved rule:

```json
[{"name":"Visible stock is nonnegative","path":"/catalog","selector":"[data-metric='stock']","op":"ge","expected":0,"approved":true}]
```

Numeric selectors must resolve to finite numbers. An invalid selector or missing value yields an inconclusive result. Business requirements can also inform ranking and Ollama rule suggestions.
