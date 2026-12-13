"""CLI runner for Policy-Depth & Moderator-Selection evaluation passes."""
import argparse
import asyncio
import csv
import datetime
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, Any, List, Optional

from app.http.sse_manager import SseManager
from app.providers import create_driver
from app.simulation.moderator_graph import LABELS
from app.simulation.orchestrator import CouncilOrchestrator
from evals.policy_cases import POLICY_EVAL_CASES
from evals.policy_metrics import score_policy_trace, aggregate_policy_pass


class RecordingSse(SseManager):
    def __init__(self):
        super().__init__()
        self.events: List[tuple] = []

    def broadcast(self, event: str, data: Any):
        if event not in ("agent_delta", "agent_reasoning_delta"):
            self.events.append((event, data))
        super().broadcast(event, data)


async def run_policy_case(
    case: Dict[str, Any],
    base_url: str,
    model: str,
    provider: str = "lmstudio",
    concurrency: int = 4,
    max_steps: int = 12,
    timeout_sec: float = 240.0,
) -> Dict[str, Any]:
    sse = RecordingSse()
    driver = create_driver(
        provider,
        model=model,
        baseUrl=base_url,
        timeout_ms=int(timeout_sec * 1000),
        stream_idle_timeout_ms=int(timeout_sec * 1000),
    )
    cfg = SimpleNamespace(
        council_states=list(case["states"]),
        panel_size=case["panel_size"],
        rebuttal_size=case["rebuttal_size"],
        moderator_max_steps=max_steps,
        council_concurrency=concurrency,
        user_round_control=False,
        round_summaries=False,
        llm_stream=True,
        show_reasoning=False,
    )
    orch = CouncilOrchestrator(cfg, driver, sse, enable_barrier=False)
    story = {
        "title": case["title"],
        "description": case["policy"],
        "summary": case["policy"],
        "source": "Policy Eval Harness",
        "url": "",
    }
    t0 = time.perf_counter()
    exc_text: Optional[str] = None
    ok = False
    try:
        ok = await asyncio.wait_for(orch.run_council(story), timeout=timeout_sec)
    except asyncio.TimeoutError:
        orch.cancel()
        exc_text = f"Timeout after {timeout_sec}s"
    except Exception as exc:
        exc_text = f"{type(exc).__name__}: {exc}"
    elapsed = time.perf_counter() - t0

    transcript = []
    if orch.last_graph_state and isinstance(orch.last_graph_state, dict):
        transcript = orch.last_graph_state.get("transcript") or []
    else:
        kinds = {label: kind for kind, label in LABELS.items()}
        for name, data in sse.events:
            if name == "agent":
                transcript.append({
                    "agent": data.get("agent"),
                    "state": data.get("state"),
                    "message": data.get("message"),
                    "round": data.get("round"),
                    "label": data.get("label"),
                    "kind": kinds.get(data.get("label")),
                })

    verdict = next((d for n, d in sse.events if n == "council_end"), None)
    trace = {
        "case": case,
        "model": model,
        "base_url": base_url,
        "provider": provider,
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "ok": ok,
        "exception": exc_text,
        "latency_sec": round(elapsed, 2),
        "transcript": transcript,
        "verdict": verdict,
        "events": sse.events,
    }
    trace["metrics"] = score_policy_trace(case, trace)
    return trace


