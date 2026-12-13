# User guide

1. Open **Agent Workspace**, enter an HTTP or HTTPS website URL, and confirm you have permission for the displayed origin. Approval applies to one mission and resets when you change origins or start the run. Select the isolated Northstar fixture to run the demo.
2. Leave the mission and business requirements blank for automatic discovery. Follow mission progress, the generated plan, agent activity, screenshots, detected bugs and discovered forms in the workspace. Use **Test Cases** for browser logs. Pause or stop takes effect at the next planning step.
3. In **Bug Center**, expand a finding to inspect expected and observed values, replay status, reproduction actions and captured evidence. Suggested causes are hypotheses.
4. Use **Multi-User Lab** to set the browser context count or **Chaos Lab** to choose fault types. Switch on the reference fixture to compare clean behavior.
5. Use **Site Map** to inspect visited, unvisited and affected locations. Use **Reports** to download the local HTML/JSON export and evidence.
6. Under **Settings**, configure the optional local model, limits, risk weights and invariant rules. Website inspection stays on the approved scheme, hostname and port. The agent inventories forms without submitting them. Transaction, concurrency and fault scenarios run in the isolated fixture.
7. In **Benchmark**, enter one or more comma-separated integer seeds and a scenario budget. Download detailed trial metrics in JSON.

Example approved rule:

```json
[{"name":"Visible stock is nonnegative","path":"/catalog","selector":"[data-metric='stock']","op":"ge","expected":0,"approved":true}]
```

Numeric selectors must resolve to finite numbers. An invalid selector or missing value yields an inconclusive result. Business requirements can also inform ranking and Ollama rule suggestions.

## Website audits

Set the scenario and request budgets directly in Agent Workspace. Chromium records same-origin responses, checks whether visible images completed and decoded, and checks for uncaught JavaScript errors and missing accessible names or alternatives. Findings include their failed expectation and evidence. A fresh browser replays each affected page before confirmation. Browser policy blocks and unattempted images are excluded.

For deliberate examples, enter exact affected paths in **Expected error paths**, or instrument a QA fixture with `X-TestPilot-Expected: true`, `<meta name="testpilot-expected" content="javascript">`, or `data-qa-expected="image"`. Supported DOM categories include image, resource, javascript and accessibility. HTTP authentication and rate limits appear as restricted observations. Redirects are recorded without following them.

## Testing modes and coverage

- **Passive Inspection** remains available for approved external origins. It checks documents, resources, accessibility and safe URLs while inventorying controls. It records an observed screen state without activating its controls.
- **Safe Interactive Exploration** requires approval for a disposable literal loopback origin and authorization for interactions in Agent Workspace. The agent uses accessible names, roles, landmarks and ARIA state to plan eligible menus, tabs, dropdowns and dialogs.
- **Functional Testing** adds generated native field validation and mobile document overflow checks. Existing numeric invariants and optional approved contracts support business and client-side sign-in workflows.

A state combines the current route with visible content and control semantics. The report keeps its observed errors, transitions and the status of controls in that state. Each branch restores its recorded path in a fresh context. The workspace reports visited pages, checked navigation destinations, observed states, interactions, and functional checks separately. Skipped controls did not qualify under the selected mode. Inaccessible controls could not be located, restored, or verified. Untested controls remained when the mission ended. These totals describe observed states and destinations.

## Functional checks on isolated staging

Host a disposable application on a literal `127.0.0.1` or `[::1]` origin and explicitly authorize both the origin and functional mode. Use an opt-in marker on each approved button, for example `<button type="button" data-testpilot-safe id="preview">Preview</button>`. Provide a JSON list of workflows.

```json
[{"name":"Review a preview","path":"/preview","required_field":"#name","button":"#preview","follow_up":["#review"],"outcome":"#result","expected_text":"Reviewed"}]
```

The required-field check is optional and expects an initially empty native form control. An approved contract can add `fictional_fields` such as `[{"selector":"#email","sample":"email"},{"selector":"#password","sample":"password"}]` for a client-side test sign-in. Samples come from fixed fictional presets. The agent activates only the contract's opt-in non-submit buttons. Browser interactions stay on the same origin. The request cap and the network guard's read-only HTTP methods apply throughout each workflow. Each workflow starts in a fresh browser context. The Northstar fixture also retains its dedicated transactional, multi-user and recovery labs.

**Quick Scan**, **Smart Scan**, and **Deep Testing** set progressively larger scenario, request, and time budgets. The fields can be overridden before launch. A read-only mission follows same-origin anchors and explicit route destinations on rendered buttons and link controls. For example, a button with `data-route="/dashboard"` can expose a destination without triggering its click handler. SPA hash routes such as `#/dashboard` remain distinct. Opaque buttons are listed in the inventory. The mission reports why it finished, including when there are no more discovered routes. Stop cancels active work and preserves the evidence already recorded.

Enter an installed model name in **Ollama model** to have the local model score available scenarios and propose a next check based on observed findings. The decision log records the recommendation. The deterministic policy still bounds ranking, and browser evidence determines confirmation.
