"""Generate cross-pass comparison report for Policy-Depth & Moderator-Selection evals."""
import json
from pathlib import Path
from typing import List, Dict, Any


def build_policy_comparison(results_root: Path = Path("evals/policy_results")) -> Path:
    passes: List[Dict[str, Any]] = []
    if results_root.exists():
        for pdir in sorted(results_root.iterdir()):
            mfile = pdir / "metrics.json"
            if not pdir.is_dir() or not mfile.exists():
                continue
            data = json.loads(mfile.read_text(encoding="utf-8"))
            jfile = pdir / "judge.json"
            if jfile.exists():
                data["judge"] = json.loads(jfile.read_text(encoding="utf-8"))
            passes.append(data)

    rows = []
    for p in passes:
        agg = p.get("aggregate", {})
        j_agg = (p.get("judge") or {}).get("aggregate", {})
        rows.append({
            "pass": p["pass"],
            "notes": p.get("notes", ""),
            "completion_rate": agg.get("completion_rate", 0.0),
            "mean_agent_score_10": agg.get("mean_agent_score_10", 0.0),
            "mean_moderator_score_10": agg.get("mean_moderator_score_10", 0.0),
            "mean_overall_auto_10": agg.get("mean_overall_auto_10", 0.0),
            "mean_policy_grounding": agg.get("mean_policy_grounding", 0.0),
            "mean_clear_stance": agg.get("mean_clear_stance", 0.0),
            "mean_core_unassessed": agg.get("mean_core_unassessed", 0.0),
            "mean_selection_precision": agg.get("mean_selection_precision", 0.0),
            "mean_mandate_specificity": agg.get("mean_mandate_specificity", 0.0),
            "judge_agent_10": j_agg.get("mean_agent_judge_10"),
            "judge_moderator_10": j_agg.get("mean_moderator_judge_10"),
            "judge_overall_10": j_agg.get("mean_overall_10"),
            "mean_latency_sec": agg.get("mean_latency_sec", 0.0),
        })

    (results_root / "comparison.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")

    md = [
        "# Agentic Council — Policy-Depth & Moderator-Selection Evaluation",
        "",
        "Model: `google/gemma-4-e4b` via `http://localhost:1234/v1` · 5 realistic national policy bills · 8 states → top-4 opening panel → top-3 rebuttals.",
        "",
        "| Pass | Agent Auto | Mod Auto | Policy Grounding | Clear Stand | Core Unassessed | Selection Prec | Mandate Spec | Judge Agent | Judge Mod | Judge Overall | Avg Latency |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        ja = f"{r['judge_agent_10']:.2f}" if r["judge_agent_10"] is not None else "—"
        jm = f"{r['judge_moderator_10']:.2f}" if r["judge_moderator_10"] is not None else "—"
        jo = f"{r['judge_overall_10']:.2f}" if r["judge_overall_10"] is not None else "—"
        md.append(
            f"| `{r['pass']}` | **{r['mean_agent_score_10']:.2f}** | **{r['mean_moderator_score_10']:.2f}** | "
            f"{r['mean_policy_grounding']*100:.1f}% | {r['mean_clear_stance']*100:.1f}% | "
            f"{r['mean_core_unassessed']*100:.1f}% | {r['mean_selection_precision']*100:.1f}% | "
            f"{r['mean_mandate_specificity']*100:.1f}% | {ja} | {jm} | **{jo}** | {r['mean_latency_sec']:.1f}s |"
        )

    out = results_root / "COMPARISON.md"
    out.write_text("\n".join(md) + "\n", encoding="utf-8")
    return out


if __name__ == "__main__":
    p = build_policy_comparison()
    print(f"Wrote {p}")
