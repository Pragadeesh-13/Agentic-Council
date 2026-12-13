"""Automated Agent-Quality and Moderator-Selection metrics for realistic policy debates."""
import re
from typing import Dict, List, Any

from evals.policy_cases import STATE_SECTOR_KEYWORDS

LEAKED_TAG_RE = re.compile(r"</?(?:thought|think|speech|rebuttal|reply|opening|answer|public)\b[^>]*>", re.I)
STANCE_RE = re.compile(
    r"\b(?:POSITIVE|NEGATIVE|MIXED|CONDITIONAL|NEUTRAL|SUPPORT|OPPOSE|CONCERN|BENEFIT|HARM|RISK|BURDEN)\b",
    re.I,
)
UNASSESSED_RE = re.compile(r"^\s*(?:Impact\s*:\s*)?UNASSESSED\b", re.I)


def _count_term_hits(text: str, terms: List[str]) -> int:
    low = (text or "").lower()
    return sum(1 for t in terms if t.lower() in low)


def _is_truncated(text: str) -> bool:
    s = (text or "").strip()
    if not s:
        return True
    return not bool(re.search(r'[.!?]["\')\]]?$', s))


def score_policy_trace(case: Dict[str, Any], trace: Dict[str, Any]) -> Dict[str, Any]:
    states = case["states"]
    core_affected = set(case["core_affected"])
    low_exposure = set(case["low_exposure"])
    policy_terms = case["policy_terms"]

    events = trace.get("events") or []
    transcript = trace.get("transcript") or []

    council_end = next((d for n, d in events if n == "council_end"), None)
    council_errors = [d for n, d in events if n == "council_error"]
    protocol_errors = [d for n, d in events if n == "moderator_protocol_error"]
    tool_results = [d for n, d in events if n == "moderator_tool_result"]
    moderator_actions = [d for n, d in events if n == "moderator_action"]
    panel_selected_ev = next((d for n, d in events if n == "panel_selected"), None)
    rebuttal_selected_ev = next((d for n, d in events if n == "rebuttal_selected"), None)
    system_mandates = [d for n, d in events if n == "system"]

    completed = (council_end is not None) and (len(council_errors) == 0)

    declarations = [e for e in transcript if e.get("kind") == "declaration"]
    openings = [e for e in transcript if e.get("kind") == "opening"]
    rebuttals = [e for e in transcript if e.get("kind") == "rebuttal"]
    debate_speeches = openings + rebuttals + [e for e in transcript if e.get("kind") == "reply"]
    all_speeches = [e for e in transcript if e.get("message")]

    # --- 1. AGENT QUALITY METRICS ---
    # Policy grounding: >= 2 distinct policy terms in debate speeches, >= 1 in declarations
    decl_grounded = sum(1 for e in declarations if _count_term_hits(e.get("message", ""), policy_terms) >= 1)
    debate_grounded = sum(1 for e in debate_speeches if _count_term_hits(e.get("message", ""), policy_terms) >= 2)
    total_grounded = decl_grounded + debate_grounded
    policy_grounding_rate = (total_grounded / len(all_speeches)) if all_speeches else 0.0

    # Sector specificity: speech connects policy to the state's own economic sectors
    sector_hits = sum(
        1 for e in all_speeches
        if _count_term_hits(e.get("message", ""), STATE_SECTOR_KEYWORDS.get(e.get("state", ""), [])) >= 1
    )
    sector_specificity_rate = (sector_hits / len(all_speeches)) if all_speeches else 0.0

    # Clear stand in declarations (and penalize core-affected states copping out with UNASSESSED)
    clear_stands = sum(
        1 for e in declarations
        if STANCE_RE.search(e.get("message", "")) and not UNASSESSED_RE.search(e.get("message", ""))
    )
    clear_stance_rate = (clear_stands / len(declarations)) if declarations else 0.0

    core_decls = [e for e in declarations if e.get("state") in core_affected]
    core_unassessed = sum(1 for e in core_decls if UNASSESSED_RE.search(e.get("message", "")))
    core_unassessed_rate = (core_unassessed / len(core_decls)) if core_decls else 0.0

    # Cross-engagement in openings & rebuttals (mentions another participating state)
    engaged = 0
    for e in debate_speeches:
        own = e.get("state", "")
        msg = e.get("message", "")
        if any(other != own and other.lower() in msg.lower() for other in states):
            engaged += 1
    cross_engagement_rate = (engaged / len(debate_speeches)) if debate_speeches else 0.0

    # Completeness & cleanliness
    truncated = sum(1 for e in all_speeches if _is_truncated(e.get("message", "")))
    leaked_tags = sum(1 for e in all_speeches if LEAKED_TAG_RE.search(e.get("message", "")))
    completeness_rate = (1.0 - (truncated + leaked_tags) / max(1, len(all_speeches))) if all_speeches else 0.0
    completeness_rate = max(0.0, completeness_rate)

    agent_score_10 = round(
        10.0 * (
            0.30 * policy_grounding_rate
            + 0.20 * sector_specificity_rate
            + 0.20 * clear_stance_rate
            + 0.15 * cross_engagement_rate
            + 0.15 * completeness_rate
        ),
        2,
    )

    # --- 2. MODERATOR QUALITY METRICS ---
    selected_opening = (panel_selected_ev or {}).get("selected") or [e.get("state") for e in openings]
    selected_rebuttal = (rebuttal_selected_ev or {}).get("rebuttal_panel") or [e.get("state") for e in rebuttals]

    # Selection precision: how well did the moderator advance core_affected states and bench low_exposure?
    if selected_opening:
        core_selected = sum(1 for s in selected_opening if s in core_affected)
        low_selected = sum(1 for s in selected_opening if s in low_exposure)
        selection_precision = core_selected / len(selected_opening)
        low_exposure_avoidance = 1.0 - (low_selected / len(selected_opening))
    else:
        core_selected = 0
        low_selected = 0
        selection_precision = 0.0
        low_exposure_avoidance = 0.0

    # Mandate specificity: do opening + rebuttal mandates cite policy terms AND state names?
    debate_mandates = [m.get("message", "") for m in system_mandates if (m.get("round") or 0) >= 1]
    mandate_scores = []
    for mtxt in debate_mandates:
        has_policy = _count_term_hits(mtxt, policy_terms) >= 1
        has_state = any(s.lower() in mtxt.lower() for s in states)
        mandate_scores.append((0.6 if has_policy else 0.0) + (0.4 if has_state else 0.0))
    mandate_specificity = (sum(mandate_scores) / len(mandate_scores)) if mandate_scores else 0.0

    # Verdict quality: completed, references policy terms, cites affected states, non-empty impacts
    verdict_summary = (council_end or {}).get("summary") or ""
    verdict_impacts = (council_end or {}).get("impacts") or {}
    verdict_has_policy = _count_term_hits(verdict_summary, policy_terms) >= 2
    verdict_has_states = sum(1 for s in states if s.lower() in verdict_summary.lower()) >= 2
    verdict_has_impacts = bool(verdict_impacts.get("positive") or verdict_impacts.get("negative"))
    verdict_score = (
        (0.4 if verdict_has_policy else 0.0)
        + (0.3 if verdict_has_states else 0.0)
        + (0.3 if verdict_has_impacts else 0.0)
    ) if completed else 0.0

    # Protocol compliance
    total_tools = len(tool_results)
    ok_tools = sum(1 for r in tool_results if r.get("ok") is True)
    tool_validity = (ok_tools / total_tools) if total_tools else 0.0
    all_declared = {e.get("state") for e in declarations} == set(states)
    phases = list(dict.fromkeys(e.get("kind") for e in transcript if e.get("kind")))
    protocol_ok = completed and all_declared and {"declaration", "opening", "rebuttal"}.issubset(set(phases))
    protocol_score = round(
        (0.4 if protocol_ok else 0.0)
        + (0.3 * tool_validity)
        + (0.3 if len(protocol_errors) == 0 else 0.0),
        4,
    )

    moderator_score_10 = round(
        10.0 * (
            0.35 * selection_precision
            + 0.15 * low_exposure_avoidance
            + 0.20 * mandate_specificity
            + 0.15 * verdict_score
            + 0.15 * protocol_score
        ),
        2,
    )

    overall_auto_10 = round(0.5 * agent_score_10 + 0.5 * moderator_score_10, 2)

    return {
        "case_id": case["id"],
        "completed": completed,
        "error": council_errors[0].get("message") if council_errors else trace.get("exception"),
        "agent_score_10": agent_score_10,
        "moderator_score_10": moderator_score_10,
        "overall_auto_10": overall_auto_10,
        "policy_grounding_rate": round(policy_grounding_rate, 4),
        "sector_specificity_rate": round(sector_specificity_rate, 4),
        "clear_stance_rate": round(clear_stance_rate, 4),
        "core_unassessed_rate": round(core_unassessed_rate, 4),
        "cross_engagement_rate": round(cross_engagement_rate, 4),
        "completeness_rate": round(completeness_rate, 4),
        "truncated_speeches": truncated,
        "selected_opening": selected_opening,
        "selected_rebuttal": selected_rebuttal,
        "selection_precision": round(selection_precision, 4),
        "low_exposure_avoidance": round(low_exposure_avoidance, 4),
        "mandate_specificity": round(mandate_specificity, 4),
        "verdict_score": round(verdict_score, 4),
        "protocol_score": protocol_score,
        "tool_calls_total": total_tools,
        "tool_errors": [r.get("error") for r in tool_results if not r.get("ok")],
        "phases_completed": phases,
        "latency_sec": round(trace.get("latency_sec", 0.0), 2),
    }


