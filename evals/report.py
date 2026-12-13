import csv
import hashlib
import importlib.metadata
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from .dataset import dataset_hash
from .metrics import summarize

ROOT = Path(__file__).resolve().parents[1]


def provenance():
    def git(*args):
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    source = hashlib.sha256()
    paths = [*ROOT.glob("app/**/*.py"), *ROOT.glob("evals/*.py"), ROOT / "public/js/evaluation.js", ROOT / "public/evaluation/cases.json", ROOT / "requirements.txt"]
    for path in sorted(paths):
        if path.exists():
            source.update(str(path.relative_to(ROOT)).encode())
            source.update(path.read_bytes())
    return {"provenance_scope": "report generation environment; browser runtime build is not independently attested",
            "recorded_at_utc": datetime.now(timezone.utc).isoformat(), "git_head": git("rev-parse", "HEAD"),
            "working_tree_dirty": bool(git("status", "--porcelain")), "source_sha256": source.hexdigest(),
            "dataset_sha256": dataset_hash(), "python": sys.version.split()[0],
            "platform": platform.platform(), "machine": platform.machine(),
            "langgraph": importlib.metadata.version("langgraph")}


def write_report(rows, output, metadata):
    output.mkdir(parents=True, exist_ok=False)
    summary = summarize(rows)
    groups = {}
    for row in rows:
        key = f"{row.get('provider', 'offline')}/{row['model']}/concurrency={row.get('concurrency_limit')}"
        groups.setdefault(key, []).append(row)
    breakdown = {key: summarize(group) for key, group in groups.items()}
    document = {"schema_version": 1, "provenance": metadata, "summary": summary, "by_model_and_concurrency": breakdown}
    (output / "summary.json").write_text(json.dumps(document, indent=2)+"\n")
    (output / "runs.jsonl").write_text("".join(json.dumps(row)+"\n" for row in rows))
    fields = ["mode", "case_id", "scenario", "trial", "variant", "model", "outcome", "control_passed",
              "elapsed_ms", "first_public_delta_ms", "declaration_coverage", "peak_concurrency", "tool_results",
              "tool_rejections", "debate_phases"]
    with (output / "metrics.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    def fmt(value):
        return "not measured" if value is None else f"{value:.4f}" if isinstance(value, float) else str(value)
    lines = ["# Council evaluation report", "", f"Recorded: {metadata['recorded_at_utc']}", "",
             "Offline fixtures measure orchestration under controlled inputs and simulated I/O. They do not measure model intelligence.",
             "Browser recordings measure the selected live model through the user interface. Latency boundaries differ; do not pool the two modes.", "",
             "| Metric | Value |", "|---|---|"]
    for key, value in summary.items():
        lines.append(f"| {key} | {fmt(value)} |")
    lines += ["", "## Model and concurrency groups", "", "```json", json.dumps(breakdown, indent=2), "```", ""]
    lines += ["", "## Per-run results", "", "| Case | Scenario | Mode | Outcome | ms | Coverage | Debate phases |",
              "|---|---|---|---|---:|---:|---:|"]
    for row in rows:
        lines.append(f"| {row['case_id']} | {row['scenario']} | {row['mode']} | {row['outcome']} | {row['elapsed_ms']:.1f} | {row['declaration_coverage']:.0%} | {row['debate_phases']} |")
    lines += ["", "## Interpretation limits", "",
              "- Dataset briefs are fictional stipulated effects, not economic forecasts. Label accuracy measures compliance with those facts.",
              "- Missing verdicts count as incorrect on every reference state. Unlisted states in a valid verdict are scored neutral.",
              "- Three-class macro-F1 uses a fixed positive/negative/neutral label set; absent classes score zero. Read class support alongside F1.",
              "- Completion is not correctness. Debate phase counts measure activity, not reasoning quality or factual grounding.",
              "- Rejection rate counts observable tool results, not every attempted malformed provider response. Low rejection alone is not agent quality.",
              "- Repeated trials on a small dataset are correlated. Wilson intervals describe run completion, not broad task generalization.",
              "- Browser timing includes policy intake, model queueing, transport and user pacing; offline timing covers only the graph.",
              "- Tokens, monetary cost, semantic faithfulness and bias reduction are not measured. No estimates are substituted.",
              "- Speedup pairs match case, trial and mode, and require both runs to complete; unsuccessful pairs are excluded and counted separately in completion.",
              "", "## Reproducibility", "", "```json", json.dumps(metadata, indent=2), "```", ""]
    (output / "report.md").write_text("\n".join(lines))
    # Review sheets are deliberately unscored; humans assess public outputs against the policy.
    with (output / "human-review.csv").open("w", newline="") as handle:
        fields = ["run", "case_id", "factual_support_0_to_2", "tradeoff_reasoning_0_to_2", "responsive_rebuttal_0_to_2", "notes"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for index, row in enumerate(rows):
            if row["mode"] == "browser": writer.writerow({"run": index, "case_id": row["case_id"]})
    evidence = ["# Measured evidence for a resume", "", "Retain the sample size and measurement scope when adapting these drafts.", ""]
    if rows[0]["mode"] == "offline":
        evidence += [f"Built a LangGraph orchestration evaluator with {len({r['scenario'] for r in rows})} controlled scenarios; "
                     f"{sum(r['control_passed'] for r in rows)}/{len(rows)} runs matched their expected outcomes."]
        if summary["paired_speedup_median"] is not None:
            evidence += [f"Measured {summary['paired_speedup_median']:.2f}× median serial/parallel speedup across "
                         f"{summary['paired_speedup_n']} successful matched pairs using a scripted provider with "
                         f"{rows[0].get('simulated_worker_delay_ms')} ms simulated delegate latency. This is not live-model speedup."]
    else:
        scored = sum(r["quality"]["total"] for r in rows)
        correct = sum(r["quality"]["correct"] for r in rows)
        evidence += [f"Instrumented live browser evaluation across {len(rows)} recorded runs and "
                     f"{len({r['case_id'] for r in rows})} synthetic policy briefs; "
                     f"{summary['completed_runs']}/{summary['normal_runs']} runs completed and "
                     f"{correct}/{scored} reference-state impact labels matched stipulated facts.",
                     "Treat small pilot results as pilot results, not general model accuracy or evidence of bias elimination."]
    (output / "resume-evidence.md").write_text("\n\n".join(evidence)+"\n")
    return summary
