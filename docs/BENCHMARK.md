# Benchmark protocol

A benchmark seed runs three strategies against both a defective fixture and a clean reference. Each of the six trials starts from an isolated instance and uses the same maximum scenario and request counts. The planner never receives the defect inventory. Screenshots, videos and action reduction are disabled during timed trials. Initial discovery and independent replay count toward elapsed time and browser actions.

- **Detected defects** counts unique independently confirmed, seeded findings.
- **Detection rate** divides those findings by the seven independently observable seeded defect types.
- **Reference false-positive rate** divides confirmed findings by executed scenarios on the clean fixture.
- **Coverage** is visited document URLs divided by URLs discovered in the trial, including pages reached during scripted actions. It is conditional on what each strategy discovers.
- **Replay success** is the share of attempted confirmations that reproduce the same failed assertion. Empty values indicate zero replay attempts.
- **Time and actions** include discovery, execution and verification, with timing subject to host variance.

Compare strategy ordering on a fixed configuration and seed. Run more seeds before drawing comparative conclusions. TestPilot's benchmark has intentionally small synthetic workflows.


## Measured Windows run

The command `python -m testpilot.cli --seeds 7 19 --budget 8` completed twelve Chromium trials, each with eight primary scenarios. Trial data and action logs are stored in the workspace's `.testpilot/evidence/3921837eb137491ca1d9fcf39d52085f/report.json`.

| Strategy | Seed 7, defects | Seed 19, defects | Detection rate | Mean seeded coverage | Mean seeded actions | Mean seeded time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Random | 2/7 | 4/7 | 42.9% | 92.9% | 36 | 11.13 s |
| Static | 7/7 | 7/7 | 100% | 85.7% | 63 | 21.61 s |
| Adaptive | 6/7 | 6/7 | 85.7% | 71.4% | 56 | 14.25 s |

The six clean reference trials produced zero confirmed findings across 48 primary scenarios. Every seeded finding reproduced on its independent replay. Static risk ordering found the most seeded defects under this budget. Adaptive ordering found more than random, while additional exploration displaced the session recovery check that static selected. The fixture advertises its available workflows early, which can favor the fixed risk baseline. Timings are descriptive because trials shared a workstation with development and verification tasks.

The sample covers one fictional application and two seeds. It does not establish optimal weights or general performance on other sites.
