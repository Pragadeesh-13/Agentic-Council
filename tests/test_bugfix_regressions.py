import asyncio
import json
import pytest
from fastapi.testclient import TestClient

from app.main import app, session_registry
from app.providers.mock_driver import MockDriver
from app.simulation.orchestrator import CouncilOrchestrator
from app.simulation.round_barrier import RoundBarrier
from app.simulation.state import SimulationState
from app.http.sse_manager import SseManager
from app.config import Settings


@pytest.mark.asyncio
async def test_orchestrator_cancel_during_barrier_and_summarizing():
    cfg = Settings(council_states=["Tamil Nadu", "Delhi"], panel_size=2, rebuttal_size=2)
    sse = SseManager()
    state = SimulationState()
    barrier = RoundBarrier()
    driver = MockDriver()
    orch = CouncilOrchestrator(
        config=cfg,
        driver=driver,
        sse_manager=sse,
        state=state,
        barrier=barrier,
        step_delay=0.0,
        speech_delay=0.0,
        verdict_delay=0.0,
        enable_barrier=True,
    )

    q = asyncio.Queue()
    sse.add_client(q)

    # Cancel before summarize completes raises CancelledError cleanly
    orch.cancel()
    with pytest.raises(asyncio.CancelledError):
        await orch.summarise_policy("Test policy with \"quotes\"", driver=driver)

    # Reset and start run_council; cancel while waiting at barrier, then reset barrier
    orch.reset_cancel()
    task = asyncio.create_task(orch.run_council({"title": "Policy", "summary": "Summary"}, driver=driver))
    await asyncio.sleep(0.05)
    assert orch.is_council_running() is True

    orch.cancel()
    barrier.reset()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert orch.is_council_running() is False


@pytest.mark.asyncio
async def test_run_council_ownership_token_prevents_stale_release():
    cfg = Settings(council_states=["Tamil Nadu", "Delhi"], panel_size=2, rebuttal_size=2)
    sse = SseManager()
    state = SimulationState()
    barrier = RoundBarrier()
    driver = MockDriver()
    orch = CouncilOrchestrator(
        config=cfg,
        driver=driver,
        sse_manager=sse,
        state=state,
        barrier=barrier,
        step_delay=0.0,
        speech_delay=0.0,
        verdict_delay=0.0,
        enable_barrier=True,
    )

    t1 = asyncio.create_task(orch.run_council({"title": "Run 1"}, driver=driver))
    await asyncio.sleep(0.02)
    assert orch._active_run_token == 1

    # Simulate /api/stop forcing release while t1 is blocked
    orch.cancel()
    state.release()
    t2 = asyncio.create_task(orch.run_council({"title": "Run 2"}, driver=driver))
    await asyncio.sleep(0.02)
    assert orch._active_run_token == 2
    assert orch.is_council_running() is True

    # Waking t1 must NOT release t2's lock because _active_run_token == 2 != 1
    barrier.reset()
    try:
        await t1
    except asyncio.CancelledError:
        pass
    assert orch.is_council_running() is True

    # Cleanup t2
    orch.cancel()
    barrier.reset()
    try:
        await t2
    except asyncio.CancelledError:
        pass
    assert orch.is_council_running() is False


@pytest.mark.asyncio
async def test_stream_initial_json_escaping_with_quotes_and_newlines():
    from starlette.requests import Request
    from app.main import stream_events, guard

    class _FakeReq:
        def __init__(self):
            self.state = type("S", (), {"session_user": None})()
            self.headers = {}
            self.cookies = {}
            self.query_params = {}
            self._calls = 0

        async def is_disconnected(self):
            self._calls += 1
            return self._calls > 2

    # Inject model with quotes & newlines into guest vault
    from app.main import key_vault
    await key_vault.put(None, {"provider": "mock", "model": 'model-"quoted"\nline', "apiKey": "", "baseUrl": ""})
    session = session_registry.resolve(None)
    orig_story = session.orchestrator.get_latest_story()
    session.orchestrator.set_story({"title": 'Title with "quotes"\nand newline', "summary": "S"})
    try:
        resp = await stream_events(_FakeReq())
        frames = []
        async for chunk in resp.body_iterator:
            frames.append(chunk)
        joined = "".join(frames)
        data_lines = [ln[6:] for ln in joined.splitlines() if ln.startswith("data: ")]
        assert len(data_lines) >= 2
        status_payload = json.loads(data_lines[0])
        topic_payload = json.loads(data_lines[1])
        assert status_payload["model"] == 'model-"quoted"\nline'
        assert topic_payload["title"] == 'Title with "quotes"\nand newline'
    finally:
        session.orchestrator.set_story(orig_story)
        await key_vault.delete(None)


def test_stop_endpoint_preserves_other_sessions():
    client = TestClient(app)
    client.post("/api/auth/signup", json={'fullName': 'stop_tester', 'email': 'stop_tester@example.test', 'username': 'stop_tester', 'password': 'secret', 'confirmPassword': 'secret'})
    login_res = client.post("/api/auth/login", json={"username": "stop_tester", "password": "secret"})
    assert login_res.status_code == 200
    token = login_res.json()["idToken"]
    headers = {"Authorization": f"Bearer {token}"}

    # Simulate an active run in default_session
    default_sess = session_registry.default_session
    default_sess.orchestrator.state.acquire()
    try:
        res = client.post("/api/stop", headers=headers)
        assert res.status_code == 200
        assert res.json()["ok"] is True
        assert res.json()["stopped"] is False
        assert default_sess.orchestrator.is_council_running() is True
    finally:
        default_sess.orchestrator.state.release()
        default_sess.orchestrator.reset_cancel()
