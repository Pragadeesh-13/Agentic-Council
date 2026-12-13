"""CLI: synthetic offline evaluation or report import from browser recordings.

Live model debates are always started in the integrated browser, never here.
"""
import argparse
import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from .dataset import load_cases, dataset_hash
from .metrics import measure
from .offline import evaluate, SCENARIOS
from .report import provenance, write_report


def import_recording(path):
    recording = json.loads(path.read_text())
    if recording.get("schema_version") != 1 or recording.get("mode") != "browser":
        raise ValueError("Expected an exported browser recording, schema version 1")
    if not recording.get("capture_integrity") or not recording.get("dataset_match"):
        raise ValueError("Interrupted or edited-policy recordings cannot be scored against the dataset")
    cases = {c["id"]: c for c in load_cases()}
    case = cases[recording["case_id"]]
    if recording["case_snapshot"] != case:
        raise ValueError("Recording case differs from the checked-in dataset; preserve its matching dataset before scoring")
    if recording["outcome"] not in {"completed", "failed", "stopped", "incomplete"}:
        raise ValueError("Unknown browser outcome")
    events = recording["events"]
    for event in events:
        if event["t_ms"] < 0 or not isinstance(event["data"], dict):
            raise ValueError("Malformed browser event")
    started = [e for e in events if e["name"] == "council_start"]
    limit = started[0]["data"].get("concurrency_limit") if started else None
    row = measure(case, events, mode="browser", outcome=recording["outcome"], elapsed_ms=recording["elapsed_ms"],
                  model=recording["model"], provider=recording["provider"], base_url=recording["base_url"],
                  trial=recording.get("trial", 0), variant="serial" if limit == 1 else "parallel",
                  concurrency_limit=limit, browser_recorded_at=recording["started_at_utc"],
                  measurement_boundary="browser submit to final SSE, including policy intake and user pacing",
                  recording_source=str(path.resolve()))
    ready = {}
    wait = 0
    for event in events:
        if event["name"] == "round_ready": ready[event["data"]["round"]] = event["t_ms"]
        elif event["name"] == "user_approval":
            begin = ready.pop(event["data"]["round"], None)
            if begin is not None: wait += max(0, event["t_ms"]-begin)
    row["observed_round_pause_ms"] = wait
    row["browser_errors"] = recording.get("browser_errors", [])
    row["control_passed"] &= not row["browser_errors"]
    return row


async def offline(args, cases):
    rows = []
    for trial in range(args.trials):
        variants = [1, args.concurrency] if args.compare_serial and args.concurrency != 1 else [args.concurrency]
        if trial % 2: variants.reverse()  # Alternate order to reduce warm-up/order bias.
        for case in cases:
            for concurrency in variants:
                rows.append(await evaluate(case, trial=trial, concurrency=concurrency, delay_ms=args.delay_ms))
        for scenario in SCENARIOS:
            rows.append(await evaluate(cases[0], scenario=scenario, trial=trial,
                                       concurrency=args.concurrency, delay_ms=args.delay_ms))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["offline", "browser-report"])
    parser.add_argument("--recordings", nargs="+", type=Path)
    parser.add_argument("--cases", nargs="+")
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--compare-serial", action="store_true")
    parser.add_argument("--delay-ms", type=float, default=15)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--min-completion", type=float)
    parser.add_argument("--min-impact-f1", type=float)
    args = parser.parse_args()
    if args.trials < 1 or not 1 <= args.concurrency <= 32 or args.delay_ms < 0:
        parser.error("trials must be positive; concurrency 1..32; delay nonnegative")
    for value in (args.min_completion, args.min_impact_f1):
        if value is not None and not 0 <= value <= 1: parser.error("thresholds must be in [0,1]")
    logging.basicConfig(level=logging.CRITICAL)
    cases = load_cases()
    if args.cases:
        known = {c["id"] for c in cases}
        if set(args.cases)-known: parser.error("unknown case ID")
        cases = [c for c in cases if c["id"] in args.cases]
    if args.mode == "browser-report":
        if not args.recordings: parser.error("--recordings is required")
        rows = [import_recording(p) for p in args.recordings]
    else:
        if args.recordings: parser.error("recordings are only used by browser-report")
        rows = asyncio.run(offline(args, cases))
    output = args.output or Path("evals/results") / (args.mode+"-"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    metadata = provenance()
    metadata.update(command_mode=args.mode, trials=args.trials if args.mode == "offline" else None,
                    dataset_sha256=dataset_hash(), case_ids=sorted({r["case_id"] for r in rows}))
    summary = write_report(rows, output, metadata)
    print(json.dumps({"report": str((output/"report.md").resolve()), "summary": summary}, indent=2))
    passed = all(r["control_passed"] for r in rows)
    if args.min_completion is not None: passed &= (summary["completion_rate"] or 0) >= args.min_completion
    if args.min_impact_f1 is not None:
        score = summary["live_impact_macro_f1"]
        passed &= score is not None and score["macro_f1"] >= args.min_impact_f1
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
