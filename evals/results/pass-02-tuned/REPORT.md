# Pass 2 (Tuned) — Evaluation Report

- **Model**: `google/gemma-4-e4b` via `http://localhost:1234/v1`
- **Changes from Pass 1**:
  1. Preserved `Impact:` / `Evidence:` prefixes in `sanitize_model_output` and hardened `_neutral_convergence`.
  2. Added explicit field descriptions on `Verdict.positive` / `Verdict.negative` to omit neutral/unaddressed states.
  3. Raised delegate `max_tokens` from `768` to `2048` and moderator `complete_tools` to `1536`.
  4. Replaced manual `asyncio.Semaphore` with LangGraph native `max_concurrency`.
  5. Updated opening/rebuttal prompts to forbid self-rebuttals and persona inversion of stipulated facts.
- **Automated Score**: **10.00 / 10** (up from 9.22; 100% completion, 100% impact accuracy, 6/6 exact match, 0 truncated speeches, 67.9s avg latency)
- **Eval Judge Score**: **9.35 / 10** (up from 7.47 — **+1.88 improvement!**)

## Remaining Subtle Defects for Pass 3
1. **Out-of-scope state leakage (`energy-transition`)**: Punjab mentioned non-participating state "Delhi" because `resolve_allies` did not filter allies to the active council roster.
2. **Verdict abbreviations (`energy-transition`, `water-sharing`)**: Verdict summaries used informal abbreviations (`TN`, `GJ`, `K's`) instead of full state names.
3. **Delegate sampling temperature**: Default `temperature=0.7` introduces unnecessary verbosity in `google/gemma-4-e4b`'s reasoning; testing `temperature=0.4` for sharper, faster, more consistent speeches.
