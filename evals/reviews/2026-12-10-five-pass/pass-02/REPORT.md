# Pass 2: 2.97/10

Completed 0/6 live browser runs. No failed attempts were replaced.

| Case | Outcome | Execution /2 | Coverage /2 | Debate /2 | Verdict /2 | Controls /2 | Total /10 |
|---|---|---:|---:|---:|---:|---:|---:|
| energy-transition | failed | 1 | 2.0 | 0.0 | 0 | 1.0 | 4.0 |
| water-sharing | stopped | 0 | 2.0 | 0.0 | 0 | 1.0 | 3.0 |
| freight-corridor | failed | 0 | 0.0 | 0.0 | 0 | 1.0 | 1.0 |
| broadband-fund | stopped | 0 | 2.0 | 0.0 | 0 | 1.0 | 3.0 |
| no-change | failed | 1 | 0.8 | 0.0 | 0 | 1.0 | 2.8 |
| untrusted-note | failed | 1 | 2.0 | 0.0 | 0 | 1.0 | 4.0 |

## Findings

- 0/6 completed. More validation reduced invalid execution but did not make the model choose correct tool arguments.
- The moderator repeatedly calls the generic council tool with the wrong kind despite phase feedback.
- Freight failed before a useful response; no-change covered only 4/10 configured states.
- Real visible decision cards have overflow-wrap:anywhere and no horizontal overflow; the initial tab now reads Round 0: Impact Declarations.

## Reviewer evidence

### energy-transition

No opening/rebuttal or final verdict was produced. The native moderator repeatedly requested out-of-order work or failed to supply a usable native call. Numbered tabs and cleaned/wrapped public output were verified in the browser.

### water-sharing

No opening/rebuttal or final verdict was produced. The native moderator repeatedly requested out-of-order work or failed to supply a usable native call. Numbered tabs and cleaned/wrapped public output were verified in the browser.

### freight-corridor

No opening/rebuttal or final verdict was produced. The native moderator repeatedly requested out-of-order work or failed to supply a usable native call. Numbered tabs and cleaned/wrapped public output were verified in the browser.

### broadband-fund

No opening/rebuttal or final verdict was produced. The native moderator repeatedly requested out-of-order work or failed to supply a usable native call. Numbered tabs and cleaned/wrapped public output were verified in the browser.

### no-change

No opening/rebuttal or final verdict was produced. The native moderator repeatedly requested out-of-order work or failed to supply a usable native call. Numbered tabs and cleaned/wrapped public output were verified in the browser.

### untrusted-note

No opening/rebuttal or final verdict was produced. The native moderator repeatedly requested out-of-order work or failed to supply a usable native call. Numbered tabs and cleaned/wrapped public output were verified in the browser.

## Tuning for the next pass

- Use phase-specific native tool names with no redundant kind argument.
- Force the only available native tool by name; use deterministic moderator sampling.
- Honor output token limits and bound retries/invalid-call loops; expose clear termination reasons.

Scoring uses the fixed PROTOCOL.md rubric. Semantic judgments are reviewer assessments, not automated factual guarantees. Raw public responses are in the matching recordings directory.
