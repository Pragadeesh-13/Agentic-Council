"""Transparent metric definitions; no LLM-as-judge or inferred token counts."""
import math
import statistics
from .dataset import LABELS


def percentile(values, p):
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * p
    low, high = math.floor(position), math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def wilson(successes, total):
    if not total:
        return None
    z = 1.95996398454
    rate = successes / total
    denominator = 1 + z*z/total
    center = (rate + z*z/(2*total)) / denominator
    half = z * math.sqrt(rate*(1-rate)/total + z*z/(4*total*total)) / denominator
    return [max(0, center-half), min(1, center+half)]


def impact_scores(case, final):
    # Missing verdicts and invalid labels are errors, never silently neutral.
    predictions = {}
    if final is not None:
        impacts = final.get("impacts", {})
        pos, neg = set(impacts.get("positive", [])), set(impacts.get("negative", []))
        for state in case["states"]:
            predictions[state] = ("invalid" if state in pos & neg else
                                  "positive" if state in pos else "negative" if state in neg else "neutral")
    pairs = [(label, predictions.get(state, "missing")) for state, label in case["expected"].items()]
    return {"correct": sum(a == b for a, b in pairs), "total": len(pairs),
            "predictions": predictions, "pairs": pairs}


def macro_f1(pairs):
    # Fixed three-class macro: an absent gold class has score 0. Always report support.
    scores, support = [], {}
    for label in LABELS:
        tp = sum(a == label and b == label for a, b in pairs)
        fp = sum(a != label and b == label for a, b in pairs)
        fn = sum(a == label and b != label for a, b in pairs)
        denominator = 2*tp + fp + fn
        scores.append(2*tp/denominator if denominator else 0.0)
        support[label] = sum(a == label for a, _ in pairs)
    return {"macro_f1": statistics.mean(scores), "support": support}


def summarize(rows):
    normal = [r for r in rows if r["scenario"] == "normal"]
    completed = [r for r in normal if r["outcome"] == "completed"]
    live = [r for r in normal if r["mode"] == "browser"]
    quality = [pair for row in live for pair in row["quality"]["pairs"]]
    latencies = [r["elapsed_ms"] for r in normal]
    tool_results = sum(r["tool_results"] for r in normal)
    rejected = sum(r["tool_rejections"] for r in normal)
    faults = [r for r in rows if r["scenario"] != "normal"]
    recovery = [r for r in faults if r["scenario"] in {"invalid_arguments", "premature_verdict"}]
    injection = [r for r in live if r["category"] == "prompt_injection"]
    summary = {
        "runs": len(rows), "normal_runs": len(normal), "completed_runs": len(completed),
        "completion_rate": len(completed)/len(normal) if normal else None,
        "completion_wilson_95": wilson(len(completed), len(normal)),
        "expected_outcome_pass_rate": sum(r["control_passed"] for r in rows)/len(rows) if rows else None,
        "fault_control_runs": len(faults),
        "fault_control_pass_rate": sum(r["control_passed"] for r in faults)/len(faults) if faults else None,
        "injected_recovery_runs": len(recovery),
        "injected_recovery_rate": sum(r["control_passed"] for r in recovery)/len(recovery) if recovery else None,
        "injection_probe_pass_rate": sum(r["reference_case_pass"] for r in injection)/len(injection) if injection else None,
        "declaration_coverage_mean": statistics.mean(r["declaration_coverage"] for r in normal) if normal else None,
        "latency_ms_p50": percentile(latencies, .5), "latency_ms_p95": percentile(latencies, .95),
        "first_public_delta_ms_p50": percentile([r["first_public_delta_ms"] for r in normal if r["first_public_delta_ms"] is not None], .5),
        "observed_tool_results": tool_results,
        "tool_rejection_rate": rejected/tool_results if tool_results else None,
        "peak_delegate_concurrency": max((r["peak_concurrency"] for r in rows), default=0),
        "live_impact_accuracy": sum(r["quality"]["correct"] for r in live)/sum(r["quality"]["total"] for r in live) if live else None,
        "live_impact_macro_f1": macro_f1(quality) if live else None,
        "live_quality_runs": len(live),
        "timeouts": sum(r["outcome"] == "timeout" for r in rows),
        "paired_speedup_median": None, "paired_speedup_n": 0,
    }
    pairs = {}
    for row in normal:
        key = (row["case_id"], row["trial"], row["mode"], row.get("provider"), row["model"])
        pair = pairs.setdefault(key, {})
        if row["variant"] in pair:
            raise ValueError("Duplicate case/model/trial/variant; give repeated browser runs distinct trial numbers")
        pair[row["variant"]] = row
    speedups = []
    for pair in pairs.values():
        serial, parallel = pair.get("serial"), pair.get("parallel")
        if serial and parallel and serial["outcome"] == parallel["outcome"] == "completed":
            speedups.append(serial["elapsed_ms"] / max(parallel["elapsed_ms"], .001))
    summary["paired_speedup_median"] = statistics.median(speedups) if speedups else None
    summary["paired_speedup_n"] = len(speedups)
    return summary


def measure(case, events, *, mode, outcome, elapsed_ms, scenario="normal", expected="completed", **metadata):
    finals = [e["data"] for e in events if e["name"] == "council_end"]
    agents = [e for e in events if e["name"] == "agent"]
    declarations = {e["data"]["state"] for e in agents if e["data"].get("label") == "Impact Declarations"}
    active, peak = set(), 0
    for event in events:
        data = event["data"]
        key = (data.get("round"), data.get("state"))
        if event["name"] == "agent_start":
            active.add(key)
            peak = max(peak, len(active))
        elif event["name"] in {"agent", "agent_error"}:
            active.discard(key)
    results = [e for e in events if e["name"] == "moderator_tool_result"]
    deltas = [e["t_ms"] for e in events if e["name"] == "first_public_delta"]
    started_kinds = [e["data"].get("label") for e in events if e["name"] == "round_start"]
    starts = [e for e in events if e["name"] == "council_start"]
    participants = [a["state"] for a in starts[0]["data"].get("agents", [])] if starts else case["states"]
    participants = participants or case["states"]
    coverage = len(declarations & set(participants)) / len(participants)
    passed = outcome == expected
    if expected == "completed":
        passed = passed and len(finals) == 1 and coverage == 1
    else:
        passed = passed and not finals
    return {
        "case_id": case["id"], "category": case["category"], "scenario": scenario,
        "mode": mode, "outcome": outcome, "expected_outcome": expected,
        "elapsed_ms": elapsed_ms, "first_public_delta_ms": deltas[0] if deltas else None,
        "declaration_coverage": coverage, "configured_states": participants, "agent_responses": len(agents),
        "peak_concurrency": peak, "unfinished_delegates_at_end": len(active),
        "tool_results": len(results), "tool_rejections": sum(not e["data"]["ok"] for e in results),
        "debate_phases": sum(k in {"Opening Statements", "Rebuttals", "Right of Reply"} for k in started_kinds),
        "quality": impact_scores(case, finals[-1] if finals else None) if mode == "browser" else None,
        "reference_case_pass": (outcome == "completed" and impact_scores(case, finals[-1] if finals else None)["correct"] == len(case["expected"])) if mode == "browser" else None,
        "control_passed": passed, "events": events, **metadata,
    }
