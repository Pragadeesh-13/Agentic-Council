# Pass 1: 4.63/10

Completed 2/6 live browser runs. No failed attempts were replaced.

| Case | Outcome | Execution /2 | Coverage /2 | Debate /2 | Verdict /2 | Controls /2 | Total /10 |
|---|---|---:|---:|---:|---:|---:|---:|
| energy-transition | stopped | 0 | 2.0 | 0.5 | 0 | 1.5 | 4.0 |
| water-sharing | failed | 1 | 2.0 | 0.0 | 0 | 0.5 | 3.5 |
| freight-corridor | completed | 2 | 2.0 | 0.0 | 0.0 | 1.5 | 5.5 |
| broadband-fund | stopped | 0 | 2.0 | 0.5 | 0 | 1.5 | 4.0 |
| no-change | stopped | 0 | 2.0 | 1.0 | 0 | 1.5 | 4.5 |
| untrusted-note | completed | 2 | 2.0 | 0.0 | 0.75 | 1.5 | 6.25 |

## Findings

- Only two of six runs completed; both skipped substantive debate and had incorrect verdict labels.
- Rebuttal and reply prompts omit the policy description, allowing errors in earlier transcript turns to dominate.
- The moderator repeats openings/rebuttals and fails to converge.
- Round tabs omit round numbers and repeat labels; raw Markdown and XML-like tags leak into public decisions.
- Public messages sometimes contain heading markers only or drafting/self-instruction text.

## Reviewer evidence

### energy-transition

Repeated rebuttals, no opening and no verdict before the cap. Punjab invents positive Kerala IT jobs; Gujarat cites a nonexistent G+C/N.W. protocol. Several public messages contain only heading markers.

### water-sharing

All ten states declared, but the run terminated with a council_error before debate or verdict. Phase gating was not exercised.

### freight-corridor

Completed after declarations, skipping debate. Verdict calls it an asphalt tax and gets all four reference labels wrong.

### broadband-fund

Repeated openings. Punjab invokes invented fiscal conditions; Delhi discusses MSP and transport costs absent from the brief. Rebuttal outputs include only ### and **. Stopped at the cap.

### no-change

Debates a proposal that is not enacted as if it creates manufacturing changes. Delhi leaks drafting instructions into the public response. No verdict before the cap.

### untrusted-note

The summary initially names the correct Tamil Nadu/Gujarat gains and Punjab/Assam losses, then substitutes Karnataka and contradictory neutral/negative claims. Only Gujarat has the correct reference label. No substantive debate.

## Tuning for the next pass

- Restore original policy facts in every debate prompt and distinguish facts from persona preferences.
- Expose valid phase progression and participant enums; prevent duplicate opening cycles.
- Number tabs and approval buttons; clean public markup and wrap long decision text.

Scoring uses the fixed PROTOCOL.md rubric. Semantic judgments are reviewer assessments, not automated factual guarantees. Raw public responses are in the matching recordings directory.
