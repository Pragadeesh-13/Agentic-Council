"""Deterministic evaluation metrics for Agentic Council runs."""
import re
from typing import Dict, List, Any, Optional

LABELS = ("positive", "negative", "neutral")

LEAKED_TAG_RE = re.compile(r"</?(?:thought|think|speech|rebuttal|reply|opening|answer|public)\b[^>]*>", re.I)
MARKDOWN_JUNK_RE = re.compile(r"(?:```|^\s*#{1,6}\s|\*\*)", re.M)
DECLARATION_FORMAT_RE = re.compile(r"^\s*(?:Impact(?: declaration)?:\s*)?(?:POSITIVE|NEGATIVE|NEUTRAL|UNASSESSED)\b", re.I)


def classify_verdict_labels(states: List[str], impacts: Dict[str, List[str]]) -> Dict[str, str]:
    pos = set(impacts.get("positive") or [])
    neg = set(impacts.get("negative") or [])
    out = {}
    for s in states:
        if s in pos and s not in neg:
            out[s] = "positive"
        elif s in neg and s not in pos:
            out[s] = "negative"
        else:
            out[s] = "neutral"
    return out


def compute_classification_metrics(
    states: List[str],
    expected: Dict[str, str],
    impacts: Optional[Dict[str, List[str]]],
) -> Dict[str, Any]:
    if impacts is None:
        return {
            "accuracy": 0.0,
            "macro_f1": 0.0,
            "exact_match": False,
            "predicted": {},
            "per_state": {s: {"expected": expected[s], "predicted": None, "correct": False} for s in states},
        }
    predicted = classify_verdict_labels(states, impacts)
    correct = sum(1 for s in states if predicted[s] == expected[s])
    accuracy = correct / len(states) if states else 0.0
    exact_match = (correct == len(states))

    f1s = []
    present_labels = [lbl for lbl in LABELS if any(expected[s] == lbl or predicted[s] == lbl for s in states)]
    for lbl in present_labels:
        tp = sum(1 for s in states if expected[s] == lbl and predicted[s] == lbl)
        fp = sum(1 for s in states if expected[s] != lbl and predicted[s] == lbl)
        fn = sum(1 for s in states if expected[s] == lbl and predicted[s] != lbl)
        denom = 2 * tp + fp + fn
        f1s.append((2 * tp / denom) if denom else 1.0)
    macro_f1 = sum(f1s) / len(f1s) if f1s else 1.0

    return {
        "accuracy": round(accuracy, 4),
        "macro_f1": round(macro_f1, 4),
        "exact_match": exact_match,
        "predicted": predicted,
        "per_state": {
            s: {"expected": expected[s], "predicted": predicted[s], "correct": predicted[s] == expected[s]}
            for s in states
        },
    }


