# Architecture

NiceGUI renders the local workspace over FastAPI. The controller launches each test run in an independent Python process so Playwright can use the Windows subprocess-capable asyncio event loop. The UI polls a SQLite WAL journal for new events. The Chromium process and contexts close when a run finishes.

| Responsibility | Implementation |
| --- | --- |
| Orchestration | LangGraph routes plan → act → observe → verify → plan until the budget, stop flag or pending queue ends the run. |
| Planning | The planner creates scenarios from discovered links and approved rules, ranks typed actions, and optionally accepts Ollama scores. |
| Exploration | The browser records links and form controls. NetworkX tracks directed edges and visited locations. |
| Execution | Playwright runs bounded browser actions and captures responses, logs, screenshots and recordings. |
| Multi-user | Independent contexts synchronize on a barrier and submit fictional reservations together. |
| Chaos | Offline, slow response, timeout, 503 and session expiry are applied to isolated demo workflows. |
| Invariants | Pydantic rules define a path, numeric selector, operator, threshold and approval flag. |
| Analysis | The verifier replays failures in a fresh context, deduplicates signatures and minimizes resettable fixture sequences. |
| Reporting | The journal produces HTML and JSON exports with references to local evidence. |
| Evaluation | The benchmark creates fresh seeded and reference fixtures and applies independent strategy budgets. |

The AI interface accepts only numeric rankings for typed scenarios and proposed DOM rules. Rule suggestions require human approval. The worker does not execute model-generated code or selectors as shell commands. Generic discovery submits no forms, skips extracted query links and blocks cross-origin subrequests, redirects and WebSockets. The built-in workflows use a separately instantiated in-process fixture and known actions.

The database stores session configuration, decisions, observations, graphs, evidence metadata, benchmark rows and settings. Run controls are files scoped to a worker's evidence directory. The workspace binds to loopback and assumes a trusted local OS user.
