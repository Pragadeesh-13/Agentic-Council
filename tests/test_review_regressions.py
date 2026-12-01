"""Regressions found during the full codebase review."""

import asyncio
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
import pytest_asyncio
from fastapi.testclient import TestClient

import app.main as main
from app.auth.firebase import verify_firebase_token
from app.auth.key_vault import KeyVault
from app.auth.session import SessionGuard, sign_session_payload
from app.auth.store import AuthStore
from app.config import Settings
from app.http.sse_manager import SseManager
from app.personas.roster_builder import build_agent_roster
from app.providers import create_driver
from app.providers.mock_driver import MockDriver
from app.simulation.session_registry import SessionRegistry
from app.utils.thought_buffer import ThoughtBuffer


def signup(client, username="review_user"):
    return client.post("/api/auth/signup", json={
        "username": username, "email": username + "@example.test", "fullName": "Review User",
        "password": "correct-password", "confirmPassword": "correct-password",
    })


def test_login_checks_password_and_rotates_tokens():
    client = TestClient(main.app)
    assert signup(client).status_code == 201
    assert client.post("/api/auth/login", json={"username": "review_user", "password": "wrong"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "unknown", "password": "correct-password"}).status_code == 401
    first = client.post("/api/auth/login", json={"username": "review_user", "password": "correct-password"})
    second = client.post("/api/auth/login", json={"username": "review_user", "password": "correct-password"})
    assert first.status_code == second.status_code == 200
    assert first.json()["idToken"] != second.json()["idToken"]
    assert "HttpOnly" in first.headers["set-cookie"]
    assert signup(client).status_code == 409


@pytest.mark.asyncio
async def test_accounts_sessions_and_revocations_survive_restart(tmp_path):
    path = str(tmp_path / "persistent.sqlite3")
    store = AuthStore(path)
    user = store.create_user("alice", "alice@example.test", "Alice", "correct-password")
    assert AuthStore(path).authenticate("ALICE", "correct-password") == user
    assert AuthStore(path).authenticate("alice", "wrong") is None
    original = SessionGuard(mode="required", store=store)
    original.register_session("random-session", user)
    request = SimpleNamespace(headers={"authorization": "Bearer random-session"}, cookies={}, query_params={})
    restarted = SessionGuard(mode="required", store=AuthStore(path))
    assert (await restarted.authenticate(request))["user"] == user
    restarted.revoke_session("random-session")
    assert (await original.authenticate(request))["status"] == 401
    request.cookies["__session_sig"] = sign_session_payload(user, "random-session", main.settings.key_encryption_secret)
    assert (await restarted.authenticate(request))["status"] == 401
    assert (await SessionGuard(mode="required", store=AuthStore(path)).authenticate(request))["status"] == 401


@pytest.mark.asyncio
async def test_expired_session_and_optional_identity_spoof_are_rejected(tmp_path):
    guard = SessionGuard(mode="optional", store=AuthStore(str(tmp_path / "sessions.sqlite3")))
    guard.register_session("expired", {"id": "victim"})
    guard.store.save_session("expired", {"id": "victim"}, time.time() - 1)
    req = SimpleNamespace(headers={"authorization": "Bearer expired"}, cookies={}, query_params={})
    assert (await guard.authenticate(req))["status"] == 401
    req.headers = {"authorization": "Bearer attacker-victim"}
    assert (await guard.authenticate(req))["status"] == 401
    req.headers = {}
    assert (await guard.authenticate(req))["user"] is None
    guard.mode = "disabled"
    assert (await guard.authenticate(req))["ok"] is True


def test_google_identity_comes_from_verification(monkeypatch):
    trusted = {"id": "firebase_real", "email": "real@example.test", "fullName": "Real", "username": "real"}
    verifier = AsyncMock(return_value=trusted)
    monkeypatch.setattr(main, "verify_firebase_token", verifier)
    client = TestClient(main.app)
    response = client.post("/api/auth/google", json={"idToken": "verified-token", "uid": "victim", "email": "victim@example.test"})
    assert response.status_code == 200
    assert response.json()["user"] == trusted
    assert response.json()["idToken"] != "verified-token"
    verifier.assert_awaited_once_with("verified-token", main.settings.firebase_web_api_key)
    verifier.side_effect = ValueError("forged")
    assert client.post("/api/auth/google", json={"idToken": "forged"}).status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("status,payload", [(400, {}), (200, {"users": []}), (200, {"users": [{"localId": "blocked", "disabled": True}]})])
