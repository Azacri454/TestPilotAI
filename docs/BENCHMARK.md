# Benchmark protocol

A benchmark seed runs three strategies against both a defective fixture and a clean reference. Each of the six trials starts from an isolated instance and uses the same maximum scenario and request counts. The planner never receives the defect inventory. Screenshots, videos and action reduction are disabled during timed trials. Initial discovery and independent replay count toward elapsed time and browser actions.

- **Detected defects** counts unique independently confirmed, seeded findings.
- **Detection rate** divides those findings by the seven independently observable seeded defect types.
- **Reference false-positive rate** divides confirmed findings by executed scenarios on the clean fixture.
- **Coverage** is visited document URLs divided by URLs discovered in the trial, including pages reached during scripted actions. It is conditional on what each strategy discovers.
- **Replay success** is the share of attempted confirmations that reproduce the same failed assertion. Empty values indicate zero replay attempts.
- **Time and actions** include discovery, execution and verification, with timing subject to host variance.

Compare strategy ordering on a fixed configuration and seed. Run more seeds before drawing comparative conclusions. TestPilot's benchmark has intentionally small synthetic workflows.
