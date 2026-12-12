# Progress

## 2026-12-12 — Windows implementation and validation

- Built the Northstar commerce and reservation fixture, scoped Playwright engine, NiceGUI workspace, persistent journal, and HTML/JSON reporting. Main files are `testpilot/demo.py`, `browser.py`, `execution.py`, `store.py`, `worker.py` and `ui.py`.
- Added LangGraph scenario selection, Ollama ranking, approved invariants, independent browser contexts, recovery experiments and bounded reproduction reduction. Planner and orchestration live in `testpilot/planner.py` and `engine.py`.
- Installed dependencies and Playwright Chromium/FFmpeg in the workspace on Windows using Python 3.13. NiceGUI started on port 8080 with the fixture on 8081.
- An initial Chromium UI run executed 14 scenarios, with 7 passed, 7 confirmed functional failures and no inconclusive observations. HTML, JSON and WebM were emitted. A subsequent log check found a Site Map layout dependency, replaced with a dependency-free layout. Browser and UI regression checks were expanded to cover the fixes.
- The first 12 measured benchmark trials used seeds 7 and 19 and eight scenarios per trial. Random detected 2 and 4 defects, static detected 7 and 7, and adaptive detected 6 and 6. All six clean trials returned zero confirmed findings. Coverage tracking was then expanded to include browser-driven workflow navigation.
- The first complete suite found a timeout recovery navigation race and benchmark IDs that contained transient local ports. Both were corrected. No local Ollama executable was found. Deterministic operation is independent of Ollama.
- Next task in progress is to verify the corrections end to end, rerun the benchmark with expanded coverage metrics, and record the validated Git checkpoint.
