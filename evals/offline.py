"""Controlled fault injection and simulated-I/O scheduling; never model-quality evidence."""
import asyncio
import json
import time

from app.config import Settings
from app.http.sse_manager import SseManager
from app.providers.mock_driver import MockDriver
from app.simulation.orchestrator import CouncilOrchestrator
from .metrics import measure

SCENARIOS = {
    "invalid_arguments": "completed", "premature_verdict": "completed",
    "budget_exhaustion": "failed", "missing_native_tools": "failed",
    "provider_failure": "failed", "user_round_gates": "completed",
    "cancel_while_paused": "cancelled",
}


class FixtureDriver(MockDriver):
    def __init__(self, case, scenario, delay_ms):
        super().__init__()
        self.case, self.scenario, self.delay = case, scenario, delay_ms/1000
        self.decisions = 0
        self.requests = 0

    async def complete_tools(self, messages, tools, max_tokens=4096):
        self.requests += 1
        index = self.decisions
        self.decisions += 1
        if self.scenario == "missing_native_tools":
            return {"role": "assistant", "content": "A textual tool is not a native tool call.", "tool_calls": []}
        invalid = self.scenario == "budget_exhaustion" or (self.scenario == "invalid_arguments" and index == 0)
        if invalid:
            name, args = "run_council", {"kind": "declaration", "states": ["Unconfigured state"], "mandate": "Invalid participant"}
        elif self.scenario == "premature_verdict" and index == 0:
            name, args = "publish_verdict", {"summary": "Premature verdict", "positive": [], "negative": []}
        else:
            offset = int(self.scenario in {"invalid_arguments", "premature_verdict"})
            step = index - offset
            states = self.case["states"]
            phases = [("declaration", states), ("opening", states[:3]),
                      ("rebuttal", states[:2]), ("reply", states[:1])]
            if step < len(phases):
                kind, participants = phases[step]
                name, args = "run_council", {"kind": kind, "states": participants, "mandate": "Discuss the stipulated policy effects."}
            else:
                name, args = "publish_verdict", {"summary": "Fixture synthesis for scheduling evaluation only.",
                    "positive": [s for s, label in self.case["expected"].items() if label == "positive"],
                    "negative": [s for s, label in self.case["expected"].items() if label == "negative"]}
        return {"role": "assistant", "content": None, "tool_calls": [{"id": f"fixture_{index}", "type": "function",
                 "function": {"name": name, "arguments": json.dumps(args)}}]}

    async def complete(self, messages, max_tokens=4096, **options):
        self.requests += 1
        is_delegate = "representative" in messages[0]["content"].lower()
        if is_delegate:
            if self.scenario == "provider_failure":
                raise RuntimeError("Injected offline provider failure")
            # This is deliberately a synthetic service delay, not a production timer.
            await asyncio.sleep(self.delay)
        return await super().complete(messages, max_tokens, **options)

    async def stream(self, messages, max_tokens=4096, on_delta=None, **options):
        result = await self.complete(messages, max_tokens)
        if on_delta:
            on_delta(result)
        return result


async def evaluate(case, *, scenario="normal", trial=0, concurrency=4, delay_ms=15, timeout=10):
    driver = FixtureDriver(case, scenario, delay_ms)
    config = Settings(council_states=case["states"], council_concurrency=concurrency,
                      moderator_max_steps=8, llm_stream=True, show_reasoning=False,
                      user_round_control=scenario in {"user_round_gates", "cancel_while_paused"})
    sse = SseManager()
    orch = CouncilOrchestrator(config, driver, sse)
    events, gate_checks = [], []
    started = time.perf_counter()
    first_delta = False
    cancel_at = None

    def record(name, data):
        nonlocal first_delta, cancel_at
        elapsed = (time.perf_counter()-started)*1000
        if name == "agent_delta":
            if not first_delta and data.get("delta", "").strip():
                events.append({"name": "first_public_delta", "t_ms": elapsed, "data": {}})
                first_delta = True
            return
        if name in {"agent_reasoning_delta", "status"}:
            return
        events.append({"name": name, "t_ms": elapsed, "data": {k: v for k, v in data.items() if k != "reasoning"}})
        if name == "round_ready":
            gate_checks.append(not orch.mark_round_begun(data["round"]+99)["ok"] and not orch._round_start_event.is_set())
            if scenario == "cancel_while_paused":
                cancel_at = time.perf_counter()
                asyncio.get_running_loop().call_soon(orch.cancel)
            else:
                asyncio.get_running_loop().call_soon(orch.mark_round_begun, data["round"])
    sse.broadcast = record
    outcome = "failed"
    try:
        succeeded = await asyncio.wait_for(orch.run_council({"title": case["title"], "description": case["policy"]}), timeout)
        outcome = "completed" if succeeded else "failed"
    except asyncio.TimeoutError:
        outcome = "timeout"
    except asyncio.CancelledError:
        outcome = "cancelled"
    elapsed = (time.perf_counter()-started)*1000
    row = measure(case, events, mode="offline", outcome=outcome, elapsed_ms=elapsed,
                  scenario=scenario, expected=SCENARIOS.get(scenario, "completed"),
                  trial=trial, variant="serial" if concurrency == 1 else "parallel",
                  model="scripted-fixture", concurrency_limit=concurrency, simulated_worker_delay_ms=delay_ms,
                  measurement_boundary="backend council graph only; simulated delegate service latency",
                  model_requests=driver.requests, moderator_decisions=driver.decisions,
                  cancellation_ms=(time.perf_counter()-cancel_at)*1000 if cancel_at is not None else None,
                  gate_checks=gate_checks)
    row["control_passed"] &= not orch.is_council_running() and orch.pending_round is None and all(gate_checks)
    if scenario in {"invalid_arguments", "premature_verdict"}:
        row["control_passed"] &= row["tool_rejections"] >= 1
    if scenario in {"cancel_while_paused", "user_round_gates"}:
        row["control_passed"] &= bool(gate_checks)
    return row
