# Risk-based prioritization

Each candidate gets four component scores between 0 and 100.

| Component | Calculation |
| --- | --- |
| Business risk | Scenario prior or an optional Ollama estimate, plus eight points per matching mission or requirements term, capped at 100. |
| Bug history | Path-level observed failure signal. An observed failure adds 55 points, capped at 100. |
| Unexplored coverage | 100 divided by one plus the scenario attempts for its path during the run. |
| Estimated efficiency | 100 divided by one plus 0.22 times the scripted step count, plus 0.65 inside the denominator for multi-user and chaos scenarios. |

`priority = 0.4 × risk + 0.3 × history + 0.2 × coverage + 0.1 × efficiency`

Settings accept nonnegative weights that sum to one. The engine updates components after each observation and records the selected scenario, weighted score and component values. The first step discovers the entry page. Subsequent candidate sets change as the graph grows. A scenario key leaves the queue after one selection. Independent replay is separately budgeted by the verifier. The delta-debugging pass tries at most five reduced sequences on a reset fixture. A reduction must match both the failed rule and its observed value, so a missing precondition cannot be substituted for the original failure.

Random selection uses a seeded generator over available cases. The static baseline uses intrinsic business risk without mission or observation updates. Adaptive planning uses the weighted recomputation. Discovery still generates candidates for all strategies, so the experiment compares ordering policies under common instrumentation. The weights are experimental. The demo does not estimate generalization to unfamiliar websites or distinguish the contribution of each individual weight.


## Prior work

Coverage-based regression prioritization has ordered suites using total coverage, incremental coverage and estimates of fault detection. TestPilot applies a related idea to browser-discovered workflows, incorporating mission terms, path-level failure history and estimated action cost. [Rothermel et al., 2001](https://digitalcommons.unl.edu/csearticles/9/)

TestPilot's bounded reduction uses chunk removal and same-signature replay. The finite attempt budget means that a reported reduction may still contain removable actions. [Zeller and Hildebrandt, 2002](https://www.st.cs.uni-saarland.de/publications/files/zeller-tse-2002.pdf)


For a generic website, the coverage term also discounts sections already visited. The first URL path segment identifies the section, and each previous visit in that section contributes 0.38 to the coverage denominator. Fresh candidates discovered on a page with observed issues receive an 11–22 point risk boost, bounded by the existing 100-point scale. Static planning retains original scenario risk, and seeded random chooses from the same available candidates.

When selected, the local Ollama model sees bounded candidate descriptions and observed evidence categories. A structured response can score known scenarios and recommend one known candidate with a short rationale. Valid model risk scores contribute 45% of a candidate's base risk blend. The recommendation adds nine risk points. The final decision records the resulting score and the rationale when the recommendation is followed. The model has no role in confirming findings.
