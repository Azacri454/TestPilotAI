# TestPilot AI

**Tagline** · A self-hosted QA engineer for browser workflows, silent business defects, and recovery testing.

A checkout can display a success message while its discount or stock update is wrong. TestPilot AI pairs real Chromium observations with approved business invariants so teams can see those silent defects before shipping.

Give the workspace a testing mission. Its planner builds and reprioritizes scenarios as the browser discovers the application. Playwright runs the tests, and failures are independently replayed with screenshots, recordings, observed values and suggested corrections. The Northstar demo showcases independent users competing for one room, recovery after connection failures, and shorter reproduction sequences.

The stack uses Python, NiceGUI, Playwright, LangGraph and SQLite. Deterministic planning runs without an API key, and Ollama can add local model-assisted planning. An integrated benchmark compares adaptive, static and seeded random strategies under the same scenario budget on both defective and clean fixtures.