async def test_firebase_rejects_invalid_or_disabled_tokens(monkeypatch, status, payload):
    transport = httpx.MockTransport(lambda request: httpx.Response(status, json=payload))
    client_type = httpx.AsyncClient
    monkeypatch.setattr("app.auth.firebase.httpx.AsyncClient", lambda **kwargs: client_type(transport=transport, **kwargs))
    with pytest.raises(ValueError):
        await verify_firebase_token("bad-token", "project-key")


@pytest.mark.asyncio
async def test_firebase_lookup_uses_server_configuration(monkeypatch):
    def handler(request):
        assert request.url.params["key"] == "project-key"
        assert json.loads(request.content) == {"idToken": "real-token"}
        return httpx.Response(200, json={"users": [{"localId": "uid", "email": "real@example.test", "displayName": "Real", "photoUrl": "https://example.test/avatar"}]})
    transport = httpx.MockTransport(handler)
    client_type = httpx.AsyncClient
    monkeypatch.setattr("app.auth.firebase.httpx.AsyncClient", lambda **kwargs: client_type(transport=transport, **kwargs))
    user = await verify_firebase_token("real-token", "project-key")
    assert user["id"] == "firebase_uid"
    assert user["photoURL"] == "https://example.test/avatar"


@pytest_asyncio.fixture
async def api(monkeypatch):
    cfg = Settings(llm_provider="mock", llm_model="mock-test", show_reasoning=False)
    registry = SessionRegistry(cfg, MockDriver())
    monkeypatch.setattr(main, "session_registry", registry)
    monkeypatch.setattr(main.settings, "llm_provider", "mock")
    monkeypatch.setattr(main.settings, "llm_model", "mock-test")
    monkeypatch.setattr(main.settings, "llm_api_key", "")
    monkeypatch.setattr(main.guard, "mode", "required")
    main.guard.register_session("review-a", {"id": "review-a"})
    main.guard.register_session("review-b", {"id": "review-b"})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test", headers={"Authorization": "Bearer review-a"}) as client:
        yield client, registry
    tasks = [s.current_task for s in registry._sessions.values() if s.current_task and not s.current_task.done()]
    registry.close_all()
    await asyncio.gather(*tasks, return_exceptions=True)


@pytest.mark.asyncio
async def test_controls_do_not_touch_another_users_run(api):
    client, registry = api
    default = registry.default_session
    other = registry.resolve({"id": "review-b"})
    default.state.set_running(True)
    other.state.set_running(True)
    response = await client.post("/api/stop")
    assert response.json()["stopped"] is False
    assert default.state.is_running() and other.state.is_running()
    own = registry.resolve({"id": "review-a"})
    own.state.set_running(True)
    assert (await client.post("/api/stop")).json()["stopped"] is True
    assert default.state.is_running() and other.state.is_running()


@pytest.mark.asyncio
async def test_invalid_run_does_not_cancel_waiting_council(api):
    client, registry = api
    own = registry.resolve({"id": "review-a"})
    own.state.set_running(True)
    waiter = asyncio.Event()
    own.barrier.round_begin_waiters[1] = [waiter]
    assert (await client.post("/api/run", json={"query": ""})).status_code == 400
    assert own.state.is_running() and not waiter.is_set()


@pytest.mark.asyncio
async def test_reasoning_preference_is_per_session_and_validated(api):
    client, _ = api
    assert (await client.post("/api/config", json={"showReasoning": "false"})).status_code == 400
    assert (await client.post("/api/config", json={"showReasoning": True})).status_code == 200
    assert (await client.get("/api/config")).json()["showReasoning"] is True
    assert (await client.get("/api/config", headers={"Authorization": "Bearer review-b"})).json()["showReasoning"] is False


