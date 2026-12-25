# User guide

## Hackathon demo

After Windows setup, run `python hackathon.py` and open http://127.0.0.1:8095/.
Choose **New mission** and **Run Hackathon Demo**. This starts all seven capabilities
on isolated Northstar instances with seeded defects. It ignores the website field
and saved mission settings. No administrator key is required. A skipped check
can leave coverage partial. Open **Reports** for the PDF and available evidence.
The presentation history is stored separately in `.testpilot/hackathon`.

## Website missions

1. Open **Agent Workspace**. Enter one HTTP or HTTPS URL or select **Use an isolated Northstar demo fixture**. Automatic Testing starts with passive inspection and site mapping. Choose Safe Interactive Exploration or Functional Testing in Testing mode, then confirm the matching permission. Safe Interactive Exploration remains independently selectable on approved staging origins. Functional Testing appears only for eligible targets. Editing the URL resets the mode to Passive Inspection. Custom Testing offers individual choices and Select All Available. Selecting capabilities never checks the permission boxes. The mission requires permission for the displayed origin, and active modes require a separate confirmation. Changing the origin or launching resets approval.
2. Use the defaults or expand **Advanced settings** to change the global scenario, request and time limits. Leave the mission and business requirements blank for automatic discovery. For automatic website testing, review the exact origin and mission plan, then click **Authorize and start**. This authorizes one mission only. Custom Testing and the demo use **Start mission**. Follow each capability in Mission progress. Pause waits for the next planning step. Stop applies to the entire mission.
3. In **Bug Center**, expand a finding to inspect expected and observed values, replay status, reproduction actions and captured evidence. Suggested causes are hypotheses.
4. For the isolated demo, select **Multi-User Testing** to set the session count and **Chaos Testing** to choose fault types in Agent Workspace. Use **Multi-User Lab** and **Chaos Lab** for the selected session results. The reference switch applies to the demo phases. Benchmark always compares both variants.
5. Use **Site Map** to inspect visited, unvisited and affected locations. Use **Reports** to download the local HTML/JSON export and evidence.
6. Under **Settings**, configure the optional local model, limits, risk weights and invariant rules. Website inspection stays on the approved scheme, hostname and port. The agent inventories forms without submitting them. Transaction, concurrency and fault scenarios run in the isolated fixture.
7. Select **Benchmark** in Agent Workspace to configure comma-separated integer seeds and scenarios per trial. View trial metrics in **Benchmark**. Use the same Session selector across all sidebar pages.

## Automatic testing on another isolated application

An administrator can approve a disposable loopback application for concurrent document reads and recovery checks. Verify isolation and that GET requests are safe before configuring it. In the same PowerShell that will launch TestPilot, set the exact origin of the test app. For example, for an authorized app running on port 9000, use the following commands after stopping the existing UI server.

```powershell
$env:TESTPILOT_ISOLATED_ORIGINS = 'http://127.0.0.1:9000'
.\.venv\Scripts\python.exe -m testpilot.ui
```

Comma-separated exact origins using 127.0.0.1 or [::1] are supported. Paths, wildcards, localhost aliases and public origins do not grant lab access. Restart with the updated variable to change the deployment policy. The operator must ensure the application is isolated. An IP address alone cannot establish this.

Enter the URL once, keep Automatic Testing, authorize the isolated checks and click **Authorize and start**. The browser opens independent sessions and checks HTTP availability. It then simulates offline, latency, timeout and HTTP 503 locally and checks the reload status after each condition. The application server is never reconfigured. These probes do not demonstrate transaction consistency, automatic retries or session recovery. Northstar retains the explicit booking and session contracts. Select the isolated demo in Automatic for all seven capabilities and a demonstration budget of 50 scenarios, 500 requests and 500 seconds.

## Combined missions

- Passive Inspection, Site Mapping, Safe Interactive Exploration and Functional Testing share discovery. One visit can appear in multiple capability rows. The parent counts every execution once. Site Mapping alone performs read-only discovery. Choosing an active capability does not grant permission.
- A staging approval never unlocks concurrency, chaos or benchmarking. Northstar uses fresh instances. Benchmark requires the demo. Other isolated lab targets require separate administrator configuration and mission consent as described below. For a normal website, authorize the exact origin. If Functional Testing is unavailable, review the staging registration prompt under the capability list.
- Allow five scenarios for demo business contracts, two for concurrent reservations, one plus the selected fault count for resilience and six times the trial size per benchmark seed. Shared exploration gets the remaining budget. Reserve at least ten requests per stage and trial. Larger budgets may be necessary for evidence replays. All stages share the deadline.
- For an all-capability demonstration, select the isolated fixture, check all seven boxes, choose two users, all five faults, seed 7 and two scenarios per trial. Use 50 scenarios, 500 requests and 500 seconds. A capability with no eligible checks can remain inconclusive. A partial mission retains the results of completed stages.
- The parent report includes phase and trial identifiers. Benchmark trials contribute to resource and execution counts. Their seeded findings remain separate from the mission bug count. Inspect each trial in Benchmark or the report. The main coverage percentage describes the primary exploration graph.

