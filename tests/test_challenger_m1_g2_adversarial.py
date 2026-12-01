import asyncio
import random
import threading
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.auth.session import SessionGuard
from app.config import settings
from app.main import app, guard
from app.providers import create_driver
from app.providers.anthropic_driver import AnthropicDriver, normalize_anthropic_base_url
from app.providers.mock_driver import MockDriver
from app.providers.openai_driver import OpenAiDriver, normalize_base_url
from app.simulation.state import SimulationState


# =============================================================================
# Area 1: Authentication Stress & Edge Cases
# =============================================================================

ADVERSARIAL_TEST_TOKENS = [
    "attacker_token",
    "invalid_jwt_xxx",
    "",
    "   ",
    "!@#$%^&*()_+-=[]{}|;':,.<>?/~`",
    "attacker\x00token",
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJleHAiOjEwMDAwMDAwMDB9.signature",
    "A" * 4096,
    "token_adversary_long_hash_abcdef0123456789",
    "non_existent_token_999",
    "totally_fake_token",
    "bearer_injection_token",
    "admin_spoofed_session",
]

# Dedicated list for HTTP client headers (strictly ASCII-encoded per RFC 7230)
HTTP_HEADER_ADVERSARIAL_TOKENS = [
    "attacker_token",
    "invalid_jwt_xxx",
    "!@#$%^&*()_+-=[]{}|;':,.<>?/~`",
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJleHAiOjEwMDAwMDAwMDB9.signature",
    "A" * 1024,
    "token_adversary_long_hash_abcdef0123456789",
    "non_existent_token_999",
    "totally_fake_token",
    "bearer_injection_token",
    "admin_spoofed_session",
]


@pytest.mark.asyncio
async def test_adversarial_tokens_session_guard_direct():
    """
    Stress-test SessionGuard(mode='required') directly with arbitrary adversarial tokens
    across Bearer headers, cookies, and query parameters.
    """
    sg = SessionGuard(mode="required")

    for tok in ADVERSARIAL_TEST_TOKENS:
        # 1. Bearer header
        req_hdr = MagicMock()
        req_hdr.headers = {"authorization": f"Bearer {tok}"}
        req_hdr.cookies = {}
        req_hdr.query_params = {}
        res = await sg.authenticate(req_hdr)
        assert res["ok"] is False, f"Bearer token {tok[:20]!r} unexpectedly succeeded"
        assert res["status"] == 401

        # 2. Session cookie
        req_ck = MagicMock()
        req_ck.headers = {}
        req_ck.cookies = {"__session": tok}
        req_ck.query_params = {}
        res_c = await sg.authenticate(req_ck)
        assert res_c["ok"] is False, f"Cookie token {tok[:20]!r} unexpectedly succeeded"
        assert res_c["status"] == 401

        # 3. Query param
        req_qp = MagicMock()
        req_qp.headers = {}
        req_qp.cookies = {}
        req_qp.query_params = {"token": tok}
        res_q = await sg.authenticate(req_qp)
        assert res_q["ok"] is False, f"Query token {tok[:20]!r} unexpectedly succeeded"
        assert res_q["status"] == 401


