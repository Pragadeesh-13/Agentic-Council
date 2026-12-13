"""Generate cross-pass comparison reports and interactive HTML chart."""
import json
from pathlib import Path
from typing import List, Dict, Any


def load_passes(results_root: Path = Path("evals/results")) -> List[Dict[str, Any]]:
    passes = []
    if not results_root.exists():
        return passes
    for pdir in sorted(results_root.iterdir()):
        mfile = pdir / "metrics.json"
        if not pdir.is_dir() or not mfile.exists():
            continue
        data = json.loads(mfile.read_text(encoding="utf-8"))
        jfile = pdir / "judge.json"
        if jfile.exists():
            data["judge"] = json.loads(jfile.read_text(encoding="utf-8"))
        passes.append(data)
    return passes


def build_comparison(results_root: Path = Path("evals/results")) -> Path:
    passes = load_passes(results_root)
    rows = []
    for p in passes:
        agg = p.get("aggregate", {})
        j_agg = (p.get("judge") or {}).get("aggregate", {})
        rows.append({
            "pass": p["pass"],
            "notes": p.get("notes", ""),
            "completion_rate": agg.get("completion_rate", 0.0),
            "exact_match_rate": agg.get("exact_match_rate", 0.0),
            "mean_impact_accuracy": agg.get("mean_impact_accuracy", 0.0),
            "mean_macro_f1": agg.get("mean_macro_f1", 0.0),
            "mean_protocol_score": agg.get("mean_protocol_score", 0.0),
            "mean_cleanliness_score": agg.get("mean_cleanliness_score", 0.0),
            "mean_auto_score_10": agg.get("mean_auto_score_10", 0.0),
            "mean_judge_score_10": j_agg.get("mean_overall_10"),
            "total_tool_errors": agg.get("total_tool_errors", 0),
            "mean_latency_sec": agg.get("mean_latency_sec", 0.0),
        })

    (results_root / "comparison.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")

    # Markdown report
    md = [
        "# Agentic Council — Pass-by-Pass Evaluation Comparison",
        "",
        "Model: `google/gemma-4-e4b` via `http://localhost:1234/v1` (LangGraph + FastAPI).",
        "",
        "| Pass | Completion | Exact Match | Impact Acc | Macro-F1 | Protocol | Cleanliness | Auto Score (/10) | Judge Score (/10) | Tool Errors | Avg Latency (s) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        js = f"{r['mean_judge_score_10']:.2f}" if r["mean_judge_score_10"] is not None else "—"
        md.append(
            f"| `{r['pass']}` | {r['completion_rate']*100:.0f}% | {r['exact_match_rate']*100:.0f}% | "
            f"{r['mean_impact_accuracy']*100:.1f}% | {r['mean_macro_f1']:.3f} | "
            f"{r['mean_protocol_score']*100:.1f}% | {r['mean_cleanliness_score']*100:.1f}% | "
            f"**{r['mean_auto_score_10']:.2f}** | **{js}** | {r['total_tool_errors']} | {r['mean_latency_sec']:.1f} |"
        )
    if len(rows) >= 2:
        first, last = rows[0], rows[-1]
        md.extend([
            "",
            "## Net Improvement (First Pass → Final Pass)",
            f"- **Auto Score**: {first['mean_auto_score_10']:.2f} → **{last['mean_auto_score_10']:.2f}** ({last['mean_auto_score_10'] - first['mean_auto_score_10']:+.2f})",
            f"- **Impact Accuracy**: {first['mean_impact_accuracy']*100:.1f}% → **{last['mean_impact_accuracy']*100:.1f}%** ({(last['mean_impact_accuracy'] - first['mean_impact_accuracy'])*100:+.1f} pp)",
            f"- **Macro-F1**: {first['mean_macro_f1']:.3f} → **{last['mean_macro_f1']:.3f}** ({last['mean_macro_f1'] - first['mean_macro_f1']:+.3f})",
            f"- **Exact Match Rate**: {first['exact_match_rate']*100:.0f}% → **{last['exact_match_rate']*100:.0f}%**",
            f"- **Cleanliness**: {first['mean_cleanliness_score']*100:.1f}% → **{last['mean_cleanliness_score']*100:.1f}%**",
            f"- **Tool Errors**: {first['total_tool_errors']} → **{last['total_tool_errors']}**",
        ])
        if first["mean_judge_score_10"] is not None and last["mean_judge_score_10"] is not None:
            md.append(
                f"- **Eval Judge Score**: {first['mean_judge_score_10']:.2f} → **{last['mean_judge_score_10']:.2f}** "
                f"({last['mean_judge_score_10'] - first['mean_judge_score_10']:+.2f})"
            )

    md_path = results_root / "COMPARISON.md"
    md_path.write_text("\n".join(md) + "\n", encoding="utf-8")

    # Self-contained SVG HTML chart (zero external CDN dependencies)
    chart_html = _render_html_chart(rows)
    chart_path = results_root / "comparison-chart.html"
    chart_path.write_text(chart_html, encoding="utf-8")
    return chart_path


def _render_html_chart(rows: List[Dict[str, Any]]) -> str:
    width, height = 760, 420
    pad_l, pad_r, pad_t, pad_b = 64, 30, 56, 78
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    n = max(1, len(rows))

    def x_pos(i: int) -> float:
        if n == 1:
            return pad_l + plot_w / 2
        return pad_l + (i / (n - 1)) * plot_w

    def y_pos(val_0_to_10: float) -> float:
        clamped = max(0.0, min(10.0, val_0_to_10))
        return pad_t + plot_h * (1.0 - clamped / 10.0)

    series = [
        ("Auto Score (/10)", "#2563eb", [r["mean_auto_score_10"] for r in rows]),
        ("Eval Judge (/10)", "#16a34a", [r["mean_judge_score_10"] if r["mean_judge_score_10"] is not None else 0.0 for r in rows]),
        ("Impact Acc (x10)", "#d97706", [round(r["mean_impact_accuracy"] * 10.0, 2) for r in rows]),
        ("Cleanliness (x10)", "#9333ea", [round(r["mean_cleanliness_score"] * 10.0, 2) for r in rows]),
    ]

    grid_lines = []
    for tick in (0, 2, 4, 6, 8, 10):
        y = y_pos(tick)
        grid_lines.append(
            f'<line x1="{pad_l}" y1="{y:.1f}" x2="{width - pad_r}" y2="{y:.1f}" stroke="#e2e8f0" stroke-width="1"/>'
            f'<text x="{pad_l - 10}" y="{y + 4:.1f}" text-anchor="end" font-size="11" fill="#475569">{tick}</text>'
        )

    x_labels = []
    for i, r in enumerate(rows):
        x = x_pos(i)
        x_labels.append(
            f'<text x="{x:.1f}" y="{height - pad_b + 22}" text-anchor="middle" font-size="11" font-weight="600" fill="#1e293b">{r["pass"]}</text>'
        )

    svg_series = []
    legend_items = []
    for s_idx, (label, color, vals) in enumerate(series):
        pts = " ".join(f"{x_pos(i):.1f},{y_pos(v):.1f}" for i, v in enumerate(vals))
        if len(vals) > 1:
            svg_series.append(f'<polyline fill="none" stroke="{color}" stroke-width="2.5" points="{pts}"/>')
        for i, v in enumerate(vals):
            cx, cy = x_pos(i), y_pos(v)
            svg_series.append(
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4.5" fill="{color}" stroke="#ffffff" stroke-width="1.5"/>'
                f'<text x="{cx:.1f}" y="{cy - 9:.1f}" text-anchor="middle" font-size="10" font-weight="600" fill="{color}">{v:.2f}</text>'
            )
        lx = pad_l + s_idx * 170
        legend_items.append(
            f'<rect x="{lx}" y="18" width="12" height="12" rx="2" fill="{color}"/>'
            f'<text x="{lx + 18}" y="28" font-size="11.5" fill="#334155">{label}</text>'
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>Agentic Council — Pass-by-Pass Eval Progression</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #f8fafc; color: #0f172a; margin: 0; padding: 24px; }}
  .card {{ max-width: 820px; margin: 0 auto; background: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 20px 24px; box-shadow: 0 1px 3px rgba(0,0,0,0.06); }}
  h1 {{ font-size: 18px; margin: 0 0 4px 0; }}
  p.sub {{ font-size: 12.5px; color: #64748b; margin: 0 0 14px 0; }}
</style>
</head>
<body>
<div class="card">
  <h1>Agentic Council — Pass-by-Pass Evaluation Progression</h1>
  <p class="sub">Model: google/gemma-4-e4b @ http://localhost:1234/v1 · LangGraph + FastAPI · 6-case benchmark</p>
  <svg viewBox="0 0 {width} {height}" width="100%" height="auto" xmlns="http://www.w3.org/2000/svg">
    {''.join(legend_items)}
    {''.join(grid_lines)}
    <line x1="{pad_l}" y1="{pad_t}" x2="{pad_l}" y2="{height - pad_b}" stroke="#94a3b8" stroke-width="1.2"/>
    <line x1="{pad_l}" y1="{height - pad_b}" x2="{width - pad_r}" y2="{height - pad_b}" stroke="#94a3b8" stroke-width="1.2"/>
    {''.join(x_labels)}
    {''.join(svg_series)}
  </svg>
</div>
</body>
</html>
"""


if __name__ == "__main__":
    p = build_comparison()
    print(f"Wrote comparison report and chart to {p}")
