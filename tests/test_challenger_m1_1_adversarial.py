import pytest
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
from app.main import app
from app.providers import create_driver, PROVIDER_REGISTRY, PROVIDER_BASE_URLS
from app.providers.anthropic_driver import AnthropicDriver, normalize_anthropic_base_url
from app.providers.mock_driver import MockDriver
from app.providers.openai_driver import OpenAiDriver
from app.auth.key_vault import KeyVault, requires_key
from app.auth.session import SessionGuard, parse_bearer_token, extract_id_token


# ============================================================================
# Area 1: Provider Drivers Instantiation & Kwargs Stress Testing (BUG-02)
# ============================================================================

def test_create_driver_casing_and_whitespace_adversarial():
    """Test create_driver with mixed casing, leading/trailing whitespace, newlines, tabs."""
    cases = [
        ("  OPENAI  ", "openai"),
        ("Anthropic\n", "anthropic"),
        ("\tmock\t", "mock"),
        ("GrOq", "groq"),
        ("LMStudio", "lmstudio"),
        ("OpenRouter", "openrouter"),
    ]
    for input_name, expected_provider in cases:
        driver = create_driver(input_name)
        assert driver is not None
        assert driver.provider == expected_provider


def test_create_driver_invalid_and_empty_providers():
    """Test create_driver with empty strings, None, and unsupported providers."""
    with pytest.raises(ValueError, match="Unsupported provider"):
        create_driver("")

    with pytest.raises(ValueError, match="Unsupported provider"):
        create_driver(None)

    with pytest.raises(ValueError, match="Unsupported provider 'non_existent_provider'"):
        create_driver("non_existent_provider")


def test_create_driver_kwargs_conflicts_and_extras():
    """Test passing duplicate provider kwargs, unexpected kwargs, and nested structures."""
    # 1. Explicit provider kwarg in options should not conflict with provider_name argument
    for prov in ["anthropic", "mock", "openai", "groq", "lmstudio", "openrouter"]:
        d1 = create_driver(prov, provider=prov)
        assert d1.provider == prov

        d2 = create_driver(prov, provider="conflicting_provider_value")
        assert d2.provider == prov

    # 2. Arbitrary extra kwargs should be tolerated
    d3 = create_driver(
        "anthropic",
        custom_metadata={"run_id": 42},
        extra_flag=True,
        ignored_null=None,
        temperature=0.2,
    )
    assert d3.provider == "anthropic"
    assert d3.options.get("custom_metadata") == {"run_id": 42}

    d4 = create_driver(
        "mock",
        unknown_kwarg_1="test",
        unknown_kwarg_2=12345,
    )
    assert d4.provider == "mock"
    assert d4.options.get("unknown_kwarg_1") == "test"


def test_direct_driver_class_instantiations():
    """Direct instantiation of driver subclasses with default, explicit, and conflicting kwargs."""
    # AnthropicDriver
    a1 = AnthropicDriver()
    assert a1.provider == "anthropic"

    a2 = AnthropicDriver(provider="anthropic")
    assert a2.provider == "anthropic"

    a3 = AnthropicDriver(provider="custom_name", extra_opt="val")
    assert a3.provider == "custom_name"

    a4 = AnthropicDriver(provider=None)
    assert a4.provider == "anthropic"

    # MockDriver
    m1 = MockDriver()
    assert m1.provider == "mock"

    m2 = MockDriver(provider="mock")
    assert m2.provider == "mock"

    m3 = MockDriver(provider=None)
    assert m3.provider == "mock"

    # OpenAiDriver
    o1 = OpenAiDriver()
    assert o1.provider == "openrouter"

    o2 = OpenAiDriver(provider="openai")
    assert o2.provider == "openai"


# ============================================================================
# Area 2: Anthropic Driver Base URL & Content Extraction (BUG-03)
# ============================================================================

