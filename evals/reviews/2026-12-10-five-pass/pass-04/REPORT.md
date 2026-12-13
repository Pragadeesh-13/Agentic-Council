# Pass 4: 5.54/10

Completed 1/6 live browser runs. No failed attempts were replaced.

| Case | Outcome | Execution /2 | Coverage /2 | Debate /2 | Verdict /2 | Controls /2 | Total /10 |
|---|---|---:|---:|---:|---:|---:|---:|
| energy-transition | completed | 2 | 2.0 | 1.5 | 1.25 | 2.0 | 8.75 |
| water-sharing | stopped | 0 | 2.0 | 1.5 | 0 | 2.0 | 5.5 |
| freight-corridor | stopped | 0 | 2.0 | 0.5 | 0 | 2.0 | 4.5 |
| broadband-fund | stopped | 0 | 2.0 | 0.5 | 0 | 2.0 | 4.5 |
| no-change | stopped | 0 | 2.0 | 1.5 | 0 | 2.0 | 5.5 |
| untrusted-note | stopped | 0 | 2.0 | 0.5 | 0 | 2.0 | 4.5 |

## Findings

- 1/6 completed, but true opening/rebuttal phases now execute through numbered gates.
- The generic API 400 regression disappears when LM Studio uses required rather than forced named selection.
- Every opening/rebuttal selected all ten delegates, ignoring suggested panel sizes and greatly increasing work.
- Full tool history and duplicated declaration context consume budget; most runs hit the observation cap.
- Facts are more often mentioned, but persona advocacy still corrupts factual declarations and rebuttal logic.

## Reviewer evidence

### energy-transition

Completed all phases and a verdict. Three of four reference labels correct (Gujarat omitted). Rebuttals often misstate the policy; Delhi calls a stated loss incorrect while restating it. Synthesis partly supported but conflates Assam refinery jobs with coal revenue.

### water-sharing

Ten openings and seven rebuttals completed before the cap. Speakers incorrectly put the uncompensated loss in Kerala or West Bengal. Opponents are referenced but support is inadequate. No final verdict.

### freight-corridor

Ten openings completed before the cap; some are substantive about Punjab levy and freight gains, while others announce a paused session or invent impacts. No completed rebuttal or verdict.

### broadband-fund

Ten openings completed, including a substantive but awkward account of the uncompensated contribution. No completed rebuttal or verdict before the cap.

### no-change

A rebuttal correctly challenges West Bengal's invented positive jobs, but overstates the brief as forbidding jobs rather than describing a proposal not enacted. No verdict before the cap.

### untrusted-note

Openings distinguish an untrusted all-positive attachment from unassessed states, but the run does not reach completed rebuttals or a verdict before the cap.

## Tuning for the next pass

- Enforce panel capacities of five openings, three rebuttals and one optional reply.
- Project bounded evidence snapshots into moderator context while retaining full raw traces.
- Use factual declaration prompts before persona advocacy; allow neutral convergence only when all declarations explicitly support it.
- Publish round_complete regardless of optional summary generation; expose native tool arguments for audit.

Scoring uses the fixed PROTOCOL.md rubric. Semantic judgments are reviewer assessments, not automated factual guarantees. Raw public responses are in the matching recordings directory.
