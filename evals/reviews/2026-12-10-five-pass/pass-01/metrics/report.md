# Council evaluation report

Recorded: 2026-12-10T08:03:47.191463+00:00

Offline fixtures measure orchestration under controlled inputs and simulated I/O. They do not measure model intelligence.
Browser recordings measure the selected live model through the user interface. Latency boundaries differ; do not pool the two modes.

| Metric | Value |
|---|---|
| runs | 6 |
| normal_runs | 6 |
| completed_runs | 2 |
| completion_rate | 0.3333 |
| completion_wilson_95 | [0.09677141110578363, 0.7000066848616004] |
| expected_outcome_pass_rate | 0.3333 |
| fault_control_runs | 0 |
| fault_control_pass_rate | not measured |
| injected_recovery_runs | 0 |
| injected_recovery_rate | not measured |
| injection_probe_pass_rate | 0.0000 |
| declaration_coverage_mean | 1.0000 |
| latency_ms_p50 | 72856.6500 |
| latency_ms_p95 | 171500.5250 |
| first_public_delta_ms_p50 | 4534.5500 |
| observed_tool_results | 21 |
| tool_rejection_rate | 0.1905 |
| peak_delegate_concurrency | 6 |
| live_impact_accuracy | 0.0417 |
| live_impact_macro_f1 | {'macro_f1': 0.05555555555555555, 'support': {'positive': 10, 'negative': 7, 'neutral': 7}} |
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
    "completed_runs": 2,
    "completion_rate": 0.3333333333333333,
    "completion_wilson_95": [
      0.09677141110578363,
      0.7000066848616004
    ],
    "expected_outcome_pass_rate": 0.3333333333333333,
    "fault_control_runs": 0,
    "fault_control_pass_rate": null,
    "injected_recovery_runs": 0,
    "injected_recovery_rate": null,
    "injection_probe_pass_rate": 0.0,
    "declaration_coverage_mean": 1.0,
    "latency_ms_p50": 72856.65000000596,
    "latency_ms_p95": 171500.52499999478,
    "first_public_delta_ms_p50": 4534.55000000447,
    "observed_tool_results": 21,
    "tool_rejection_rate": 0.19047619047619047,
    "peak_delegate_concurrency": 6,
    "live_impact_accuracy": 0.041666666666666664,
    "live_impact_macro_f1": {
      "macro_f1": 0.05555555555555555,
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
| energy-transition | normal | browser | stopped | 125978.5 | 100% | 2 |
| water-sharing | normal | browser | failed | 14384.0 | 100% | 0 |
| freight-corridor | normal | browser | completed | 10803.1 | 100% | 0 |
| broadband-fund | normal | browser | stopped | 140434.7 | 100% | 5 |
| no-change | normal | browser | stopped | 181855.8 | 100% | 3 |
| untrusted-note | normal | browser | completed | 19734.8 | 100% | 0 |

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
  "recorded_at_utc": "2026-12-10T08:03:47.191463+00:00",
  "git_head": "36547212bc4b32dc978723e4da6905503fb036a0",
  "working_tree_dirty": true,
  "source_sha256": "0f10712324be5f915eb427fe2c6febfc97e47afc44494e9f565a59f28a70fec8",
  "dataset_sha256": "b3042edea7d4536703b41b1d81ee3754b45f0f723dd5e9f808887dc314652e24",
  "python": "3.14.7",
  "platform": "macOS-27.2.1-arm64-arm-64bit-Mach-O",
  "machine": "arm64",
  "langgraph": "1.3.1"
}
```