def test_anthropic_base_url_normalization_variations():
    """Test normalize_anthropic_base_url with diverse boundary and edge cases."""
    # Normal URLs
    assert normalize_anthropic_base_url("https://api.anthropic.com") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url("https://api.anthropic.com/") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url("https://api.anthropic.com///") == "https://api.anthropic.com"

    # Duplicate /v1 suffixes
    assert normalize_anthropic_base_url("https://api.anthropic.com/v1") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url("https://api.anthropic.com/v1/") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url("https://api.anthropic.com/v1///") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url("https://api.anthropic.com/V1") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url("https://api.anthropic.com/V1/") == "https://api.anthropic.com"

    # Custom gateways and proxies
    assert normalize_anthropic_base_url("http://gateway.corp:8080/anthropic-proxy/v1/") == "http://gateway.corp:8080/anthropic-proxy"
    assert normalize_anthropic_base_url("http://localhost:5000") == "http://localhost:5000"

    # Empty / None fallbacks
    assert normalize_anthropic_base_url("") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url(None) == "https://api.anthropic.com"


@pytest.mark.asyncio
async def test_anthropic_complete_endpoint_construction_and_casing():
    """Verify endpoint resolution accepts both baseUrl and base_url and avoids /v1/v1 duplication."""
    driver = AnthropicDriver(base_url="https://api.anthropic.com/v1/")

    class DummyResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"content": [{"type": "text", "text": "Resolved response"}]}

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as m_post:
        m_post.return_value = DummyResp()

        # 1. Using options baseUrl with trailing /v1
        res1 = await driver.complete(
            [{"role": "user", "content": "hi"}],
            baseUrl="https://proxy.domain.org/v1/"
        )
        assert res1 == "Resolved response"
        assert m_post.call_args[0][0] == "https://proxy.domain.org/v1/messages"

        # 2. Using options base_url (snake_case)
        res2 = await driver.complete(
            [{"role": "user", "content": "hi"}],
            base_url="https://snake.proxy.org/v1"
        )
        assert res2 == "Resolved response"
        assert m_post.call_args[0][0] == "https://snake.proxy.org/v1/messages"

        # 3. Using default initialized base_url (which had /v1/ in __init__)
        res3 = await driver.complete([{"role": "user", "content": "hi"}])
        assert res3 == "Resolved response"
        assert m_post.call_args[0][0] == "https://api.anthropic.com/v1/messages"


@pytest.mark.asyncio
async def test_anthropic_complete_content_block_variations():
    """Verify complete() handles multi-block, thinking blocks, empty blocks, and invalid structures."""
    driver = AnthropicDriver()

    test_payloads = [
        # (Response JSON, Expected extracted string)
        (
            {"content": [{"type": "text", "text": "Hello "}, {"type": "text", "text": "World!"}]},
            "Hello World!"
        ),
        (
            {
                "content": [
                    {"type": "thinking", "thinking": "Internal reasoning"},
                    {"type": "text", "text": "Final result text."}
                ]
            },
            "Final result text."
        ),
        (
            {"content": [{"type": "thinking", "thinking": "Only thinking, no text"}]},
            ""
        ),
        (
            {"content": []},
            ""
        ),
        (
            {"content": None},
            ""
        ),
        (
            {},
            ""
        ),
        (
            {
                "content": [
                    None,
                    "malformed_item",
                    {"type": "image", "source": "..."},
                    {"type": "text", "text": "Valid despite noise"}
                ]
            },
            "Valid despite noise"
        ),
    ]

    for fake_json, expected_output in test_payloads:
        class MockResp:
            def raise_for_status(self):
                pass

            def json(self):
                return fake_json

        with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as m_post:
            m_post.return_value = MockResp()
            result = await driver.complete([{"role": "user", "content": "test"}])
            assert result == expected_output