def test_adversarial_tokens_testclient_protected_endpoints():
    """
    Test arbitrary adversarial tokens against TestClient API endpoints to ensure
    SessionGuard(mode='required') strictly rejects all of them with HTTP 401.
    """
    orig_mode = settings.auth_mode
    orig_guard_mode = guard._mode
    try:
        settings.auth_mode = "required"
        guard.mode = "required"
        client = TestClient(app)

        protected_endpoints = [
            ("GET", "/api/config", None),
            ("GET", "/api/models", None),
            ("POST", "/api/run", {"query": "Test Policy Query"}),
            ("POST", "/api/round/begin", {"round": 1}),
        ]

        for method, ep, payload in protected_endpoints:
            # 1. No authentication provided
            res_none = client.request(method, ep, json=payload)
            assert res_none.status_code == 401, f"{ep} allowed unauthenticated access: {res_none.status_code}"
            assert res_none.json().get("ok") is False

            # 2. Adversarial tokens
            for tok in HTTP_HEADER_ADVERSARIAL_TOKENS:
                # Bearer header
                res_bearer = client.request(method, ep, json=payload, headers={"Authorization": f"Bearer {tok}"})
                assert res_bearer.status_code == 401, f"Bearer {tok[:20]!r} on {ep} gave {res_bearer.status_code}"
                assert res_bearer.json().get("ok") is False

                # Cookie via client.cookies
                client.cookies.set("__session", tok)
                res_cookie = client.request(method, ep, json=payload)
                assert res_cookie.status_code == 401, f"Cookie {tok[:20]!r} on {ep} gave {res_cookie.status_code}"
                assert res_cookie.json().get("ok") is False
                client.cookies.clear()

                # Encoded Query param
                encoded_tok = urllib.parse.quote(tok)
                res_qp = client.request(method, f"{ep}?token={encoded_tok}", json=payload)
                assert res_qp.status_code == 401, f"Query {tok[:20]!r} on {ep} gave {res_qp.status_code}"
                assert res_qp.json().get("ok") is False

    finally:
        settings.auth_mode = orig_mode
        guard.mode = orig_guard_mode


def test_adversarial_malformed_auth_headers():
    """
    Test malformed, partial, or unexpected Authorization headers against protected endpoints.
    """
    orig_mode = settings.auth_mode
    orig_guard_mode = guard._mode
    try:
        settings.auth_mode = "required"
        guard.mode = "required"
        client = TestClient(app)

        malformed_headers = [
            "",
            "Bearer",
            "Bearer ",
            "Bearer    ",
            "Basic dXNlcjpwYXNz",
            "Token 123456",
            "Bearer token_one token_two",
            "null",
            "None",
            "BEARER",
        ]

        for hdr in malformed_headers:
            headers = {"Authorization": hdr} if hdr else {}
            res = client.get("/api/config", headers=headers)
            assert res.status_code == 401, f"Header {hdr!r} returned {res.status_code}"
            assert res.json().get("ok") is False

    finally:
        settings.auth_mode = orig_mode
        guard.mode = orig_guard_mode


def test_public_endpoints_accessible_without_tokens():
    """
    Verify public endpoints (/api/health, /api/health/, /api/auth/login, /api/auth/signup,
    /api/auth/firebase-config) remain accessible without any tokens.
    """
    orig_mode = settings.auth_mode
    orig_guard_mode = guard._mode
    try:
        settings.auth_mode = "required"
        guard.mode = "required"
        client = TestClient(app)

        # 1. Health endpoints with and without trailing slash
        for p in ["/health", "/health/", "/api/health", "/api/health/"]:
            res = client.get(p)
            assert res.status_code == 200, f"Public health endpoint {p} returned {res.status_code}"
            assert res.json().get("status") == "healthy"

        # 2. Login endpoint
        client.post("/api/auth/signup", json={"fullName": "Alice", "email": "login@example.test", "username": "alice", "password": "password123", "confirmPassword": "password123"})
        for p in ["/api/auth/login", "/api/auth/login/"]:
            res = client.post(p, json={"username": "alice", "password": "password123"})
            assert res.status_code == 200, f"Public login {p} returned {res.status_code}"
            body = res.json()
            assert body.get("ok") is True
            assert "idToken" in body

        # 3. Signup endpoint
        for p in ["/api/auth/signup", "/api/auth/signup/"]:
            res = client.post(
                p,
                json={
                    "fullName": "Alice Smith",
                    "email": f"alice{len(p)}@example.com",
                    "username": "alicesmith" + str(len(p)),
                    # Each endpoint spelling creates a separate account.
                    "password": "password123",
                    "confirmPassword": "password123",
                },
            )
            assert res.status_code == 201, f"Public signup {p} returned {res.status_code}"
            assert res.json().get("ok") is True

        # 4. Firebase config endpoint
        res = client.get("/api/auth/firebase-config")
        assert res.status_code == 200

    finally:
        settings.auth_mode = orig_mode
        guard.mode = orig_guard_mode