@pytest.mark.asyncio
async def test_provider_switch_and_key_clear_do_not_reuse_credentials(api):
    client, _ = api
    await client.post("/api/config", json={"provider": "openai", "model": "gpt-test", "apiKey": "private-openai-key"})
    switched = await client.post("/api/config", json={"provider": "anthropic", "model": "claude-test"})
    assert switched.json()["hasApiKey"] is False
    await client.post("/api/config", json={"provider": "openai", "apiKey": "private-key"})
    changed = await client.post("/api/config", json={"baseUrl": "https://different-endpoint.test/v1"})
    assert changed.json()["hasApiKey"] is False
    main.settings.llm_api_key = "server-default"
    cleared = await client.post("/api/config", json={"apiKey": ""})
    assert cleared.json()["hasApiKey"] is False
    assert (await client.get("/api/config")).json()["hasApiKey"] is False


@pytest.mark.asyncio
async def test_preflight_is_not_blocked_by_auth(api):
    client, _ = api
    response = await client.options("/api/config", headers={"Authorization": "", "Origin": "https://example.test", "Access-Control-Request-Method": "POST"})
    assert response.status_code == 200
    assert "access-control-allow-origin" in response.headers


@pytest.mark.asyncio
async def test_summarizing_counts_as_busy_and_duplicate_run_is_rejected(api, monkeypatch):
    client, registry = api
    own = registry.resolve({"id": "review-a"})
    waiting = asyncio.Event()
    async def summarise(*args, **kwargs):
        await waiting.wait()
        return {"title": "Policy"}
    monkeypatch.setattr(own.orchestrator, "summarise_policy", summarise)
    body = {"query": "Policy", "provider": "mock", "model": "mock-test"}
    results = await asyncio.gather(client.post("/api/run", json=body), client.post("/api/run", json=body))
    assert sorted(r.status_code for r in results) == [200, 409]
    assert (await client.get("/api/config")).json()["running"] is True
    assert (await client.post("/api/config", json={"model": "replacement"})).status_code == 409


@pytest.mark.asyncio
async def test_failed_pipeline_is_recorded_as_failed(api, monkeypatch):
    client, registry = api
    own = registry.resolve({"id": "review-a"})
    monkeypatch.setattr(own.orchestrator, "summarise_policy", AsyncMock(return_value={"title": "Policy"}))
    monkeypatch.setattr(own.orchestrator, "run_council", AsyncMock(return_value=False))
    response = await client.post("/api/run", json={"query": "Policy", "provider": "mock", "model": "mock-test"})
    assert response.status_code == 200
    await own.current_task
    assert own.state.get_history()[0]["status"] == "failed"


@pytest.mark.asyncio
async def test_vault_encrypts_stored_credentials():
    vault = KeyVault("test-secret")
    user = {"id": "review"}
    await vault.put(user, {"apiKey": "private-key"})
    assert "private-key" not in repr(vault._memory_vault)
    assert (await vault.get(user))["apiKey"] == "private-key"


@pytest.mark.asyncio
async def test_slow_stream_client_is_disconnected_and_shutdown_is_delivered():
    manager = SseManager()
    queue = asyncio.Queue(maxsize=1)
    manager.add_client(queue)
    manager.broadcast("agent_delta", {"delta": "one"})
    manager.broadcast("agent_delta", {"delta": "two"})
    assert manager.client_count == 0
    assert "server_shutdown" in queue.get_nowait()
    manager.add_client(queue)
    manager.broadcast("agent", {"message": "full"})
    manager.close_all()
    assert "server_shutdown" in queue.get_nowait()


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
@pytest.mark.asyncio
async def test_streaming_errors_and_callback_failures_propagate(monkeypatch, provider):
    frame = {"error": {"message": "overloaded"}, "type": "error"}
    client_type = httpx.AsyncClient
    def install(payload):
        transport = httpx.MockTransport(lambda req: httpx.Response(200, text="data: " + json.dumps(payload) + "\n\n"))
        monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client_type(transport=transport, **kwargs))
    install(frame)
    driver = create_driver(provider)
    with pytest.raises(RuntimeError, match="streaming error"):
        await driver.stream([])
    install({"choices": [{"delta": {"content": "text"}}]} if provider == "openai" else {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "text"}})
    def failed_callback(delta):
        raise RuntimeError("callback failed")
    with pytest.raises(RuntimeError, match="callback failed"):
        await driver.stream([], on_delta=failed_callback)