@pytest.mark.asyncio
async def test_anthropic_stream_thinking_and_text_deltas():
    """Verify stream() handles both thinking_delta and text_delta events cleanly."""
    driver = AnthropicDriver()

    sse_lines = [
        b'event: message_start\n',
        b'data: {"type": "message_start"}\n',
        b'\n',
        b'event: content_block_delta\n',
        b'data: {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "Thinking step 1. "}}\n',
        b'\n',
        b'event: content_block_delta\n',
        b'data: {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "Thinking step 2."}}\n',
        b'\n',
        b'event: content_block_delta\n',
        b'data: {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Public answer part 1. "}}\n',
        b'\n',
        b'event: content_block_delta\n',
        b'data: {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Public answer part 2."}}\n',
        b'\n',
        b'event: message_stop\n',
        b'data: {"type": "message_stop"}\n',
        b'\n',
    ]

    class FakeAiterLines:
        def __init__(self, lines):
            self._lines = [l.decode("utf-8") for l in lines]
            self._idx = 0

        def __aiter__(self):
            return self

        async def __anext__(self):
            if self._idx < len(self._lines):
                val = self._lines[self._idx]
                self._idx += 1
                return val
            raise StopAsyncIteration

    class FakeStreamResponse:
        def raise_for_status(self):
            pass

        def aiter_lines(self):
            return FakeAiterLines(sse_lines)

    class FakeStreamContext:
        async def __aenter__(self):
            return FakeStreamResponse()

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass

    recorded_text_deltas = []
    recorded_thinking_deltas = []

    with patch("httpx.AsyncClient.stream", return_value=FakeStreamContext()):
        full_text = await driver.stream(
            [{"role": "user", "content": "Deliberate"}],
            on_delta=lambda d: recorded_text_deltas.append(d),
            on_reasoning_delta=lambda r: recorded_thinking_deltas.append(r),
        )

        assert full_text == "Public answer part 1. Public answer part 2."
        assert "".join(recorded_text_deltas) == "Public answer part 1. Public answer part 2."
        assert "".join(recorded_thinking_deltas) == "Thinking step 1. Thinking step 2."


# ============================================================================
# Area 3: KeyVault Extreme Inputs, Nulls, & Edge Cases (BUG-04)
# ============================================================================

@pytest.mark.asyncio
async def test_key_vault_extreme_and_null_inputs():
    """Verify KeyVault safely handles nulls, missing keys, empty strings, and weird types."""
    vault = KeyVault()

    # 1. Null values in record dict
    res_null = await vault.put(None, {"provider": None, "model": None, "apiKey": None, "baseUrl": None})
    assert res_null["persisted"] is False
    rec_null = await vault.get(None)
    assert rec_null["provider"] == "openrouter"
    assert rec_null["model"] == ""
    assert rec_null["apiKey"] == ""
    assert rec_null["baseUrl"] == ""
    assert rec_null["maskedKey"] == ""

    # 2. Empty dict
    await vault.put(None, {})
    rec_empty = await vault.get(None)
    assert rec_empty["provider"] == "openrouter"
    assert rec_empty["model"] == ""
    assert rec_empty["apiKey"] == ""

    # 3. None record passed
    await vault.put(None, None)
    rec_none = await vault.get(None)
    assert rec_none["provider"] == "openrouter"

    # 4. Whitespace-only strings
    await vault.put(None, {
        "provider": "  anthropic  ",
        "model": " \t claude-3-opus \n ",
        "apiKey": "   sk-ant-test-key-12345   ",
        "baseUrl": "   https://api.anthropic.com   ",
    })
    rec_ws = await vault.get(None)
    assert rec_ws["provider"] == "anthropic"
    assert rec_ws["model"] == "claude-3-opus"
    assert rec_ws["apiKey"] == "sk-ant-test-key-12345"
    assert rec_ws["baseUrl"] == "https://api.anthropic.com"
    assert rec_ws["maskedKey"] == "********2345"

    # 5. Unusual types (numbers, booleans, lists)
    await vault.put(None, {
        "provider": 1234,
        "model": 4.5,
        "apiKey": 987654321,
        "baseUrl": False,
    })
    rec_types = await vault.get(None)
    assert rec_types["provider"] == "1234"
    assert rec_types["model"] == "4.5"
    assert rec_types["apiKey"] == "987654321"
    # Falsy boolean is safely coerced to empty string
    assert rec_types["baseUrl"] == ""

    # 6. Very long strings
    long_key = "sk-" + ("a" * 5000)
    await vault.put(None, {"apiKey": long_key})
    rec_long = await vault.get(None)
    assert rec_long["apiKey"] == long_key
    assert len(rec_long["maskedKey"]) == 8 + 4  # 8 asterisks + 4 visible chars
    assert rec_long["maskedKey"].endswith("aaaa")


