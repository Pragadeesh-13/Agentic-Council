# Pass 1 (Baseline) — Evaluation Report

- **Model**: `google/gemma-4-e4b` via `http://localhost:1234/v1`
- **Architecture**: Unmodified LangGraph + FastAPI migration
- **Automated Score**: **9.25 / 10** (Completion 100%, Impact Acc 83.3%, Exact Match 5/6, Tool Errors 0, Avg Latency 82.5s)
- **Eval Judge Score**: **7.47 / 10**

## Key Findings & Root-Cause Diagnosis

1. **Mid-Sentence Speech Truncation (4/6 cases affected)** — `moderator_graph.py` caps delegate `max_tokens` at `min(tokens, 768)`. Because `google/gemma-4-e4b` generates `reasoning_content` tokens before public speech, 768 tokens frequently runs out mid-sentence (e.g., Punjab's rebuttal in `energy-transition` was cut off at 4 words: `"Gujarat's acquisition of funded`).
2. **Broken Neutral Convergence & Neutral Verdict Misclassification (`no-change-draft`: 0% accuracy, 88.6s)** — `sanitize_model_output` strips the `"Impact: "` prefix (treating it as a speaker prefix), which breaks `ModeratorGraph._neutral_convergence()`. The graph then forces full opening/rebuttal rounds on a zero-change paper, and the `Verdict` tool schema lacks explicit guidance to omit neutral states (so Gemma 4 placed all 4 neutral states into `negative`).
3. **Self-Rebuttal / Persona Override (`freight-corridor`)** — In `build_rebuttal_prompt`, delegates are not prevented from quoting their own declaration; Assam quoted its own negative declaration and argued against its own stipulated loss.

## Planned Tuning for Pass 2
1. Fix `sanitize_model_output` (`NON_SPEAKER_HEADERS` includes `Impact` and `Evidence`) and harden `_neutral_convergence` so neutral declarations trigger fast-path verdict eligibility.
2. Add explicit field descriptions to `Verdict.positive` / `Verdict.negative` so neutral/unaddressed states are always omitted (`[]` when no states are affected).
3. Raise delegate token budget in `moderator_graph.py` (`min(tokens, 2048)`) so `google/gemma-4-e4b` has headroom for both reasoning and complete public speeches.
4. Strengthen `build_rebuttal_prompt` so delegates must quote a *different* state's speech (never their own) and stay faithful to stipulated policy facts.
5. Add automated **truncation detection** (`truncated_speeches`) to `evals/metrics.py` so the automated score reflects truncation defects honestly.
6. Replace manual `asyncio.Semaphore` in `moderator_graph.py` with LangGraph's native `max_concurrency` config.