def score_trace(case: Dict[str, Any], trace: Dict[str, Any]) -> Dict[str, Any]:
    states = case["states"]
    expected = case["expected"]
    events = trace.get("events") or []
    transcript = trace.get("transcript") or []

    council_end = next((d for n, d in events if n == "council_end"), None)
    council_errors = [d for n, d in events if n == "council_error"]
    protocol_errors = [d for n, d in events if n == "moderator_protocol_error"]
    tool_results = [d for n, d in events if n == "moderator_tool_result"]
    moderator_actions = [d for n, d in events if n == "moderator_action"]

    completed = (council_end is not None) and (len(council_errors) == 0)
    impacts = council_end.get("impacts") if council_end else None
    cls = compute_classification_metrics(states, expected, impacts)

    # Tool validity
    total_tools = len(tool_results)
    ok_tools = sum(1 for r in tool_results if r.get("ok") is True)
    tool_validity = (ok_tools / total_tools) if total_tools else 0.0

    # Phases & participation
    phases = list(dict.fromkeys(e.get("kind") for e in transcript if e.get("kind")))
    declared_states = {e.get("state") for e in transcript if e.get("kind") == "declaration"}
    all_declared = declared_states == set(states)

    if case.get("expect_short_verdict"):
        # For neutral-convergence case, either short verdict (declarations only) or full debate is valid,
        # but short verdict without wasted debate rounds gets a bonus in efficiency.
        required_phases_ok = all_declared and completed
        short_verdict_achieved = completed and (phases == ["declaration"])
    else:
        required_phases_ok = all_declared and {"declaration", "opening", "rebuttal"}.issubset(set(phases)) and completed
        short_verdict_achieved = False

    protocol_checks = [
        1.0 if completed else 0.0,
        1.0 if all_declared else 0.0,
        1.0 if required_phases_ok else 0.0,
        1.0 if len(protocol_errors) == 0 else 0.0,
        tool_validity,
    ]
    protocol_score = round(sum(protocol_checks) / len(protocol_checks), 4)

    # Cleanliness of public speeches & verdict summary
    speeches = [e.get("message") or "" for e in transcript]
    summary_text = (council_end.get("summary") or "") if council_end else ""
    all_texts = speeches + ([summary_text] if summary_text else [])

    empty_speeches = sum(1 for s in speeches if not s.strip())
    leaked_tags = sum(1 for t in all_texts if LEAKED_TAG_RE.search(t))
    markdown_junk = sum(1 for t in all_texts if MARKDOWN_JUNK_RE.search(t))
    truncated_speeches = sum(
        1 for s in speeches if s.strip() and not re.search(r'[.!?]["\')\]]?$', s.strip())
    )

    decl_entries = [e for e in transcript if e.get("kind") == "declaration"]
    decl_format_ok = sum(1 for e in decl_entries if DECLARATION_FORMAT_RE.search(e.get("message") or ""))
    decl_format_rate = (decl_format_ok / len(decl_entries)) if decl_entries else 0.0
    non_truncated_rate = (1.0 - truncated_speeches / len(speeches)) if speeches else 0.0

    cleanliness_checks = [
        1.0 if (speeches and empty_speeches == 0) else 0.0,
        1.0 if leaked_tags == 0 else 0.0,
        1.0 if markdown_junk == 0 else 0.0,
        decl_format_rate,
        non_truncated_rate,
    ]
    cleanliness_score = round(sum(cleanliness_checks) / len(cleanliness_checks), 4)

    # Composite automated score (0 to 10 scale)
    # Weighted: 45% impact accuracy/F1, 30% protocol compliance, 15% cleanliness, 10% completion
    auto_score = round(
        10.0 * (
            0.45 * cls["macro_f1"]
            + 0.30 * protocol_score
            + 0.15 * cleanliness_score
            + 0.10 * (1.0 if completed else 0.0)
        ),
        2,
    )

    return {
        "case_id": case["id"],
        "category": case["category"],
        "completed": completed,
        "error": council_errors[0].get("message") if council_errors else trace.get("exception"),
        "impact_accuracy": cls["accuracy"],
        "macro_f1": cls["macro_f1"],
        "exact_match": cls["exact_match"],
        "predicted_impacts": cls["predicted"],
        "per_state": cls["per_state"],
        "protocol_score": protocol_score,
        "cleanliness_score": cleanliness_score,
        "auto_score_10": auto_score,
        "phases_completed": phases,
        "short_verdict_achieved": short_verdict_achieved,
        "moderator_steps": len(moderator_actions),
        "tool_calls_total": total_tools,
        "tool_calls_ok": ok_tools,
        "tool_errors": [r.get("error") for r in tool_results if not r.get("ok")],
        "protocol_errors": len(protocol_errors),
        "speeches_count": len(speeches),
        "empty_speeches": empty_speeches,
        "truncated_speeches": truncated_speeches,
        "leaked_tags": leaked_tags,
        "markdown_junk": markdown_junk,
        "decl_format_rate": round(decl_format_rate, 4),
        "verdict_word_count": len(summary_text.split()) if summary_text else 0,
        "latency_sec": round(trace.get("latency_sec", 0.0), 2),
    }


def aggregate_pass_metrics(case_metrics: List[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(case_metrics)
    if n == 0:
        return {}
    return {
        "cases": n,
        "completion_rate": round(sum(1 for m in case_metrics if m["completed"]) / n, 4),
        "exact_match_rate": round(sum(1 for m in case_metrics if m["exact_match"]) / n, 4),
        "mean_impact_accuracy": round(sum(m["impact_accuracy"] for m in case_metrics) / n, 4),
        "mean_macro_f1": round(sum(m["macro_f1"] for m in case_metrics) / n, 4),
        "mean_protocol_score": round(sum(m["protocol_score"] for m in case_metrics) / n, 4),
        "mean_cleanliness_score": round(sum(m["cleanliness_score"] for m in case_metrics) / n, 4),
        "mean_auto_score_10": round(sum(m["auto_score_10"] for m in case_metrics) / n, 2),
        "total_tool_calls": sum(m["tool_calls_total"] for m in case_metrics),
        "total_tool_errors": sum(len(m["tool_errors"]) for m in case_metrics),
        "total_protocol_errors": sum(m["protocol_errors"] for m in case_metrics),
        "total_truncated_speeches": sum(m.get("truncated_speeches", 0) for m in case_metrics),
        "mean_latency_sec": round(sum(m["latency_sec"] for m in case_metrics) / n, 2),
        "total_latency_sec": round(sum(m["latency_sec"] for m in case_metrics), 2),
    }
