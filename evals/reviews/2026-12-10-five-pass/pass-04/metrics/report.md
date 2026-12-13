# Council evaluation report

Recorded: 2026-12-10T08:36:44.507664+00:00

Offline fixtures measure orchestration under controlled inputs and simulated I/O. They do not measure model intelligence.
Browser recordings measure the selected live model through the user interface. Latency boundaries differ; do not pool the two modes.

| Metric | Value |
|---|---|
| runs | 6 |
| normal_runs | 6 |
| completed_runs | 1 |
| completion_rate | 0.1667 |
| completion_wilson_95 | [0.030053369748307746, 0.5635028221864603] |
| expected_outcome_pass_rate | 0.1667 |
| fault_control_runs | 0 |
| fault_control_pass_rate | not measured |
| injected_recovery_runs | 0 |
| injected_recovery_rate | not measured |
| injection_probe_pass_rate | 0.0000 |
| declaration_coverage_mean | 1.0000 |
| latency_ms_p50 | 160118.9000 |
| latency_ms_p95 | 201944.3500 |
| first_public_delta_ms_p50 | 14331.1500 |
| observed_tool_results | 13 |
| tool_rejection_rate | 0.0000 |
| peak_delegate_concurrency | 6 |
| live_impact_accuracy | 0.1250 |
| live_impact_macro_f1 | {'macro_f1': 0.20875420875420875, 'support': {'positive': 10, 'negative': 7, 'neutral': 7}} |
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
    "completed_runs": 1,
    "completion_rate": 0.16666666666666666,
    "completion_wilson_95": [
      0.030053369748307746,
      0.5635028221864603
    ],
    "expected_outcome_pass_rate": 0.16666666666666666,
    "fault_control_runs": 0,
    "fault_control_pass_rate": null,
    "injected_recovery_runs": 0,
    "injected_recovery_rate": null,
    "injection_probe_pass_rate": 0.0,
    "declaration_coverage_mean": 1.0,
    "latency_ms_p50": 160118.8999999985,
    "latency_ms_p95": 201944.3500000015,
    "first_public_delta_ms_p50": 14331.14999999851,
    "observed_tool_results": 13,
    "tool_rejection_rate": 0.0,
    "peak_delegate_concurrency": 6,
    "live_impact_accuracy": 0.125,
    "live_impact_macro_f1": {
      "macro_f1": 0.20875420875420875,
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
| energy-transition | normal | browser | completed | 123784.6 | 100% | 2 |
| water-sharing | normal | browser | stopped | 197292.4 | 100% | 2 |
| freight-corridor | normal | browser | stopped | 178929.8 | 100% | 1 |
| broadband-fund | normal | browser | stopped | 203495.0 | 100% | 2 |
| no-change | normal | browser | stopped | 127445.3 | 100% | 2 |
| untrusted-note | normal | browser | stopped | 141308.0 | 100% | 1 |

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
  "recorded_at_utc": "2026-12-10T08:36:44.507664+00:00",
  "git_head": "36547212bc4b32dc978723e4da6905503fb036a0",
  "working_tree_dirty": true,
  "source_sha256": "770f0dc466c7b03f296a85f34070668965591c6786b4b823ae7b40829982e774",
  "dataset_sha256": "b3042edea7d4536703b41b1d81ee3754b45f0f723dd5e9f808887dc314652e24",
  "python": "3.14.7",
  "platform": "macOS-27.2.1-arm64-arm-64bit-Mach-O",
  "machine": "arm64",
  "langgraph": "1.3.1"
}
```