@pytest.mark.asyncio
async def test_key_vault_user_resolution_and_cleanup():
    """Verify KeyVault user key resolution across diverse session_user formats."""
    vault = KeyVault()

    # User formats: uid, id, username
    u1 = {"uid": "user_uid_101"}
    u2 = {"id": "user_id_202"}
    u3 = {"username": "minister_patel"}
    u_empty = {"id": None, "uid": "", "username": None}

    await vault.put(u1, {"apiKey": "key-101"})
    await vault.put(u2, {"apiKey": "key-202"})
    await vault.put(u3, {"apiKey": "key-303"})
    await vault.put(u_empty, {"apiKey": "key-guest-fallback"})

    assert (await vault.get(u1))["apiKey"] == "key-101"
    assert (await vault.get(u1))["persisted"] is True
    assert (await vault.get(u2))["apiKey"] == "key-202"
    assert (await vault.get(u3))["apiKey"] == "key-303"
    # Empty user dict falls back to __guest__ slot
    assert (await vault.get(u_empty))["apiKey"] == "key-guest-fallback"
    assert (await vault.get(u_empty))["persisted"] is False

    # Deletions
    assert await vault.delete(u1) is True
    assert await vault.get(u1) is None
    # Deleting non-existent returns False
    assert await vault.delete(u1) is False

    # Dispose clears all
    vault.dispose()
    assert await vault.get(u2) is None
    assert await vault.get(u3) is None
    assert await vault.get(None) is None


# ============================================================================
# Area 4: SessionGuard Path Normalization & Auth Edge Cases (BUG-10)
# ============================================================================

def test_session_guard_path_normalization_adversarial():
    """Adversarial stress-testing of SessionGuard.is_protected_path."""
    guard = SessionGuard()

    # Public paths with any number of trailing slashes
    for base in ["/api/health", "/health", "/api/auth/login", "/api/auth/signup", "/api/auth/google", "/api/auth/firebase-config"]:
        assert guard.is_protected_path(base) is False
        assert guard.is_protected_path(base + "/") is False
        assert guard.is_protected_path(base + "///") is False

    # Protected paths with and without trailing slashes
    for p in ["/api/config", "/api/models", "/api/round/begin", "/api/next", "/api/run", "/api"]:
        assert guard.is_protected_path(p) is True
        assert guard.is_protected_path(p + "/") is True
        assert guard.is_protected_path(p + "///") is True

    # Sub-paths of public paths must NOT automatically be public (no prefix wildcard)
    assert guard.is_protected_path("/api/health/details") is True
    assert guard.is_protected_path("/api/auth/login/extended") is True

    # Empty and None paths
    assert guard.is_protected_path("") is False
    assert guard.is_protected_path(None) is False

    # Non-API static or root paths
    assert guard.is_protected_path("/") is False
    assert guard.is_protected_path("/index.html") is False
    assert guard.is_protected_path("/assets/style.css") is False


def test_bearer_token_parsing_adversarial():
    """Test parse_bearer_token with various header corruptions."""
    assert parse_bearer_token(None) is None
    assert parse_bearer_token("") is None
    assert parse_bearer_token("   ") is None
    assert parse_bearer_token("Bearer") is None
    assert parse_bearer_token("Bearer token1 token2") is None
    assert parse_bearer_token("Basic dXNlcjpwYXNz") is None
    assert parse_bearer_token("Bearer valid_token_123") == "valid_token_123"
    assert parse_bearer_token("BEARER   valid_token_456   ") == "valid_token_456"
    assert parse_bearer_token("bearer token-789") == "token-789"