async def run_policy_pass(
    pass_name: str,
    base_url: str,
    model: str,
    provider: str = "lmstudio",
    case_ids: Optional[List[str]] = None,
    concurrency: int = 4,
    notes: str = "",
) -> Path:
    if not pass_name or Path(pass_name).name != pass_name or pass_name == "..":
        raise ValueError("Use a single directory name for the evaluation pass")
    unknown = set(case_ids or []) - {c["id"] for c in POLICY_EVAL_CASES}
    if unknown:
        raise ValueError(f"Unknown policy cases: {sorted(unknown)}")

    out_dir = Path("evals") / "policy_results" / pass_name
    traces_dir = out_dir / "traces"
    out_dir.mkdir(parents=True, exist_ok=False)
    traces_dir.mkdir()

    selected = [c for c in POLICY_EVAL_CASES if not case_ids or c["id"] in case_ids]
    all_metrics: List[Dict[str, Any]] = []

    print(f"=== Policy Eval Pass: {pass_name} | model={model} | cases={len(selected)} (8 states -> panel 4 -> rebuttal 3) ===")
    for idx, case in enumerate(selected, 1):
        print(f"[{idx}/{len(selected)}] Running {case['id']}...", flush=True)
        trace = await run_policy_case(
            case, base_url=base_url, model=model, provider=provider, concurrency=concurrency
        )
        m = trace["metrics"]
        all_metrics.append(m)
        (traces_dir / f"{case['id']}.json").write_text(
            json.dumps(trace, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(
            f"    done in {m['latency_sec']}s | ok={m['completed']} | "
            f"agent={m['agent_score_10']}/10 (ground={m['policy_grounding_rate']:.2f}, stance={m['clear_stance_rate']:.2f}, unassessed={m['core_unassessed_rate']:.2f}) | "
            f"mod={m['moderator_score_10']}/10 (sel_prec={m['selection_precision']:.2f}, mandate={m['mandate_specificity']:.2f}, sel={m['selected_opening']})",
            flush=True,
        )

    summary = {
        "pass": pass_name,
        "model": model,
        "base_url": base_url,
        "provider": provider,
        "notes": notes,
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "aggregate": aggregate_policy_pass(all_metrics),
        "cases": all_metrics,
    }
    (out_dir / "metrics.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    fields = [
        "case_id", "completed", "agent_score_10", "moderator_score_10", "overall_auto_10",
        "policy_grounding_rate", "sector_specificity_rate", "clear_stance_rate",
        "core_unassessed_rate", "cross_engagement_rate", "completeness_rate",
        "selection_precision", "low_exposure_avoidance", "mandate_specificity",
        "verdict_score", "protocol_score", "truncated_speeches", "latency_sec", "error",
    ]
    with (out_dir / "metrics.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(all_metrics)

    print(f"=== Pass {pass_name} Aggregate ===")
    print(json.dumps(summary["aggregate"], indent=2))
    return out_dir


def inspect_policy_pass(pass_name: str):
    traces_dir = Path("evals") / "policy_results" / pass_name / "traces"
    for p in sorted(traces_dir.glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        m = d["metrics"]
        mandates = [ev[1] for ev in d["events"] if ev[0] == "system"]
        print("=" * 92)
        print(
            f"CASE: {d['case']['id']} | latency={d['latency_sec']}s | "
            f"agent={m['agent_score_10']}/10 | mod={m['moderator_score_10']}/10 | overall={m['overall_auto_10']}/10"
        )
        print(f"  CORE_AFFECTED: {d['case']['core_affected']} | LOW_EXPOSURE: {d['case']['low_exposure']}")
        print(f"  SELECTED_OPENING: {m['selected_opening']} (prec={m['selection_precision']:.2f}) | REBUTTAL: {m['selected_rebuttal']}")
        for md in mandates:
            print(f"  [MANDATE r{md.get('round')}] {md.get('message')}")
        print("  VERDICT:", json.dumps(d["verdict"], ensure_ascii=False))
        for e in d["transcript"]:
            print(f"    [{e.get('kind')}] {e.get('state')}: {e.get('message')}")


def main():
    parser = argparse.ArgumentParser(description="Run Policy-Depth & Moderator-Selection eval pass")
    parser.add_argument("--pass-name", required=True)
    parser.add_argument("--base-url", default="http://localhost:1234/v1")
    parser.add_argument("--model", default="google/gemma-4-e4b")
    parser.add_argument("--provider", default="lmstudio")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--cases", nargs="+", default=None)
    parser.add_argument("--notes", default="")
    parser.add_argument("--inspect", action="store_true")
    args = parser.parse_args()
    if args.inspect:
        inspect_policy_pass(args.pass_name)
    else:
        asyncio.run(run_policy_pass(
            pass_name=args.pass_name,
            base_url=args.base_url,
            model=args.model,
            provider=args.provider,
            case_ids=args.cases,
            concurrency=args.concurrency,
            notes=args.notes,
        ))


if __name__ == "__main__":
    main()