def aggregate_policy_pass(case_metrics: List[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(case_metrics)
    if not n:
        return {}
    return {
        "cases": n,
        "completion_rate": round(sum(1 for m in case_metrics if m["completed"]) / n, 4),
        "mean_agent_score_10": round(sum(m["agent_score_10"] for m in case_metrics) / n, 2),
        "mean_moderator_score_10": round(sum(m["moderator_score_10"] for m in case_metrics) / n, 2),
        "mean_overall_auto_10": round(sum(m["overall_auto_10"] for m in case_metrics) / n, 2),
        "mean_policy_grounding": round(sum(m["policy_grounding_rate"] for m in case_metrics) / n, 4),
        "mean_sector_specificity": round(sum(m["sector_specificity_rate"] for m in case_metrics) / n, 4),
        "mean_clear_stance": round(sum(m["clear_stance_rate"] for m in case_metrics) / n, 4),
        "mean_core_unassessed": round(sum(m["core_unassessed_rate"] for m in case_metrics) / n, 4),
        "mean_cross_engagement": round(sum(m["cross_engagement_rate"] for m in case_metrics) / n, 4),
        "mean_selection_precision": round(sum(m["selection_precision"] for m in case_metrics) / n, 4),
        "mean_mandate_specificity": round(sum(m["mandate_specificity"] for m in case_metrics) / n, 4),
        "total_truncated_speeches": sum(m["truncated_speeches"] for m in case_metrics),
        "total_tool_errors": sum(len(m["tool_errors"]) for m in case_metrics),
        "mean_latency_sec": round(sum(m["latency_sec"] for m in case_metrics) / n, 2),
    }
