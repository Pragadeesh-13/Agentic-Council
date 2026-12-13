import asyncio
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.http.sse_manager import SseManager
from app.providers import create_driver
from app.simulation.orchestrator import CouncilOrchestrator
from app.simulation.moderator_graph import ModeratorGraph
from app.utils.sanitizer import sanitize_model_output


class RecordingSse(SseManager):
    def __init__(self):
        super().__init__()
        self.events = []

    def broadcast(self, event: str, data):
        self.events.append((event, data))
        super().broadcast(event, data)


def _make_config(**overrides):
    defaults = dict(
        council_states=["Tamil Nadu", "Gujarat", "Punjab", "Assam"],
        panel_size=4,
        rebuttal_size=2,
        moderator_max_steps=16,
        council_concurrency=4,
        user_round_control=False,
        round_summaries=False,
        llm_stream=True,
        show_reasoning=False,
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


@pytest.mark.asyncio
async def test_langgraph_mock_full_deliberation():
    sse = RecordingSse()
    driver = create_driver("mock")
    orch = CouncilOrchestrator(_make_config(), driver, sse, enable_barrier=False)
    story = {
        "title": "Clean Energy Mandate",
        "description": "Federal policy phasing out coal and funding solar manufacturing.",
        "summary": "The policy is about clean energy transition.",
    }
    ok = await orch.run_council(story)
    assert ok is True
    event_names = [name for name, _ in sse.events]
    assert "council_start" in event_names
    assert "moderator_action" in event_names
    assert "moderator_tool_result" in event_names
    assert "round_start" in event_names
    assert "round_complete" in event_names
    assert "council_end" in event_names
    assert "council_error" not in event_names

    start_payload = next(d for n, d in sse.events if n == "council_start")
    assert start_payload["orchestration"] == "langgraph"
    assert start_payload["autonomous"] is True

    end_payload = next(d for n, d in sse.events if n == "council_end")
    assert end_payload["summary"]
    assert isinstance(end_payload["impacts"]["positive"], list)
    assert isinstance(end_payload["impacts"]["negative"], list)
    assert not (set(end_payload["impacts"]["positive"]) & set(end_payload["impacts"]["negative"]))


@pytest.mark.asyncio
async def test_langgraph_user_round_control_gating():
    sse = RecordingSse()
    driver = create_driver("mock")
    orch = CouncilOrchestrator(_make_config(user_round_control=True), driver, sse, enable_barrier=True)
    story = {
        "title": "Grid Policy",
        "description": "National grid modernization proposal.",
    }

    released_rounds = []

    async def approve_rounds():
        while True:
            await asyncio.sleep(0.02)
            if orch.pending_round is not None:
                r = orch.pending_round["round"]
                # Wrong round ID must be rejected
                wrong = orch.mark_round_begun(r + 99)
                assert wrong["ok"] is False
                res = orch.mark_round_begun(r)
                assert res["ok"] is True
                released_rounds.append(r)
            if any(n == "council_end" for n, _ in sse.events):
                break

    approver = asyncio.create_task(approve_rounds())
    ok = await orch.run_council(story)
    await asyncio.wait_for(approver, timeout=5.0)
    assert ok is True
    assert len(released_rounds) >= 3  # opening, rebuttal, reply/verdict


@pytest.mark.asyncio
async def test_langgraph_cancellation_clean():
    sse = RecordingSse()
    driver = create_driver("mock")
    orch = CouncilOrchestrator(_make_config(user_round_control=True), driver, sse, enable_barrier=True)
    story = {"title": "Cancel Test", "description": "Test policy cancellation."}

    task = asyncio.create_task(orch.run_council(story))
    for _ in range(100):
        await asyncio.sleep(0.02)
        if orch.pending_round is not None:
            break
    assert orch.pending_round is not None
    orch.cancel()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not any(n == "council_error" for n, _ in sse.events)
    assert orch.is_council_running() is False


def test_fastapi_health_endpoint():
    from app.main import app
    client = TestClient(app)
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body.get("ok") is True or body.get("status") == "ok"


def test_neutral_convergence_with_sanitized_impact_declaration():
    raw = "Impact: NEUTRAL. Evidence: The proposal has not been enacted and introduces no changes."
    cleaned = sanitize_model_output(raw)
    sse = RecordingSse()
    driver = create_driver("mock")
    orch = CouncilOrchestrator(_make_config(council_states=["Tamil Nadu", "Gujarat"]), driver, sse)
    mg = ModeratorGraph(orch)
    transcript = [
        {"state": "Tamil Nadu", "kind": "declaration", "message": cleaned},
        {"state": "Gujarat", "kind": "declaration", "message": cleaned},
    ]
    assert mg._neutral_convergence(transcript) is True

@pytest.mark.asyncio
async def test_parallel_calls_share_limit_and_keep_separate_results(monkeypatch):
    import json

    sse = RecordingSse()
    owner = CouncilOrchestrator(_make_config(council_concurrency=1), create_driver("mock"), sse)
    graph = ModeratorGraph(owner)
    graph.story = {"title": "Test", "description": "Test policy"}
    active = peak = 0

    async def speak(agent, *args):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return agent["state"]

    monkeypatch.setattr(owner, "_agent_speak", speak)
    declarations = [{"state": s, "kind": "declaration", "message": "POSITIVE."} for s in graph.by_state]

    async def batch(states):
        calls = [{"id": str(i), "function": {"name": "run_opening_council",
                  "arguments": json.dumps({"states": [s], "mandate": "Discuss."})}}
                 for i, s in enumerate(states)]
        return await graph._tools({"messages": [{"tool_calls": calls}], "transcript": declarations})

    rejected = await batch(["Punjab", "Punjab"])
    assert all("error" in json.loads(m["content"]) for m in rejected["messages"])
    assert peak == graph.next_round == 0
    result = await batch(["Punjab", "Assam"])
    assert peak == 1
    assert [json.loads(m["content"])["entries"] for m in result["messages"]] == [
        [entry] for entry in result["transcript"]
    ]
    assert [(e["state"], e["round"]) for e in result["transcript"]] == [("Punjab", 0), ("Assam", 1)]


@pytest.mark.asyncio
async def test_eval_pass_protects_recordings(tmp_path, monkeypatch):
    from evals.runner import run_pass

    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match="Unknown evaluation cases"):
        await run_pass("new", "", "", case_ids=["missing"])
    assert not (tmp_path / "evals").exists()
    existing = tmp_path / "evals" / "results" / "baseline"
    existing.mkdir(parents=True)
    with pytest.raises(FileExistsError):
        await run_pass("baseline", "", "")
    assert not list(existing.iterdir())


def test_recorded_pass_metrics_match_traces():
    import json
    from pathlib import Path
    from evals.metrics import aggregate_pass_metrics, score_trace

    root = Path(__file__).resolve().parents[1] / "evals" / "results"
    for name in ("pass-01-baseline", "pass-02-tuned", "pass-03-refined"):
        directory = root / name
        report = json.loads((directory / "metrics.json").read_text(encoding="utf-8"))
        assert len(report["cases"]) == 6
        for case in report["cases"]:
            path = directory / "traces" / (case["case_id"] + ".json")
            trace = json.loads(path.read_text(encoding="utf-8"))
            assert score_trace(trace["case"], trace) == trace["metrics"] == case
        assert aggregate_pass_metrics(report["cases"]) == report["aggregate"]
