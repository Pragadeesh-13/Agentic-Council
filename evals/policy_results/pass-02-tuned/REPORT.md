# Policy Eval Pass 2 (Tuned) — Report

- **Model**: `google/gemma-4-e4b` via `http://localhost:1234/v1`
- **Automated Scores**: Agent **9.92/10** (up from 8.31), Moderator **7.80/10** (down from 8.14), Overall **8.86/10** (up from 8.22)
  - Policy Grounding: `97.3%` (+13.3 pp) · Sector Specificity: `100.0%` (+30.7 pp) · Clear Stand: `100.0%` (+27.5 pp) · Core Unassessed: `0.0%` (-21.0 pp)
  - Mandate Specificity: `80.0%` (+26.0 pp) · Selection Precision: `60.0%` (-20.0 pp)
- **Eval Judge Scores**: Agent **9.30/10** (+2.27!), Moderator **7.60/10** (+0.55), Overall **8.45/10** (+1.41!)

## Key Finding for Pass 3
State agents jumped to near-perfect policy depth (`9.92/10` auto, `9.30/10` judge), but **moderator selection precision dropped to 60%** for two clear reasons:
1. The moderator had no visibility into each state's `focus` (core economic sectors), so it could not distinguish **direct sector exposure** (e.g., UP/Maharashtra/Gujarat/Assam on E20, Karnataka/Gujarat on semiconductors) from **indirect/tangential commentary** (e.g., Delhi/Kerala on E20, NEUTRAL Punjab on semiconductors).
2. In `semiconductor-tariff-act`, the moderator selected `Punjab` even though Punjab explicitly declared `Impact: NEUTRAL`.

## Pass 3 Tuning Plan
1. Provide `state_sectors: {state: focus}` in the moderator's snapshot so the moderator can weigh **direct core-sector exposure** when analyzing declarations.
2. Instruct the moderator strictly: **never select NEUTRAL/UNASSESSED states** when directly affected states exist; prioritize states whose **core economic sectors are directly regulated, taxed, or subsidized** by the bill, with a balanced mix of gainers and concerned/opposing states; and select rebuttal speakers **from the opening panel** so they clash directly.
3. Instruct low-exposure states in `build_impact_prompt` to declare `Impact: NEUTRAL` honestly when their core sectors have only indirect/minimal exposure (and avoid placeholders like `$X trillion`).
