# Pass 3 (Refined) — Evaluation Report

- **Model**: `google/gemma-4-e4b` via `http://localhost:1234/v1`
- **Changes from Pass 2**:
  1. Filtered `resolve_allies` to active participating council states (`options={"active_states": list(self.by_state)}`).
  2. Required full state names (no abbreviations) in `Verdict.summary`.
  3. Directed rebuttals to target an opposing state (`build_rebuttal_prompt`).
  4. Tuned local `lmstudio` default temperature from `0.7` to `0.4`.
- **Automated Score**: **10.00 / 10** (100% completion, 100% impact accuracy, 6/6 exact match, 0 truncated speeches, 0 tool errors, 66.6s avg latency)
- **Eval Judge Score**: **9.63 / 10** (up from 9.35 in Pass 2 and 7.47 in Pass 1 — **+2.16 total improvement!**)

## Verified Improvements
- Out-of-scope state leakage eliminated (0 occurrences across all 6 cases).
- Verdict abbreviations eliminated (all 6 verdicts use full state names cleanly).
- `no-change-draft` latency reduced to **11.67s** (down from 88.64s in Pass 1, **-86.8%**); overall pass latency reduced from **494.95s** to **399.53s** (**-19.3%**).
