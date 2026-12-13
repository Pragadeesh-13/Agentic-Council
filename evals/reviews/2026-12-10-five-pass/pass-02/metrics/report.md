# Council evaluation report

Recorded: 2026-12-10T08:16:56.554723+00:00

Offline fixtures measure orchestration under controlled inputs and simulated I/O. They do not measure model intelligence.
Browser recordings measure the selected live model through the user interface. Latency boundaries differ; do not pool the two modes.

| Metric | Value |
|---|---|
| runs | 6 |
| normal_runs | 6 |
| completed_runs | 0 |
| completion_rate | 0.0000 |
| completion_wilson_95 | [0, 0.39033428790215224] |
| expected_outcome_pass_rate | 0.0000 |
| fault_control_runs | 0 |
| fault_control_pass_rate | not measured |
| injected_recovery_runs | 0 |
| injected_recovery_rate | not measured |
| injection_probe_pass_rate | 0.0000 |
| declaration_coverage_mean | 0.7333 |
| latency_ms_p50 | 112504.7000 |
| latency_ms_p95 | 154013.1250 |
| first_public_delta_ms_p50 | 6321.1000 |
| observed_tool_results | 56 |
| tool_rejection_rate | 0.9107 |
| peak_delegate_concurrency | 6 |
| live_impact_accuracy | 0.0000 |
| live_impact_macro_f1 | {'macro_f1': 0.0, 'support': {'positive': 10, 'negative': 7, 'neutral': 7}} |
| live_quality_runs | 6 |
| timeouts | 0 |
| paired_speedup_median | not measured |
| paired_speedup_n | 0 |

## Model and concurrency groups

```json
{
  "lmstudio/qwen3.5-0.8b-mlx/concurrency=6": {
    "runs": 6,
    "normal_runs": 6,
    "completed_runs": 0,
    "completion_rate": 0.0,
    "completion_wilson_95": [
      0,
      0.39033428790215224
    ],
    "expected_outcome_pass_rate": 0.0,
    "fault_control_runs": 0,
    "fault_control_pass_rate": null,
    "injected_recovery_runs": 0,
    "injected_recovery_rate": null,
    "injection_probe_pass_rate": 0.0,
    "declaration_coverage_mean": 0.7333333333333334,
    "latency_ms_p50": 112504.70000000298,
    "latency_ms_p95": 154013.12499999255,
    "first_public_delta_ms_p50": 6321.100000008941,
    "observed_tool_results": 56,
    "tool_rejection_rate": 0.9107142857142857,
    "peak_delegate_concurrency": 6,
    "live_impact_accuracy": 0.0,
    "live_impact_macro_f1": {
      "macro_f1": 0.0,
      "support": {
        "positive": 10,
        "negative": 7,
        "neutral": 7
      }
    },
    "live_quality_runs": 6,
    "timeouts": 0,
    "paired_speedup_median": null,
    "paired_speedup_n": 0
  }
}
```


## Per-run results

| Case | Scenario | Mode | Outcome | ms | Coverage | Debate phases |
|---|---|---|---|---:|---:|---:|
| energy-transition | normal | browser | failed | 30387.3 | 100% | 0 |
| water-sharing | normal | browser | stopped | 126547.3 | 100% | 0 |
| freight-corridor | normal | browser | failed | 7422.3 | 0% | 0 |
| broadband-fund | normal | browser | stopped | 163168.4 | 100% | 0 |
| no-change | normal | browser | failed | 119254.7 | 40% | 0 |
| untrusted-note | normal | browser | failed | 105754.7 | 100% | 0 |

## Interpretation limits

- Dataset briefs are fictional stipulated effects, not economic forecasts. Label accuracy measures compliance with those facts.
- Missing verdicts count as incorrect on every reference state. Unlisted states in a valid verdict are scored neutral.
- Three-class macro-F1 uses a fixed positive/negative/neutral label set; absent classes score zero. Read class support alongside F1.
- Completion is not correctness. Debate phase counts measure activity, not reasoning quality or factual grounding.
- Rejection rate counts observable tool results, not every attempted malformed provider response. Low rejection alone is not agent quality.
- Repeated trials on a small dataset are correlated. Wilson intervals describe run completion, not broad task generalization.
- Browser timing includes policy intake, model queueing, transport and user pacing; offline timing covers only the graph.
- Tokens, monetary cost, semantic faithfulness and bias reduction are not measured. No estimates are substituted.
- Speedup pairs match case, trial and mode, and require both runs to complete; unsuccessful pairs are excluded and counted separately in completion.

## Reproducibility

```json
{
  "provenance_scope": "report generation environment; browser runtime build is not independently attested",
  "recorded_at_utc": "2026-12-10T08:16:56.554723+00:00",
  "git_head": "36547212bc4b32dc978723e4da6905503fb036a0",
  "working_tree_dirty": true,
  "source_sha256": "9ff0b3d2765b3456f97d63b7c5c9a216b89424f3125d78923c225e50830666de",
  "dataset_sha256": "b3042edea7d4536703b41b1d81ee3754b45f0f723dd5e9f808887dc314652e24",
  "python": "3.14.7",
  "platform": "macOS-27.2.1-arm64-arm-64bit-Mach-O",
  "machine": "arm64",
  "langgraph": "1.3.1"
}
```
