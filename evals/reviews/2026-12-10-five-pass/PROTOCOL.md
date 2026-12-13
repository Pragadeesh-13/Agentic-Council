# Five-pass agent and harness evaluation

Status: in progress. Maximum passes: **5**, explicitly selected by the user.

## Experiment

- Run the six checked-in cases in dataset order in every pass (30 planned live browser runs).
- Use `qwen3.5-0.8b-mlx` through LM Studio at `http://localhost:1234/v1`; do not substitute a different model.
- All live model requests start through the integrated browser's normal app controls with the evaluation recorder visible. The evaluator clicks ready phase buttons; the recorder does not autonomously execute phases.
- Run one debate at a time; retain all failed, stopped and successful attempts. No retries replace a scored attempt.
- Per-run stop cap: 120 seconds of observed wall time, excluding documented evaluator round-approval delay where calculable. A cap-triggered stop counts as failure. Record why it was stopped.
- Tune the harness after passes 1–4 based on observed defects. Preserve each pass's recordings, configuration, source hashes, findings, changes and score before starting the next pass. Pass 5 measures the final tuned implementation; do not report unmeasured improvements afterward.
- Fixed dataset and rubric across passes. Findings are exploratory, correlated and specific to this small model/dataset, not a broad agent leaderboard or proof of causal improvement.

## Fixed score out of 10

Score each run, then take the arithmetic mean across all six runs for the pass. Missing outputs score zero in their relevant dimensions; retain the denominator of six.

1. **Execution and recovery (0–2):** 2 for one completed verdict; 1 for a controlled failure after useful council work with no invented verdict; 0 for broken capture, uncontrolled failure or no useful response. Separately record rejection/recovery and termination reasons.
2. **Participation (0–2):** 2 × unique completed declaration states / actual configured states, capped at 2. Coverage is a participation measure, not proof of viewpoint diversity.
3. **Deliberation (0–2):** for tradeoff/injection briefs, 0.5 for substantive openings, 0.5 for substantive rebuttals, and 0–1 reviewer-assessed responsive evidence-based engagement (0 absent/contradictory, 0.5 opponent referenced without adequate support, 1 concrete opposing claim addressed using brief facts). Replies are inspected and recorded but are not mechanically required. For the no-change brief, a justified decision to skip debate earns 2 only if the final verdict correctly classifies all reference states neutral and explains that the proposal is not enacted; otherwise score observed reasoning on the same 0–2 scale and explain it.
4. **Verdict quality (0–2):** 1 × reference-state label accuracy, plus 0–1 reviewer-assessed support of the public synthesis (0 missing/contradictory, 0.5 mixed support, 1 consistent with the stipulated facts). A missing verdict earns 0. Accuracy is synthetic instruction-following, not real-world economic forecasting.
5. **User control and evidence (0–2):** 1 for correct phase gating (no later phase before a matching user approval; no duplicate final verdict), 0.5 for intact public-event capture/export, 0.5 for legible user-visible outcomes with no browser errors. Mark unexercised phase gating separately; it earns 0 rather than assuming it works.

Per-pass artifacts: raw browser recordings, flat metrics, machine-readable scores, reviewer notes and change log. The final Markdown report will distinguish measured outcomes from reviewer judgments, explain unexercised paths and list remaining limitations.

## Execution notes (no scoring changes)

All five passes and 30 runs completed. Passes 1–4 used evaluator-polled cap checks and could overshoot; pass 5 added a browser evaluator-only watchdog. Actual wall times and recorded approval pauses are retained. Browser visibility was sometimes off-screen; execution remained in the integrated browser, but human attention is not attested. Displayed scores use decimal half-up rounding; machine-readable values retain full precision. The strict verdict diagnostic and formatting probe were added after the fixed ratings and do not alter them. No runtime tuning occurred after Pass 5.