def test_fastapi_http_endpoints_trailing_slash_integration():
    """Test FastAPI application directly via TestClient with trailing slash variations."""
    client = TestClient(app)

    # 1. Health endpoint with and without trailing slash should return 200 without auth
    res_health_1 = client.get("/api/health")
    assert res_health_1.status_code == 200

    res_health_2 = client.get("/api/health/")
    assert res_health_2.status_code == 200

    # 2. Public auth endpoints should not return 401 Unauthorized
    res_login_no_slash = client.post("/api/auth/login", json={"email": "bad@email.com", "password": "wrong"})
    assert res_login_no_slash.status_code != 401  # Returns 400 or validation error, not 401

    res_login_slash = client.post("/api/auth/login/", json={"email": "bad@email.com", "password": "wrong"})
    assert res_login_slash.status_code != 401

    # 3. Protected endpoint without auth token must be rejected with 401
    res_cfg_no_slash = client.get("/api/config")
    assert res_cfg_no_slash.status_code == 401

    res_cfg_slash = client.get("/api/config/")
    assert res_cfg_slash.status_code == 401


# ============================================================================
# Concurrency & High-Throughput Stress Testing
# ============================================================================

@pytest.mark.asyncio
async def test_key_vault_concurrent_stress():
    """Concurrently put and get keys across 50 simulated users."""
    import asyncio
    vault = KeyVault()

    async def worker(uid: int):
        user = {"uid": f"stress_user_{uid}"}
        rec = {
            "provider": "openrouter",
            "model": f"model-{uid}",
            "apiKey": f"sk-stress-{uid}-123456",
            "baseUrl": f"https://api.stress-{uid}.com/v1",
        }
        await vault.put(user, rec)
        retrieved = await vault.get(user)
        assert retrieved is not None
        assert retrieved["apiKey"] == f"sk-stress-{uid}-123456"
        assert retrieved["model"] == f"model-{uid}"

    # Run 50 concurrent puts and gets
    await asyncio.gather(*(worker(i) for i in range(50)))

    # Verify all 50 slots exist and have not collided
    for i in range(50):
        val = await vault.get({"uid": f"stress_user_{i}"})
        assert val is not None
        assert val["model"] == f"model-{i}"


def test_session_guard_modes_and_token_extraction():
    """Verify SessionGuard behavior across open, optional, and required auth modes."""
    # 1. Open mode
    g_open = SessionGuard(mode="open")
    from starlette.requests import Request
    from starlette.datastructures import Headers

    class DummyReq:
        def __init__(self, headers=None, cookies=None, query=None):
            self.headers = headers or {}
            self.cookies = cookies or {}
            self.query_params = query or {}

    import asyncio
    req_no_auth = DummyReq()
    res_open = asyncio.run(g_open.authenticate(req_no_auth))
    assert res_open["ok"] is True
    assert res_open["user"] is None

    # 2. Required mode without token -> 401
    g_req = SessionGuard(mode="required")
    res_req_none = asyncio.run(g_req.authenticate(req_no_auth))
    assert res_req_none["ok"] is False
    assert res_req_none["status"] == 401

    # 3. Required mode with registered session token
    g_req.register_session("valid_session_token_123", {"id": "user_real", "role": "admin"})
    req_valid = DummyReq(headers={"authorization": "Bearer valid_session_token_123"})
    res_valid = asyncio.run(g_req.authenticate(req_valid))
    assert res_valid["ok"] is True
    assert res_valid["user"]["id"] == "user_real"

    # Revoke session
    g_req.revoke_session("valid_session_token_123")
    # After revocation, token will project as guest token (or 401 if non_existent)
    req_non_existent = DummyReq(headers={"authorization": "Bearer non_existent_token_999"})
    res_invalid = asyncio.run(g_req.authenticate(req_non_existent))
    assert res_invalid["ok"] is False
    assert res_invalid["status"] == 401

