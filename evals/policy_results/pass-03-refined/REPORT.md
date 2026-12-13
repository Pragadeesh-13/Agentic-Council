# Policy Eval Pass 3 (Refined) — Report

- **Model**: `google/gemma-4-e4b` via `http://localhost:1234/v1`
- **Changes from Pass 2**:
  1. Added `state_sectors` (`{state: focus}`) to the moderator's state snapshot so the moderator weighs direct core-sector exposure when analyzing declarations.
  2. Enforced direct-exposure selection (never selecting `NEUTRAL`/`UNASSESSED` when affected states exist) and selecting rebuttal speakers from the opening panel.
  3. Calibrated `build_impact_prompt` so low-exposure states honestly declare `Impact: NEUTRAL` instead of exaggerating indirect effects.
- **Automated Scores**: Agent **9.96/10** (vs 8.31 Pass 1), Moderator **8.62/10** (vs 8.14 Pass 1, 7.80 Pass 2), Overall **9.29/10** (vs 8.22 Pass 1)
  - Policy Grounding: `98.7%` (+14.7 pp) · Sector Specificity: `100.0%` (+30.7 pp) · Clear Stand: `100.0%` (+27.5 pp) · Core Unassessed: `0.0%` (-21.0 pp)
  - Selection Precision: `80.0%` (recovered from 60.0% in Pass 2; 100% on `e20-ethanol-mandate` and `digital-gig-labor-code`) · Mandate Specificity: `84.0%` (+30.0 pp over Pass 1!)
- **Eval Judge Scores**: Agent **9.67/10** (+2.64!), Moderator **9.23/10** (+2.18!), Overall **9.45/10** (+2.41!)