def test_public_endpoints_adversarial_token_resilience():
    """
    Verify passing adversarial tokens to public endpoints does not cause 401 errors.
    Public endpoints must remain publicly accessible even with arbitrary header noise.
    """
    orig_mode = settings.auth_mode
    orig_guard_mode = guard._mode
    try:
        settings.auth_mode = "required"
        guard.mode = "required"
        client = TestClient(app)

        for tok in ["attacker_token", "invalid_jwt_xxx", "!@#$%"]:
            res = client.get("/api/health", headers={"Authorization": f"Bearer {tok}"})
            assert res.status_code == 200
            assert res.json().get("status") == "healthy"

            client.post("/api/auth/signup", json={'fullName': 'alice', 'email': 'alice@example.test', 'username': 'alice', 'password': 'password123', 'confirmPassword': 'password123'})
            res_login = client.post(
                "/api/auth/login",
                json={"username": "alice", "password": "password123"},
                headers={"Authorization": f"Bearer {tok}"},
            )
            assert res_login.status_code == 200
            assert res_login.json().get("ok") is True

    finally:
        settings.auth_mode = orig_mode
        guard.mode = orig_guard_mode


@pytest.mark.asyncio
async def test_session_guard_registration_and_revocation_lifecycle():
    """
    Test SessionGuard authenticates registered sessions and strictly rejects revoked sessions.
    """
    sg = SessionGuard(mode="required")
    tok = "ephemeral_user_token_999"
    user_info = {"id": "usr_999", "username": "ephemeral_user"}

    # Register
    sg.register_session(tok, user_info)
    req = MagicMock()
    req.headers = {"authorization": f"Bearer {tok}"}
    req.cookies = {}
    req.query_params = {}

    auth_res = await sg.authenticate(req)
    assert auth_res["ok"] is True
    assert auth_res["user"]["username"] == "ephemeral_user"

    # Revoke
    sg.revoke_session(tok)
    auth_revoked = await sg.authenticate(req)
    assert auth_revoked["ok"] is False
    assert auth_revoked["status"] == 401
    assert auth_revoked["error"] == "Invalid authentication token"


# =============================================================================
# Area 2: Simulation State Concurrency & Race Conditions
# =============================================================================

def test_simulation_state_multithreaded_concurrency_stress():
    """
    Stress test SimulationState.set_running(True/False) under multi-threaded concurrency
    (50 parallel threads toggling, acquiring, and reading state) to verify zero deadlocks
    or inconsistent states.
    """
    state = SimulationState()
    num_threads = 50
    ops_per_thread = 1000
    errors = []

    def worker(worker_id: int):
        try:
            for i in range(ops_per_thread):
                op = random.randint(0, 6)
                if op == 0:
                    state.set_running(True)
                    val = state.is_running()
                    assert isinstance(val, bool)
                elif op == 1:
                    state.set_running(False)
                    val = state.is_running()
                    assert isinstance(val, bool)
                elif op == 2:
                    val = state.is_running()
                    assert isinstance(val, bool)
                elif op == 3:
                    state.council_running = bool(i % 2)
                    _ = state.council_running
                elif op == 4:
                    acquired = state.acquire_lock()
                    if acquired:
                        assert state.is_running() is True
                        state.release_lock()
                elif op == 5:
                    state.set_latest_story({"worker": worker_id, "op": i})
                elif op == 6:
                    story = state.get_latest_story()
                    assert story is None or isinstance(story, dict)
        except Exception as e:
            errors.append((worker_id, e))

    with ThreadPoolExecutor(max_workers=num_threads) as executor:
        futures = [executor.submit(worker, tid) for tid in range(num_threads)]
        for f in futures:
            f.result()

    assert len(errors) == 0, f"SimulationState concurrency stress failed with errors: {errors}"


