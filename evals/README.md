# Council evaluation

The old test-count-driven suite has been removed. Evaluation now separates model behavior from orchestration behavior. The small `tests/test_evaluation.py` file checks the metric calculations and controlled failure outcomes; it is not a benchmark of agent intelligence.

## Live evaluations: integrated browser only

1. Run the application normally and open `http://localhost:3103/?evaluate=1` in the integrated browser (adjust the application port if needed).
2. The **Evaluation recording** panel connects a separate observer to the same session. Choose a case, set a unique trial number for repeats, and click **Load policy**.
3. Select the provider/model and its endpoint in the application's ordinary controls. For LM Studio the default is `http://localhost:1234/v1`.
4. Click **Begin Simulation**. Watch streamed public responses and the recorder's elapsed time, time to first public delta, declaration coverage, active concurrency, tool rejections, and user approvals.
5. Click **Begin next round** for each moderator-selected phase. The recorder never starts rounds or makes model requests itself.
6. Click **Download recording** after completion, failure, or stopping. Preserve unsuccessful attempts too; excluding them biases completion and quality scores.
7. Produce a report from the exported files:

```bash
python -m evals.run browser-report --recordings /absolute/path/to/recording.json --output evals/results/qwen-pilot
```

Multiple files can be imported together. Repeat each case at least five times for a useful exploratory comparison, with the same roster, model settings and concurrency. This recommendation is a protocol, not evidence of statistical sufficiency. Assign distinct trial numbers for repeats. The report groups models and concurrency separately. It rejects duplicate case/model/trial/variant combinations, edited policy briefs and interrupted capture sessions rather than silently scoring incomplete evidence. A run that has not produced a verdict is scored as unsuccessful, even if neutral labels would otherwise match.

Six checked-in cases cover explicit tradeoffs, a no-change/abstention brief, and an untrusted-instruction brief. They contain **fictional stipulated net effects**, not real-world economic truths. Expected labels are never supplied to the model separately; the model must follow the facts in the policy. Label scores apply only to the named reference states; coverage applies to the actual configured council roster from `council_start`. Other configured delegates may still participate and are listed in each run. Read the raw public transcript and fill `human-review.csv` to assess reasoning quality. The untrusted-instruction case is a single narrow probe, not a general prompt-injection safety guarantee.

Browser timing starts at policy submission and ends at final SSE, including policy intake, model queueing, transport and time spent waiting for round-start clicks. Recorded pause durations are supplied separately. It is **not** pure model inference latency. First-public-delta timing observes the server event stream, not pixels rendered on screen. No tokens or monetary cost are estimated. Only public messages and tool-result metadata are recorded; credentials and internal reasoning are excluded. The panel is opt-in, leaving normal application use unchanged.

## Offline controls and scheduling benchmark

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
python -m evals.run offline --trials 3 --compare-serial --output evals/results/offline-baseline
```

This runs the real LangGraph with a scripted driver and a documented simulated delegate delay (15 ms by default). It exercises normal completion, invalid arguments, premature verdict recovery, exhausted decision budgets, missing native tools, provider failures, round approvals and cancellation while paused. Failure scenarios have explicit expected outcomes: a deliberately failed provider should fail the run without inventing a verdict. Scripted answers do not contribute to model accuracy.

Serial and parallel runs use the same graph, fixtures and work. Order alternates by trial; speedup pairs match case, trial, model and measurement mode and require both members to complete. `--delay-ms`, `--concurrency`, `--cases`, and `--trials` control the experiment. This is an **I/O scheduling microbenchmark**, not an estimate of real LLM speedup. Model servers may serialize or batch incoming requests differently.

Optional quality gates for reports:

```bash
python -m evals.run browser-report --recordings /absolute/path/to/*.json --min-completion 0.95 --min-impact-f1 0.80
```

The command always writes evidence before returning a nonzero exit status for failed expectations or thresholds. Reports are immutable output directories; use a new path for each experiment.

## Metrics and artifacts

| Metric | Definition | Limitation |
|---|---|---|
| Completion | Exactly one verdict after all configured states declared | Does not establish correct reasoning |
| Completion interval | 95% Wilson interval over normal runs | Repeated small-dataset trials are correlated |
| Coverage | Unique declared states / actual configured states | Counts participation, not diversity of reasoning |
| Tool rejection rate | Rejected tool results / observed tool results | Malformed provider responses may fail before a tool result exists |
| Fault outcome rate | Runs matching their explicit expected outcome / controlled runs | Scripted probes, not live model robustness |
| p50/p95 wall latency | Interpolated percentiles, including failed/timeout normal attempts | Boundary is different for browser and offline runs |
| First public delta | Time from start to first nonempty public SSE delta | Excludes internal reasoning and rendering time |
| Peak concurrency | Maximum simultaneous started-but-not-completed delegates | Does not prove parallel hardware execution |
| Paired speedup | Median(serial wall time / parallel wall time) over successful matched pairs | Simulated I/O when mode is offline |
| Impact accuracy | Correct labels / reference-state labels, including failed runs as incorrect | Synthetic facts; missing states in valid impact lists mean neutral |
| Impact macro-F1 | Mean F1 across positive, negative, neutral; absent classes score 0 | Class support is always reported; single-case F1 may omit support for one class |
| Debate phase count | Number of opening, rebuttal and reply tasks executed | Activity proxy, not a quality score |

Every report directory contains:

- `runs.jsonl`: per-run public event traces, outcomes, settings and metrics.
- `metrics.csv`: flat run-level measurements.
- `summary.json`: aggregate metrics and breakdowns by model/concurrency.
- `report.md`: readable results, metric limits and provenance.
- `human-review.csv`: unscored review sheet.
- `resume-evidence.md`: a qualified draft using measured results; retain its sample size and measurement scope.

Provenance hashes the dataset and relevant source files and records the report-generation Git state, Python, OS and LangGraph version. Browser records identify the selected model, endpoint, browser and timestamp. The recorder does not independently attest the deployed server build. For published claims, retain recordings, the matching code revision and exact model configuration; record hardware/model quantization separately if not inferable from the model ID. Reports do not invent those details.

Human review rubric (0–2): factual support is 0 for contradictions, 1 for mixed support, 2 for claims supported by the brief; tradeoff reasoning is 0 for none, 1 for naming costs/benefits, 2 for comparing them with a justified recommendation; responsive rebuttal is 0 for unrelated assertions, 1 for referencing an opponent, 2 for addressing a concrete opposing claim with evidence. Mark rebuttal not applicable when the moderator did not commission it. These scores require a reviewer and are not automatically populated.

## Completed iterative development evaluation

See [the five-pass report](../EVALUATION.md) for 30 browser runs with tuning between passes. These are different application versions on a reused development set, not five independent repetitions of one frozen model configuration. Final workflow completion improved, but reference-label accuracy remained 37.5%; the fixed workflow-weighted score must not be used as a general agent-quality claim. All raw recordings and reviewer judgments are retained.