@pytest.mark.parametrize("chunk_size", [1, 3, 1000])
def test_thought_blocks_after_public_text_stay_private(chunk_size):
    text = "Public. <think>private one</think> More. <thought>private two</thought> Final."
    public, reasoning = [], []
    buffer = ThoughtBuffer(on_delta=lambda full, chunk: public.append(chunk), on_reasoning_delta=lambda full, chunk: reasoning.append(chunk))
    for i in range(0, len(text), chunk_size):
        buffer.feed(text[i:i + chunk_size])
    buffer.flush()
    assert "private" not in "".join(public)
    assert "private one" in "".join(reasoning) and "private two" in "".join(reasoning)
    assert "Final." in buffer.public_buffer


def test_roster_normalizes_and_deduplicates_states():
    assert [a["state"] for a in build_agent_roster(["Delhi", " Delhi ", "", "Punjab"])] == ["Delhi", "Punjab"]


@pytest.mark.asyncio
async def test_anonymous_browsers_have_separate_vaults_and_simulations(api, monkeypatch):
    _, registry = api
    monkeypatch.setattr(main.guard, "mode", "optional")
    monkeypatch.setattr(main.settings, "auth_mode", "optional")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as first, httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as second:
        assert (await first.get("/")).status_code == 200
        assert (await second.get("/")).status_code == 200
        assert first.cookies["__session"] != second.cookies["__session"]
        assert (await first.post("/api/config", json={"provider": "mock", "model": "first-model", "apiKey": "private-key"})).status_code == 200
        other = (await second.get("/api/config")).json()
        assert other["model"] != "first-model" and not other["hasApiKey"]


@pytest.mark.asyncio
async def test_http_mock_pipeline_reaches_verdict_and_completed_history(api):
    client, registry = api
    session = registry.resolve({"id": "review-a"})
    session.orchestrator.config.council_states = ["Delhi", "Punjab"]
    session.orchestrator.config.panel_size = 2
    session.orchestrator.config.rebuttal_size = 2
    session.orchestrator.step_delay = 0
    session.orchestrator.speech_delay = 0
    session.orchestrator.verdict_delay = 0
    queue = asyncio.Queue()
    session.sse_manager.add_client(queue)
    response = await client.post("/api/run", json={"query": "Clean energy standards", "provider": "mock", "model": "mock-test"})
    assert response.status_code == 200
    rounds = []
    while True:
        frame = await asyncio.wait_for(queue.get(), timeout=2)
        if frame.startswith("event: round_start\n"):
            payload = json.loads(frame.split("data: ", 1)[1])
            rounds.append(payload["round"])
            if payload["round"] < 4:
                result = await client.post("/api/round/begin", json={"round": payload["round"]})
                assert result.status_code == 200
        if frame.startswith("event: council_end\n"):
            break
    await session.current_task
    assert rounds == [0, 1, 2, 3, 4]
    assert (await client.get("/api/history")).json()["history"][0]["status"] == "completed"


@pytest.mark.asyncio
async def test_cancelled_barrier_waiter_is_removed():
    from app.simulation.round_barrier import RoundBarrier
    barrier = RoundBarrier()
    task = asyncio.create_task(barrier.wait_for_round_begin(1))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not barrier.round_begin_waiters


def test_numeric_history_id_can_be_updated_and_deleted():
    from app.simulation.state import SimulationState
    state = SimulationState()
    state.add_history_entry({"id": 123, "title": "Before"})
    assert state.update_history_entry("123", title="After")["title"] == "After"
    assert state.delete_history_entry("123") is True
