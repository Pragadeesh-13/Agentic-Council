import asyncio
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.simulation.orchestrator import CouncilOrchestrator
from app.providers.mock_driver import MockDriver
from app.http.sse_manager import SseManager
from app.config import settings


# ─────────────────────────────────────────────────────────────────────────────
# BUG-05 Verification: mark_round_begun when enable_barrier=False
# ─────────────────────────────────────────────────────────────────────────────
def test_bug05_mark_round_begun_disabled_barrier():
    sse = SseManager()
    driver = MockDriver()
    orch = CouncilOrchestrator(
        config=settings,
        driver=driver,
        sse_manager=sse,
        enable_barrier=False,
    )
    assert orch.barrier is None

    # Should not raise AttributeError: 'NoneType' object has no attribute 'mark_round_begun'
    res0 = orch.mark_round_begun(0)
    assert res0 == {"ok": True, "round": 0}

    res1 = orch.mark_round_begun("1")
    assert res1 == {"ok": True, "round": 1}

    res_invalid = orch.mark_round_begun("invalid_round")
    assert res_invalid == {"ok": False, "round": None}


# ─────────────────────────────────────────────────────────────────────────────
# BUG-11 Verification: Deduplication in _select_panel and _select_rebuttal_panel
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_bug11_state_selection_deduplication():
    sse = SseManager()
    all_states = ["Delhi", "Punjab", "Tamil Nadu", "Maharashtra", "Kerala", "Gujarat"]

    class DuplicateMockDriver(MockDriver):
        async def complete(self, messages, max_tokens=4096, **options):
            prompt = " ".join(m.get("content", "") for m in messages).lower()
            if "select the top" in prompt:
                # Deliberately return duplicates
                return '{"selected": ["Delhi", "Delhi", "Punjab", "Punjab", "Tamil Nadu"]}'
            if "rebuttal round" in prompt:
                # Deliberately return duplicates
                return '{"rebuttal_panel": ["Delhi", "Delhi", "Punjab"]}'
            return self._determine_response(messages)

    orch = CouncilOrchestrator(
        config=settings,
        driver=DuplicateMockDriver(),
        sse_manager=sse,
        enable_barrier=False,
    )

    # Test _select_panel
    selected, benched = await orch._select_panel([], all_states, panel_size=4)
    assert len(selected) == len(set(selected)), f"Duplicates in selected: {selected}"
    assert set(selected).isdisjoint(set(benched)), "Overlap between selected and benched"

    # Test _select_rebuttal_panel
    rebuttal = await orch._select_rebuttal_panel({}, [], selected, rebuttal_size=2)
    assert len(rebuttal) == len(set(rebuttal)), f"Duplicates in rebuttal: {rebuttal}"


# ─────────────────────────────────────────────────────────────────────────────
# BUG-11 Verification: Dynamic fallback in _select_reply_state
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_bug11_reply_state_dynamic_fallback():
    sse = SseManager()

    class FailingDriver(MockDriver):
        async def complete(self, messages, max_tokens=4096, **options):
            return "not valid json"

    # Custom config with states not including "Tamil Nadu"
    custom_settings = type("Config", (), {"council_states": ["Goa", "Sikkim"], "panel_size": 2, "rebuttal_size": 1})()
    orch = CouncilOrchestrator(
        config=custom_settings,
        driver=FailingDriver(),
        sse_manager=sse,
        enable_barrier=False,
    )

    # Should fall back to provided fallback_states or config states, NOT hardcoded "Tamil Nadu"
    reply_state = await orch._select_reply_state({}, [], rebuttal_states=[], fallback_states=["Goa"])
    assert reply_state == "Goa"


# ─────────────────────────────────────────────────────────────────────────────
# BUG-09 Verification: next_policy cancels active stalled simulation task
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_bug09_concurrency_barrier_reset_cancels_previous_task():
    client = TestClient(app)
    headers = {"Authorization": "Bearer test_token"}
    payload1 = {"query": "Solar energy subsidy reform", "provider": "mock", "model": "mock-model", "apiKey": ""}
    res = client.post("/api/next", json=payload1, headers=headers)
    assert res.status_code == 200
    assert res.json()["started"] is True

    await asyncio.sleep(0.05)

    from app.main import session_registry
    bundle = next((b for b in session_registry._sessions.values() if b.current_task is not None), session_registry.default_session)
    old_task = bundle.current_task
    assert old_task is not None

    # Trigger second policy while first is running
    payload2 = {"query": "Agricultural power tariff waiver", "provider": "mock", "model": "mock-model", "apiKey": ""}
    res2 = client.post("/api/next", json=payload2, headers=headers)
    assert res2.status_code == 200
    assert res2.json()["started"] is True

    # Old task must be cancelled or done
    assert old_task.done() or old_task.cancelled()
    new_task = bundle.current_task
    assert new_task is not old_task


# ─────────────────────────────────────────────────────────────────────────────
# BUG-12 Verification: DOM element and SSE policy_summarizing properties
# ─────────────────────────────────────────────────────────────────────────────
def test_bug12_dom_element_and_sse_properties():
    with open("public/index.html", "r", encoding="utf-8") as f:
        html = f.read()
    assert 'id="status-connection"' in html

    # Verify SSE broadcast payload in app/main.py contains both 'query' and 'policy'
    with open("app/main.py", "r", encoding="utf-8") as f:
        main_code = f.read()
    assert '"policy": policy_query' in main_code
    assert '"query": policy_query' in main_code