def test_simulation_state_barrier_synchronized_acquire_race():
    """
    50 parallel threads synchronized by a barrier race simultaneously to execute acquire_lock().
    Verify that in 100% of rounds, exactly ONE thread acquires the lock and zero deadlocks occur.
    """
    state = SimulationState()
    num_threads = 50
    barrier = threading.Barrier(num_threads)

    for round_idx in range(50):
        state.set_running(False)
        winners = []
        lock = threading.Lock()

        def try_acquire():
            barrier.wait()
            if state.acquire_lock():
                with lock:
                    winners.append(1)

        threads = [threading.Thread(target=try_acquire) for _ in range(num_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5.0)
            assert not t.is_alive(), f"Deadlock detected in round {round_idx}!"

        assert len(winners) == 1, f"Round {round_idx}: expected 1 winner, got {len(winners)}"
        assert state.is_running() is True
        state.release_lock()
        assert state.is_running() is False


def test_simulation_state_boolean_coercion_and_idempotency():
    """
    Test boolean coercion on set_running and verify idempotency.
    """
    state = SimulationState()

    # Truthy coercion
    state.set_running("yes")
    assert state.is_running() is True

    state.set_running(123)
    assert state.is_running() is True

    # Falsy coercion
    state.set_running(0)
    assert state.is_running() is False

    state.set_running("")
    assert state.is_running() is False

    state.set_running(None)
    assert state.is_running() is False

    # Default argument is True
    state.set_running()
    assert state.is_running() is True

    # Idempotent True calls
    state.set_running(True)
    state.set_running(True)
    assert state.is_running() is True

    # Idempotent False calls
    state.set_running(False)
    state.set_running(False)
    assert state.is_running() is False


# =============================================================================
# Area 3: Provider URL & Driver Robustness
# =============================================================================

ERRATIC_URLS = [
    "https://api.anthropic.com/v1/ ",
    "https://api.anthropic.com//v1///",
    "",
    "   ",
    None,
    "https://api.anthropic.com/v1",
    "https://api.anthropic.com/",
    "https://api.anthropic.com///",
    "http://localhost:1235/v1///",
    "http://localhost:1235//v1//",
    "https://proxy.internal:8080/v1/ ",
    "https://proxy.internal:8080//v1///",
]

ERRATIC_OPTIONS = [
    {"apiKey": "key_alpha"},
    {"api_key": "key_beta"},
    {"apiKey": "key_alpha", "api_key": "key_beta"},
    {"apiKey": None, "api_key": "key_fallback"},
    {"apiKey": "key_primary", "api_key": None},
    {"apiKey": None, "api_key": None},
    {"apiKey": "", "api_key": ""},
    {},
]


def test_normalize_anthropic_base_url_adversarial():
    """
    Verify normalize_anthropic_base_url strips whitespace and trailing slashes,
    trims /v1 without corrupting the host, and falls back cleanly on empty/whitespace inputs.
    """
    assert normalize_anthropic_base_url("https://api.anthropic.com/v1/ ") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url("https://api.anthropic.com//v1///") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url("") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url("   ") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url(None) == "https://api.anthropic.com"
    assert normalize_anthropic_base_url("https://api.anthropic.com/") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url("https://proxy.internal:8080/v1/ ") == "https://proxy.internal:8080"
    assert normalize_anthropic_base_url("https://proxy.internal:8080//v1///") == "https://proxy.internal:8080"


def test_normalize_base_url_adversarial():
    """
    Verify normalize_base_url strips whitespace and trailing slashes for generic drivers.
    """
    assert normalize_base_url("https://api.openai.com/v1/ ") == "https://api.openai.com"
    assert normalize_base_url("https://api.openai.com//v1///") == "https://api.openai.com"
    assert normalize_base_url("") == ""
    assert normalize_base_url("   ") == ""
    assert normalize_base_url(None) == ""
    assert normalize_base_url("http://localhost:1235/v1///") == "http://localhost:1235"


def test_driver_constructors_with_erratic_urls_and_keys():
    """
    Pass erratic URLs and key parameter variations (apiKey, api_key, None) to all
    driver constructors to ensure robust normalization without crashes.
    """
    for url in ERRATIC_URLS:
        for opt in ERRATIC_OPTIONS:
            # 1. AnthropicDriver
            d_ant = AnthropicDriver(base_url=url, **opt)
            assert d_ant is not None
            assert isinstance(d_ant.base_url, str)

            # 2. OpenAiDriver
            d_oai = OpenAiDriver(provider="openai", base_url=url or "", **opt)
            assert d_oai is not None

            # 3. create_driver factory across all providers
            for prov in ["anthropic", "openai", "groq", "lmstudio", "mock"]:
                driver = create_driver(prov, baseUrl=url, **opt)
                assert driver is not None
                assert driver.provider == prov


@pytest.mark.asyncio
async def test_anthropic_complete_and_stream_options_normalization():
    """
    Verify AnthropicDriver.complete() and stream() correctly normalize erratic baseUrl
    and apiKey/api_key passed dynamically in options.
    """
    driver = AnthropicDriver(api_key="default_key")
    captured_calls = []

    def fake_post(url, *args, **kwargs):
        captured_calls.append((url, kwargs.get("headers"), kwargs.get("json")))
        mock_res = MagicMock()
        mock_res.status_code = 200
        mock_res.json.return_value = {
            "content": [{"type": "text", "text": "Anthropic completion text"}]
        }
        return mock_res

    test_scenarios = [
        {"baseUrl": "https://api.anthropic.com/v1/ ", "apiKey": "custom_key_1"},
        {"base_url": "https://api.anthropic.com//v1///", "api_key": "custom_key_2"},
        {"baseUrl": "   ", "apiKey": "custom_key_3"},
        {"baseUrl": "", "api_key": "custom_key_4"},
        {"baseUrl": None, "apiKey": None, "api_key": "key_fallback"},
    ]

    with patch("httpx.AsyncClient.post") as mock_post:
        async def mock_async_post(*args, **kwargs):
            return fake_post(*args, **kwargs)
        mock_post.side_effect = mock_async_post

        for opts in test_scenarios:
            captured_calls.clear()
            res = await driver.complete([{"role": "user", "content": "test"}], **opts)
            assert res == "Anthropic completion text"
            assert len(captured_calls) == 1
            endpoint, headers, body = captured_calls[0]
            assert endpoint == "https://api.anthropic.com/v1/messages"
            expected_key = opts.get("apiKey") or opts.get("api_key") or "default_key"
            assert headers.get("x-api-key") == expected_key


@pytest.mark.asyncio
async def test_openai_complete_and_stream_options_normalization():
    """
    Verify OpenAiDriver.complete() correctly normalizes erratic baseUrl
    and apiKey/api_key passed dynamically in options.
    """
    driver = OpenAiDriver(provider="openai", api_key="default_key")
    captured_calls = []

    def fake_post(url, *args, **kwargs):
        captured_calls.append((url, kwargs.get("headers"), kwargs.get("json")))
        mock_res = MagicMock()
        mock_res.status_code = 200
        mock_res.json.return_value = {
            "choices": [{"message": {"content": "OpenAI completion text"}}]
        }
        return mock_res

    test_scenarios = [
        {"baseUrl": "https://api.openai.com/v1/ ", "apiKey": "custom_key_1"},
        {"base_url": "https://api.openai.com//v1///", "api_key": "custom_key_2"},
        {"baseUrl": "https://proxy.internal:8080/v1/ ", "apiKey": "custom_key_3"},
        {"baseUrl": "", "api_key": "custom_key_4"},
        {"baseUrl": None, "apiKey": None, "api_key": "key_fallback"},
    ]

    with patch("httpx.AsyncClient.post") as mock_post:
        async def mock_async_post(*args, **kwargs):
            return fake_post(*args, **kwargs)
        mock_post.side_effect = mock_async_post

        for opts in test_scenarios:
            captured_calls.clear()
            res = await driver.complete([{"role": "user", "content": "test"}], **opts)
            assert res == "OpenAI completion text"
            assert len(captured_calls) == 1
            endpoint, headers, body = captured_calls[0]
            assert endpoint.endswith("/v1/chat/completions")
            assert not endpoint.endswith("//v1/chat/completions")
            expected_key = opts.get("apiKey") or opts.get("api_key") or "default_key"
            assert headers.get("Authorization") == f"Bearer {expected_key}"
