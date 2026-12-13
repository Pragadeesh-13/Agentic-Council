"""CLI runner for executing Agentic Council evaluation passes against a live LLM."""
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
from evals.cases import EVAL_CASES
from evals.metrics import score_trace, aggregate_pass_metrics


class RecordingSse(SseManager):
    def __init__(self):
        super().__init__()
        self.events: List[tuple] = []

    def broadcast(self, event: str, data: Any):
        # Omit noisy per-token deltas from saved trace to keep files readable; keep counts/finals
        if event not in ("agent_delta", "agent_reasoning_delta"):
            self.events.append((event, data))
        super().broadcast(event, data)


async def run_single_case(
    case: Dict[str, Any],
    base_url: str,
    model: str,
    provider: str = "lmstudio",
    concurrency: int = 4,
    max_steps: int = 12,
    timeout_sec: float = 180.0,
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
        panel_size=min(4, len(case["states"])),
        rebuttal_size=min(3, len(case["states"])),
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
        "source": "Eval Harness",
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
        # Fallback: reconstruct from agent SSE events if graph errored mid-run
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
    metrics = score_trace(case, trace)
    trace["metrics"] = metrics
    return trace


async def run_pass(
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
    unknown = set(case_ids or []) - {case["id"] for case in EVAL_CASES}
    if unknown:
        raise ValueError(f"Unknown evaluation cases: {sorted(unknown)}")
    out_dir = Path("evals") / "results" / pass_name
    traces_dir = out_dir / "traces"
    out_dir.mkdir(parents=True, exist_ok=False)
    traces_dir.mkdir()

    selected = [c for c in EVAL_CASES if not case_ids or c["id"] in case_ids]
    all_metrics: List[Dict[str, Any]] = []

    print(f"=== Starting eval pass: {pass_name} | model={model} | url={base_url} | cases={len(selected)} ===")
    for idx, case in enumerate(selected, 1):
        print(f"[{idx}/{len(selected)}] Running {case['id']} ({case['category']})...", flush=True)
        trace = await run_single_case(
            case, base_url=base_url, model=model, provider=provider, concurrency=concurrency
        )
        m = trace["metrics"]
        all_metrics.append(m)
        (traces_dir / f"{case['id']}.json").write_text(
            json.dumps(trace, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(
            f"    done in {m['latency_sec']}s | completed={m['completed']} | "
            f"acc={m['impact_accuracy']:.2f} | f1={m['macro_f1']:.2f} | "
            f"proto={m['protocol_score']:.2f} | clean={m['cleanliness_score']:.2f} | "
            f"auto={m['auto_score_10']}/10 | err={m['error']}",
            flush=True,
        )

    summary = {
        "pass": pass_name,
        "model": model,
        "base_url": base_url,
        "provider": provider,
        "notes": notes,
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "aggregate": aggregate_pass_metrics(all_metrics),
        "cases": all_metrics,
    }
    (out_dir / "metrics.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    csv_fields = [
        "case_id", "category", "completed", "impact_accuracy", "macro_f1", "exact_match",
        "protocol_score", "cleanliness_score", "auto_score_10", "moderator_steps",
        "tool_calls_total", "tool_calls_ok", "protocol_errors", "leaked_tags",
        "markdown_junk", "decl_format_rate", "short_verdict_achieved", "latency_sec", "error",
    ]
    with (out_dir / "metrics.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=csv_fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(all_metrics)

    agg = summary["aggregate"]
    print(f"=== Pass {pass_name} Aggregate ===")
    print(json.dumps(agg, indent=2))
    return out_dir


def main():
    parser = argparse.ArgumentParser(description="Run an Agentic Council evaluation pass")
    parser.add_argument("--pass-name", required=True, help="New pass directory name, e.g. pass-04-local")
    parser.add_argument("--base-url", default="http://localhost:1234/v1")
    parser.add_argument("--model", default="google/gemma-4-e4b")
    parser.add_argument("--provider", default="lmstudio")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--cases", nargs="+", default=None)
    parser.add_argument("--notes", default="")
    args = parser.parse_args()
    asyncio.run(run_pass(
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
