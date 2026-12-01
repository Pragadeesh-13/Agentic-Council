import asyncio
import threading
import json
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from fastapi.testclient import TestClient

from app.main import app, session_registry, key_vault, guard
from app.config import settings
from app.auth.session import SessionGuard, parse_bearer_token, extract_id_token
from app.auth.key_vault import KeyVault, requires_key
from app.auth.crypto import encrypt_string, decrypt_string
from app.providers import create_driver, PROVIDER_REGISTRY
from app.providers.mock_driver import MockDriver
from app.providers.anthropic_driver import AnthropicDriver, format_anthropic_payload
from app.simulation.state import SimulationState
from app.simulation.round_barrier import RoundBarrier, normalize_round_number
from app.simulation.session_registry import SessionRegistry, SessionBundle


# =============================================================================
# Area 1: Adversarial Authentication & Session Security Edge Cases
# =============================================================================

class TestGate3AuthAndSessionSecurity:
    """
    Stress-test authentication:
    - Malformed authorization headers (schemes, spacing, casing, null bytes, oversized)
    - Token extraction precedence (header vs cookie vs query parameter)
    - Mode switching (required vs optional vs open) and default-deny protection
    - Session registration, revocation, and lifecycle
    - Type pollution and boundary input handling in signup, login, and google endpoints
    """

    def test_parse_bearer_token_adversarial_variations(self):
        # Normal
        assert parse_bearer_token("Bearer secret123") == "secret123"
        # Case insensitive bearer
        assert parse_bearer_token("bearer secret123") == "secret123"
        assert parse_bearer_token("BEARER secret123") == "secret123"
        assert parse_bearer_token("bEaReR secret123") == "secret123"

        # None / empty / whitespace
        assert parse_bearer_token(None) is None
        assert parse_bearer_token("") is None
        assert parse_bearer_token("   ") is None

        # Missing token part
        assert parse_bearer_token("Bearer") is None
        assert parse_bearer_token("Bearer    ") is None

        # Wrong scheme
        assert parse_bearer_token("Basic dXNlcjpwYXNz") is None
        assert parse_bearer_token("Token xyz123") is None
        assert parse_bearer_token("Digest some_nonce") is None
        assert parse_bearer_token("OAuth 998877") is None

        # Extra parts
        assert parse_bearer_token("Bearer token1 token2") is None
        assert parse_bearer_token("Bearer token1 token2 token3") is None

        # Giant token string
        giant_token = "A" * 20000
        assert parse_bearer_token(f"Bearer {giant_token}") == giant_token

    def test_session_guard_token_precedence_and_extraction(self):
        client = TestClient(app)

        # Header has precedence over Cookie
        with patch.object(guard, "authenticate", wraps=guard.authenticate) as mock_auth:
            res = client.get(
                "/api/auth/me",
                headers={"Authorization": "Bearer token_from_header"},
                cookies={"__session": "token_from_cookie"},
            )
            # The request should have inspected token_from_header first
            # Even if unauthorized under 'required', let's check parse
            from fastapi import Request
            dummy_req = MagicMock(spec=Request)
            dummy_req.headers = {"authorization": "Bearer header_tok"}
            dummy_req.cookies = {"__session": "cookie_tok"}
            dummy_req.query_params = {"token": "query_tok"}

            extracted = extract_id_token(dummy_req)
            assert extracted == "header_tok"

            # When header missing, cookie has precedence over query param
            dummy_req.headers = {}
            assert extract_id_token(dummy_req) == "cookie_tok"

            # When header and cookie missing, query param is used
            dummy_req.cookies = {}
            assert extract_id_token(dummy_req) == "query_tok"

            # When all missing, returns None
            dummy_req.query_params = {}
            assert extract_id_token(dummy_req) is None

    def test_session_guard_mode_switching_and_default_deny(self):
        test_guard = SessionGuard(mode="required")
        assert test_guard.mode == "required"

        dummy_req = MagicMock()
        dummy_req.headers = {}
        dummy_req.cookies = {}
        dummy_req.query_params = {}

        # 1. In 'required' mode, no token -> 401
        loop = asyncio.new_event_loop()
        res = loop.run_until_complete(test_guard.authenticate(dummy_req))
        assert res["ok"] is False
        assert res["status"] == 401
        assert res["user"] is None

        # 2. In 'required' mode, unknown / invalid token -> 401 (DEFAULT DENY)
        dummy_req.headers = {"authorization": "Bearer unknown_random_token_9999"}
        res = loop.run_until_complete(test_guard.authenticate(dummy_req))
        assert res["ok"] is False
        assert res["status"] == 401
        assert res["user"] is None

        # 3. Register session -> 200
        test_guard.register_session("known_token_123", {"id": "user_123", "username": "tester"})
        dummy_req.headers = {"authorization": "Bearer known_token_123"}
        res = loop.run_until_complete(test_guard.authenticate(dummy_req))
        assert res["ok"] is True
        assert res["status"] == 200
        assert res["user"]["id"] == "user_123"

        # 4. Revoke session -> subsequent access 401
        test_guard.revoke_session("known_token_123")
        res = loop.run_until_complete(test_guard.authenticate(dummy_req))
        assert res["ok"] is False
        assert res["status"] == 401

        # 5. Revoking non-existent token does not raise error
        test_guard.revoke_session("non_existent_token_xyz")

        # 6. Switch to 'optional' mode: missing token -> ok=True, user=None
        test_guard.mode = "optional"
        dummy_req.headers = {}
        res = loop.run_until_complete(test_guard.authenticate(dummy_req))
        assert res["ok"] is True
        assert res["status"] == 200
        assert res["user"] is None

        # Unknown tokens cannot claim an identity in any mode
        dummy_req.headers = {"authorization": "Bearer guest_token_abcdef"}
        res = loop.run_until_complete(test_guard.authenticate(dummy_req))
        assert res["ok"] is False
        assert res["status"] == 401
        loop.close()

    def test_auth_signup_validation_adversarial_edge_cases(self):
        client = TestClient(app)

        # 1. Missing fields
        res = client.post("/api/auth/signup", json={"username": "bob"})
        assert res.status_code == 400
        assert res.json()["error"] == "All fields are required"

        # 2. Short password (< 6 chars)
        res = client.post(
            "/api/auth/signup",
            json={
                "fullName": "Bob Tester",
                "email": "bob@example.com",
                "username": "bobtester",
                "password": "123",
                "confirmPassword": "123",
            },
        )
        assert res.status_code == 400
        assert "at least 6 characters" in res.json()["error"]

        # 3. Password mismatch
        res = client.post(
            "/api/auth/signup",
            json={
                "fullName": "Bob Tester",
                "email": "bob@example.com",
                "username": "bobtester",
                "password": "password123",
                "confirmPassword": "password456",
            },
        )
        assert res.status_code == 400
        assert "Passwords do not match" in res.json()["error"]

        # 4. Non-string types in fields (integers, booleans, lists)
        res = client.post(
            "/api/auth/signup",
            json={
                "fullName": 12345,
                "email": 67890,
                "username": 11111,
                "password": 22222,
                "confirmPassword": 22222,
            },
        )
        # Numbers are coerced to string; but password '22222' has length 5 (< 6)
        assert res.status_code == 400
        assert "at least 6 characters" in res.json()["error"]

    def test_auth_login_adversarial_edge_cases(self):
        client = TestClient(app)

        # Empty credentials
        res = client.post("/api/auth/login", json={"username": "", "password": ""})
        assert res.status_code == 400
        assert "required" in res.json()["error"]

        # Null credentials
        res = client.post("/api/auth/login", json={"username": None, "password": None})
        assert res.status_code == 400
        assert "required" in res.json()["error"]

        # Whitespace credentials
        res = client.post("/api/auth/login", json={"username": "   ", "password": "abc"})
        assert res.status_code == 400

        # Valid login response contains both user, cookie, and idToken
        client.post("/api/auth/signup", json={'fullName': 'charlie', 'email': 'charlie@example.test', 'username': 'charlie', 'password': 'password123', 'confirmPassword': 'password123'})
        res = client.post("/api/auth/login", json={"username": "charlie", "password": "password123"})
        assert res.status_code == 200
        data = res.json()
        assert data["ok"] is True
        assert data["user"]["username"] == "charlie"
        assert len(data["idToken"]) >= 32
        assert "__session" in res.cookies

    @pytest.mark.usefixtures("verified_firebase_accounts")
    def test_auth_google_edge_cases(self):
        client = TestClient(app)

        # Null idToken
        res = client.post("/api/auth/google", json={"idToken": None})
        assert res.status_code == 400

        # Empty idToken
        res = client.post("/api/auth/google", json={"idToken": "   "})
        assert res.status_code == 400

        # Missing email / displayName fallbacks gracefully
        res = client.post(
            "/api/auth/google",
            json={"idToken": "google_test_tok_7788", "email": None, "displayName": None},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["ok"] is True
        assert len(data["idToken"]) >= 32
        assert data["user"]["email"] == "user@gmail.com"
        assert data["user"]["fullName"] == "Google User"

    def test_logout_endpoint_revocation(self):
        client = TestClient(app)
        # Login first
        client.post("/api/auth/signup", json={'fullName': 'david', 'email': 'david@example.test', 'username': 'david', 'password': 'password123', 'confirmPassword': 'password123'})
        login_res = client.post("/api/auth/login", json={"username": "david", "password": "password123"})
        assert login_res.status_code == 200
        token = login_res.json()["idToken"]
        assert token in guard._sessions

        # Call logout
        logout_res = client.get("/logout", cookies={"__session": token}, follow_redirects=False)
        assert logout_res.status_code == 302
        assert logout_res.headers["location"] == "/login.html"
        # Session must be revoked
        assert token not in guard._sessions


# =============================================================================
# Area 2: Simulation Concurrency & State Thread-Safety Stress Harness
# =============================================================================

class TestGate3SimulationConcurrencyAndState:
    """
    Stress-test simulation state and concurrency:
    - Multi-threaded SimulationState.acquire_lock race condition
    - SimulationState concurrent story setting and history accumulation
    - RoundBarrier multi-coroutine concurrent waiting and unblocking
    - Extreme round number normalization
    - SessionRegistry multi-user isolation
    """

    def test_simulation_state_multithreaded_race_condition(self):
        state = SimulationState()
        acquired_count = 0
        lock = threading.Lock()

        def try_acquire():
            nonlocal acquired_count
            res = state.acquire_lock()
            if res:
                with lock:
                    acquired_count += 1

        threads = [threading.Thread(target=try_acquire) for _ in range(30)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # Under strict mutual exclusion, EXACTLY ONE thread must have acquired the lock
        assert acquired_count == 1
        assert state.is_running() is True

        # Now release the lock
        state.release_lock()
        assert state.is_running() is False

        # Next single contender can acquire
        assert state.acquire_lock() is True
        state.release()

    def test_simulation_state_concurrent_story_setting(self):
        state = SimulationState()
        num_threads = 20
        stories_per_thread = 10

        def worker_push(worker_id):
            for i in range(stories_per_thread):
                state.set_latest_story({"title": f"Story from {worker_id}-{i}", "id": i})

        threads = [threading.Thread(target=worker_push, args=(t_id,)) for t_id in range(num_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # All 200 stories should be safely appended in history without race condition
        assert len(state._history) == num_threads * stories_per_thread
        assert state.get_latest_story() is not None

        # Reset clears everything
        state.reset()
        assert state.is_running() is False
        assert state.get_latest_story() is None
        assert len(state._history) == 0

    @pytest.mark.asyncio
    async def test_round_barrier_concurrent_waiters_stress(self):
        barrier = RoundBarrier()
        waiter_results = []

        async def waiter_coro(idx):
            await barrier.wait_for_round_begin(2)
            waiter_results.append(idx)

        # Launch 15 concurrent coroutines all waiting for round 2
        tasks = [asyncio.create_task(waiter_coro(i)) for i in range(15)]
        await asyncio.sleep(0.05)  # Let all coroutines enter wait

        assert len(barrier.round_begin_waiters.get(2, [])) == 15
        assert len(waiter_results) == 0

        # Mark round 2 begun
        barrier.mark_round_begun(2)
        await asyncio.gather(*tasks)

        # All 15 must have unblocked successfully
        assert len(waiter_results) == 15
        assert 2 not in barrier.round_begin_waiters

    def test_round_barrier_extreme_number_normalization(self):
        # Extreme numbers
        assert normalize_round_number(1000000) == 1000000
        assert normalize_round_number("999999") == 999999
        assert normalize_round_number(0.0) == 0
        assert normalize_round_number(1.999) == 1

        # Invalid cases
        assert normalize_round_number(-100) is None
        assert normalize_round_number(float("nan")) is None
        assert normalize_round_number(float("inf")) is None
        assert normalize_round_number(float("-inf")) is None
        assert normalize_round_number("   ") is None
        assert normalize_round_number("abc") is None
        assert normalize_round_number(None) is None
        assert normalize_round_number(True) is None
        assert normalize_round_number(False) is None
        assert normalize_round_number([1, 2, 3]) is None
        assert normalize_round_number({"round": 1}) is None

    def test_session_registry_multi_user_isolation(self):
        reg = SessionRegistry(config=settings, driver=None)
        user_a = {"id": "user_a", "username": "alice"}
        user_b = {"id": "user_b", "username": "bob"}

        sess_a = reg.resolve(user_a)
        sess_b = reg.resolve(user_b)
        sess_guest = reg.resolve(None)

        # Different users get separate session instances
        assert sess_a is not sess_b
        assert sess_a is not sess_guest
        assert sess_b is not sess_guest

        # Resolving same user gets the same session instance
        assert reg.resolve(user_a) is sess_a
        assert reg.resolve(user_b) is sess_b

        # Running simulation in session A does not mark session B running
        sess_a.orchestrator.state.acquire_lock()
        assert sess_a.orchestrator.is_council_running() is True
        assert sess_b.orchestrator.is_council_running() is False

        # Cleanup
        sess_a.orchestrator.state.release_lock()
        reg.close_all()


# =============================================================================
# Area 3: Error Handling & System Resilience Edge Cases
# =============================================================================

class TestGate3ErrorHandlingAndResilience:
    """
    Stress-test error handling:
    - KeyVault edge cases (tampered secrets, corrupted data, None user resolution)
    - Provider driver robustness with empty/None message content
    - Anthropic driver formatting with null content and missing roles
    - POST /api/round/begin and POST /api/run error handling
    """

    @pytest.mark.asyncio
    async def test_key_vault_tampered_and_malformed_records(self):
        vault = KeyVault(encryption_secret="super-secret-salt-12345")
        user = {"id": "vault_stress_user"}

        # Put with empty record
        res = await vault.put(user, {})
        assert res["persisted"] is True
        stored = await vault.get(user)
        assert stored["model"] == ""
        assert stored["apiKey"] == ""
        assert stored["provider"] == "openrouter"

        # Put with non-dict record should not crash
        res_none = await vault.put(user, None)
        assert res_none["persisted"] is True

        # Delete works cleanly
        deleted = await vault.delete(user)
        assert deleted is True

        # Delete on non-existent record returns False without error
        deleted_again = await vault.delete(user)
        assert deleted_again is False

    def test_mock_driver_robustness_with_adversarial_messages(self):
        driver = MockDriver()

        # Empty messages
        res_empty = driver._determine_response([])
        assert "Our state supports balanced development" in res_empty

        # Message with None content
        res = driver._determine_response([{"role": "user", "content": None}])
        assert isinstance(res, str)
        assert len(res) > 0

        # Message with missing content key
        res = driver._determine_response([{"role": "user"}])
        assert isinstance(res, str)
        assert len(res) > 0

        # Message with non-string content (numbers, booleans, dicts)
        res = driver._determine_response([{"role": "user", "content": 12345}])
        assert isinstance(res, str)

        res = driver._determine_response([{"role": "user", "content": {"key": "val"}}])
        assert isinstance(res, str)

    def test_anthropic_driver_payload_formatting_robustness(self):
        # Empty messages - system is omitted when empty to comply with Anthropic API spec
        payload = format_anthropic_payload([])
        assert "system" not in payload
        assert len(payload["messages"]) == 1
        assert payload["messages"][0]["content"] == "Continue"

        # System and user messages with None content
        messages = [
            {"role": "system", "content": None},
            {"role": "user", "content": None},
            {"role": "assistant", "content": None},
        ]
        payload = format_anthropic_payload(messages)
        # Empty system content results in omitted system key
        assert "system" not in payload
        assert len(payload["messages"]) == 2
        assert payload["messages"][0]["content"] == ""
        assert payload["messages"][1]["content"] == ""

    def test_provider_factory_invalid_provider_rejection(self):
        # Invalid provider names raise ValueError
        with pytest.raises(ValueError) as excinfo:
            create_driver("non_existent_provider_xyz")
        assert "Unsupported provider" in str(excinfo.value)

        with pytest.raises(ValueError):
            create_driver("")

        with pytest.raises(ValueError):
            create_driver("   ")

    def test_round_begin_endpoint_invalid_round_value(self):
        client = TestClient(app)

        # 1. Unauthenticated request to protected endpoint returns 401
        res_unauth = client.post("/api/round/begin", json={"round": 1})
        assert res_unauth.status_code == 401
        assert res_unauth.json()["ok"] is False

        # 2. Authenticated request with invalid round value returns 400 Bad Request
        client.cookies.set("__session", "test_challenger_round_token")
        res = client.post("/api/round/begin", json={"round": "invalid_not_a_number"})
        assert res.status_code == 400
        assert res.json()["ok"] is False
        assert res.json()["error"] == "Invalid round number"

        # Negative round number returns 400 Bad Request
        res_neg = client.post("/api/round/begin", json={"round": -5})
        assert res_neg.status_code == 400
        assert res_neg.json()["ok"] is False

        # Null round returns 400 Bad Request
        res_null = client.post("/api/round/begin", json={"round": None})
        assert res_null.status_code == 400
        assert res_null.json()["ok"] is False