Example approved rule:

```json
[{"name":"Visible stock is nonnegative","path":"/catalog","selector":"[data-metric='stock']","op":"ge","expected":0,"approved":true}]
```

Numeric selectors must resolve to finite numbers. An invalid selector or missing value yields an inconclusive result. Business requirements can also inform ranking and Ollama rule suggestions.

## Website audits

Set the scenario and request budgets directly in Agent Workspace. Chromium records same-origin responses, checks whether visible images completed and decoded, and checks for uncaught JavaScript errors and missing accessible names or alternatives. Findings include their failed expectation and evidence. A fresh browser replays each affected page before confirmation. Browser policy blocks and unattempted images are excluded.

For deliberate examples, enter exact affected paths in **Expected error paths**, or instrument a QA fixture with `X-TestPilot-Expected: true`, `<meta name="testpilot-expected" content="javascript">`, or `data-qa-expected="image"`. Supported DOM categories include image, resource, javascript and accessibility. HTTP authentication and rate limits appear as restricted observations. Each document redirect is validated against the selected origin and read-only policy. Cross-origin redirects are blocked.

## Testing modes and coverage

- **Passive Inspection** remains available for approved external origins. It checks documents, resources, accessibility and safe URLs while inventorying controls. It records an observed screen state without activating its controls.
- **Safe Interactive Exploration** requires permission for the exact origin and authorization for interactions in Agent Workspace. External interactions run offline. The agent uses accessible names, roles, landmarks and ARIA state to plan eligible menus, tabs, dropdowns and dialogs.
- **Functional Testing** adds generated native field validation and mobile document overflow checks. For external staging, an administrator must [register the origin in Settings](../README.md#authorized-staging-checks) and the tester must separately approve offline checks for the displayed origin. Custom workflow contracts are available only for isolated loopback apps.

For staging, TestPilot restores the page in a fresh browser context and switches it offline before field validation, control replay or viewport checks. It checks native valueMissing and typeMismatch flags against invalid samples without submitting forms. Sensitive fields, prefilled values and form buttons are excluded. Checks that attempt a request are skipped. Resource failures induced by offline controls do not become page defects. A confirmed finding requires a second observation in a new context. Read the specific expected and actual observations and the replay steps in **Bug Center**.

Each registration is scoped to the exact scheme, host and port. An administrator can list, register and revoke origins under **Settings > Authorized Testing Environments** with a locally provisioned key. The changes persist in SQLite. Agent Workspace refreshes eligibility automatically. Removing an origin also masks its legacy environment entry. An old mission cannot resume with a new registration. An empty allowlist disables external functional checks. Passive and interactive modes retain their own scope policies. The operator is responsible for designating a test deployment with safe read semantics. TestPilot cannot infer whether an arbitrary GET endpoint performs a business write.

A state combines the current route with visible content and control semantics. The report keeps its observed errors, transitions and the status of controls in that state. Each branch restores its recorded path in a fresh context. The workspace reports visited pages, checked navigation destinations, observed states, interactions, and functional checks separately. Skipped controls did not qualify under the selected mode. Inaccessible controls could not be located, restored, or verified. Untested controls remained when the mission ended. These totals describe observed states and destinations.

## Functional checks on isolated staging

Host a disposable application on a literal `127.0.0.1` or `[::1]` origin and explicitly authorize both the origin and functional mode. Use an opt-in marker on each approved button, for example `<button type="button" data-testpilot-safe id="preview">Preview</button>`. Provide a JSON list of workflows.

```json
[{"name":"Review a preview","path":"/preview","required_field":"#name","button":"#preview","follow_up":["#review"],"outcome":"#result","expected_text":"Reviewed"}]
```

The required-field check is optional and expects an initially empty native form control. On isolated loopback only, an approved contract can add `fictional_fields` such as `[{"selector":"#email","sample":"email"},{"selector":"#password","sample":"password"}]` for a client-side test sign-in. Samples come from fixed fictional presets. The agent activates only the contract's opt-in non-submit buttons. Browser interactions stay on the same origin. The request cap and the network guard's read-only HTTP methods apply throughout each workflow. Each workflow starts in a fresh browser context. The Northstar fixture also retains its dedicated transactional, multi-user and recovery labs.

**Quick Scan**, **Smart Scan**, and **Deep Testing** set progressively larger scenario, request, and time budgets. The fields can be overridden before launch. A read-only mission follows same-origin anchors and explicit route destinations on rendered buttons and link controls. For example, a button with `data-route="/dashboard"` can expose a destination without triggering its click handler. SPA hash routes such as `#/dashboard` remain distinct. Opaque buttons are listed in the inventory. The mission reports why it finished, including when there are no more discovered routes. Stop cancels active work and preserves the evidence already recorded.

Enter an installed model name in **Ollama model** to have the local model score available scenarios and propose a next check based on observed findings. The decision log records the recommendation. The deterministic policy still bounds ranking, and browser evidence determines confirmation.

## Demonstrating generic bug detection

Start the two independent workshop sites in a second PowerShell from the repository root.

```powershell
.\.venv\Scripts\python.exe -m testpilot.showcase
```

In Agent Workspace leave Northstar unchecked. Enter http://127.0.0.1:18100/ in Automatic Testing, authorize safe interactions and functional checks, then click **Authorize and start**. Run the mission and open Bug Center. Repeat on http://127.0.0.1:18101/ with the same permissions. The first workshop deliberately has an impossible group-size range, a label with no associated date field and a toggle whose aria-pressed state never switches. The second is the reference. These local fixtures are served separately from TestPilot and have no access to the planner. The engine uses normal URL inspection. The first two conditions are detectable without a click. The toggle requires an authorized interaction. The service binds only to loopback and stops with Ctrl+C.

A zero-finding report is meaningful only for the behavior exercised. Check the number of conclusive actions and skipped controls. A visible consent dialog may limit discovery. TestPilot does not make that choice on the user's behalf.

### Download a mission report

Select a finished mission and open Reports. Choose **PDF report** for a written record of the scope, visited pages, scenario outcomes, expected and observed behavior, findings and execution logs. Chromium prints the stored observations offline. Exporting does not rerun the tests.

When a recording can be matched to a finding, **Report + bug evidence (ZIP)** includes one PDF and the named WebM clips. Extract the archive and open the filename printed under each finding. A replay is preferred for confirmed findings. Multiple findings can share a clip. A clip records the scenario and may need browser logs or the written measurements to explain the failure. Unrelated recordings and screenshots stay outside the ZIP.

### Read concurrent and recovery results

Select the parent session in Multi-User Lab or Chaos Lab. Counts exclude setup visits and independent replays. A failed test is a separate measure from a confirmed bug. Expand Technical logs to see the raw attempt or All lab events to include replay traffic. Timeline timestamps are UTC journal times, not server transaction times. Submission alone does not prove acceptance. Only the measured rule or HTTP observation supports the comparison. Impact is a possible consequence, not a measured loss.

Open finding in Bug Center brings the matching finding to the top and expands it. In Site Map, reviewed pages may still have skipped checks. Benchmark compares seeded detections across matching seeds and uses reference false positives to resolve equal detection counts. Trial detections may include the same defect across seeds.

### Multi-User on an external staging application

1. Obtain explicit permission for concurrent reads on a disposable test deployment. Confirm that page loads and GET/HEAD routes are safe. Do not register public services or production systems for this test.
2. In Settings, open **Authorized Testing Environments**. Register the exact staging origin if needed. In the same section select or re-enter the origin, enter the administrator key, confirm scope, and click **Allow concurrent reads**. Check the badge. Normal staging registration alone does not grant concurrency.
3. In Agent Workspace, leave Northstar unchecked, enter the test page URL, and confirm permission to inspect it. In Custom Testing select **Multi-User Testing** and confirm concurrent read-only access for this mission. In Automatic Testing the same confirmation adds Multi-User to the plan. Use 2 to 5 sessions. Functional checks require their own consent.
4. Start Mission. Multi-User Lab shows each independent browser session and document response. Requests are rate-limited to at most four per second across this phase, including assets. A setup visit precedes the concurrent attempt. Failed checks can generate an independent replay within the mission budget. A successful load does not test authenticated transactions, writes or business rules.
5. Select **Disable concurrent reads** to retain ordinary staging approval, or **Remove origin** to revoke staging entirely. Either action invalidates the old grant. New missions require fresh consent. External Chaos and Benchmark remain unavailable.

### Request Authorization and Admin Dashboard

In Agent Workspace enter the authorized staging URL. Expand **Request additional access**, select the requested scope and confirm permission to request testing. Choose **Request Authorization**. The page shows the decision while you keep it open. The queue survives a restart. A request never launches a mission. Multi-User permission includes the base offline functional scope. Approved origins are shared by all workspace users until revoked in Settings. The request does not establish ownership. The reviewer must verify that independently.

In Settings open **Admin Dashboard**, or visit /admin on the same server. The operator uses the existing administrator key once per ten-minute unlocked session. A new operator can provision it once in PowerShell in the project directory. Set TESTPILOT_DATA to match the running instance first. For the local 8091 validation profile use the following commands.

```powershell
$env:TESTPILOT_DATA = Join-Path $PWD '.testpilot/workspace-validation'
.\.venv\Scripts\python.exe -m testpilot.admin
```

Keep the key private. A reviewer can reject immediately. To approve, verify the exact origin and scope and tick the confirmation. No mission consent is inferred. The inbox refreshes every three seconds. Rejection leaves access unchanged. Revoking access invalidates pending requests for that origin.

### Private phone access

Keep the main workspace bound to loopback. Run the separate review service on a private or VPN address of the same host with the same TESTPILOT_DATA. Supply a PEM certificate trusted by the phone for the chosen address or DNS name, and its private key stored outside the project. Example values below must be replaced with the actual private address and certificate files.

```powershell
.\.venv\Scripts\python.exe -m testpilot.mobile --host 192.168.1.20 --cert C:\certs\admin.pem --key C:\certs\admin-key.pem
```

From the trusted network open https://192.168.1.20:8443/admin or the matching certificate hostname. Keep the service running and restrict firewall access to trusted devices. Do not publish the port or dismiss TLS warnings. For access away from home, use a private VPN. The phone must be able to reach that address.

### Optional email alerts

By default only the inbox receives requests. To opt into email, configure TESTPILOT_EMAIL_ALERTS=1, TESTPILOT_SMTP_HOST, TESTPILOT_SMTP_USER (sender email), TESTPILOT_SMTP_PASSWORD and TESTPILOT_ADMIN_EMAIL in the workspace process environment before startup. Use an app password from a secure secret store. SMTP uses TLS on port 465. No key or authorization links are emailed. If delivery fails, the request stays in the inbox.

### When an unfamiliar website has limited coverage

Start with the exact final URL you are authorized to inspect. If the server redirects to another origin, the result identifies the destination origin without opening it. Confirm its scope separately. Passive Inspection inventories navigation and document issues. For permitted display controls, also confirm Safe Interactive Exploration.

On large pages the engine samples up to 600 candidate links and keeps up to 45 eligible distinct URLs per inventory. Buttons and fields have priority over ordinary navigation anchors in the interaction snapshot. These are bounds, so a report does not imply all routes were covered. A main region still marked busy at the render limit gives an inconclusive observation. The engine can still collect safe navigation links without activating unfinished controls. Content behind authentication, consent, third-party resources, or interactions requiring business data may remain unavailable.

### What Automatic Testing can verify without clicking

Each eligible rendered page gets read-only document checks. TestPilot checks visible native controls with explicit form associations, duplicate IDs referenced by labels or controls, and simple in-page links in static documents. Scripted fragments and hash routes are excluded from the missing-anchor check. A confirmed finding requires an independent replay. Document checks in Agent Workspace, Test Cases and Reports count observations, which can repeat across states. These counts do not indicate completed transactions or separate scenarios.

### Quick start from a domain

Paste a domain or URL in Website URL. A bare domain defaults to HTTPS, including any specified port and path. Review the displayed origin, click **Authorize and start** to confirm permission and begin. No administrator key is needed to run the default checks. Existing staging approvals are recognized automatically. Extra permissions can be requested separately. Advanced settings are optional. An explicit HTTP address stays HTTP. TestPilot never retries an invalid HTTPS certificate over HTTP. Connection details retains the underlying certificate error when verification fails.

In Safe Interactive Exploration, eligible standalone dropdowns can receive a focus-only check in an offline browser context. A pass means the control received focus and kept its selection during observation. No option is chosen. This does not verify option behavior or imply an application state transition.

### Continuing after a blocked check

Safe Interactive Exploration and Functional Testing reserve planning space for checks even when the page contains many links. After a skipped interaction, the adaptive planner prefers a different eligible type of check for the next two selections when available. Skipped attempts still consume budget. A blocked entry page with no usable content, expired permission or exhausted budget can still end the mission.

In Automatic Testing, choosing Functional Testing on a staging origin already approved for concurrent reads includes Multi-User Testing. One mission checkbox explicitly covers both. The default is two independent read-only sessions. Use Custom Testing to omit Multi-User. Pending or revoked concurrency access does not enable this capability.
