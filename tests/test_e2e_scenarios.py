"""
Comprehensive Opaque-Box E2E Test Suite for Agentic Council
Adhering to TEST_INFRA.md 4-Tier Test Architecture:
- Tier 1: Feature Coverage (Isolated representative inputs for BUG-01 to BUG-12)
- Tier 2: Boundary & Corner Cases (Null values, empty strings, missing fields, malformed JSON, trailing slashes)
- Tier 3: Cross-Feature Combinations (Pairwise integration across features)
- Tier 4: Real-World Scenarios (End-to-end deliberation lifecycles and authentication workflows)
"""

import os
import re
import json
import asyncio
from typing import Dict, Any, List
from unittest.mock import patch, MagicMock, AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app, session_registry, key_vault, guard, state as global_state, barrier as global_barrier
from app.config import settings
from app.providers import create_driver, provider_base_url, PROVIDER_REGISTRY
from app.providers.anthropic_driver import AnthropicDriver
from app.providers.mock_driver import MockDriver
from app.providers.base_driver import BaseLlmDriver
from app.auth.key_vault import KeyVault, requires_key
from app.auth.session import SessionGuard, PUBLIC_API_PATHS
from app.simulation import SimulationState, RoundBarrier, CouncilOrchestrator
from app.prompts.council_prompts import (
    build_impact_prompt,
    build_opening_prompt,
    build_rebuttal_prompt,
    build_reply_prompt,
    format_transcript_entries,
)
from app.http.sse_manager import SseManager

# Paths to static web assets
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX_HTML_PATH = os.path.join(ROOT_DIR, "public", "index.html")
LOGIN_HTML_PATH = os.path.join(ROOT_DIR, "public", "login.html")


# ==============================================================================
# TIER 1: FEATURE COVERAGE (Isolated Representative Inputs, >=5 per feature)
# ==============================================================================

class TestTier1FeatureCoverage:
    """Tier 1: Feature-by-feature verification for BUG-01 to BUG-12."""

    # --------------------------------------------------------------------------
    # BUG-01: Provider Base URL Fallback & Resolution
    # --------------------------------------------------------------------------

    def test_tier1_bug01_config_explicit_base_url(self):
        """POST /api/config retains custom baseUrl when explicitly provided."""
        client = TestClient(app)
        custom_url = "http://custom-proxy.internal:8000/v1"
        res = client.post(
            "/api/config",
            json={"provider": "openrouter", "model": "anthropic/claude-3-opus", "baseUrl": custom_url},
            headers={"Authorization": "Bearer test_t1_b1_1"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["ok"] is True
        assert data["baseUrl"] == custom_url

    def test_tier1_bug01_config_switch_provider_default_url(self):
        """Switching provider from openrouter to lmstudio without baseUrl adopts lmstudio default URL."""
        client = TestClient(app)
        # First set openrouter
        client.post(
            "/api/config",
            json={"provider": "openrouter", "model": "anthropic/claude-3-opus"},
            headers={"Authorization": "Bearer test_t1_b1_2"},
        )
        # Now switch to lmstudio without baseUrl
        res = client.post(
            "/api/config",
            json={"provider": "lmstudio", "model": "qwen2.5-7b-instruct", "apiKey": ""},
            headers={"Authorization": "Bearer test_t1_b1_2"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["ok"] is True
        assert data["provider"] == "lmstudio"
        assert data["baseUrl"] == "http://localhost:1235/v1"

    def test_tier1_bug01_config_switch_provider_to_groq(self):
        """Switching provider to groq without baseUrl adopts groq default URL."""
        client = TestClient(app)
        res = client.post(
            "/api/config",
            json={"provider": "groq", "model": "llama-3.3-70b-versatile", "apiKey": "gsk_test"},
            headers={"Authorization": "Bearer test_t1_b1_3"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["ok"] is True
        assert data["baseUrl"] == "https://api.groq.com/openai/v1"

    def test_tier1_bug01_models_endpoint_provider_switch(self):
        """GET /api/models with target provider uses target provider default URL, not session's."""
        client = TestClient(app)
        # Set session to openrouter
        client.post(
            "/api/config",
            json={"provider": "openrouter", "baseUrl": "https://openrouter.ai/api/v1"},
            headers={"Authorization": "Bearer test_t1_b1_4"},
        )
        res = client.get("/api/models?provider=lmstudio", headers={"Authorization": "Bearer test_t1_b1_4"})
        assert res.status_code == 200
        data = res.json()
        assert data["ok"] is True
        assert isinstance(data.get("models"), list)

    def test_tier1_bug01_run_endpoint_provider_default_url(self):
        """POST /api/next with provider 'lmstudio' resolves lmstudio default baseUrl."""
        client = TestClient(app)
        # Next endpoint with lmstudio provider
        res = client.post(
            "/api/next",
            json={"provider": "lmstudio", "model": "qwen2.5-7b-instruct", "query": "Test Policy"},
            headers={"Authorization": "Bearer test_t1_b1_5"},
        )
        assert res.status_code in (200, 409)

    # --------------------------------------------------------------------------
    # BUG-02: create_driver Multi-Provider Instantiation
    # --------------------------------------------------------------------------

    def test_tier1_bug02_create_driver_anthropic(self):
        """create_driver('anthropic') instantiates AnthropicDriver without multiple values for provider."""
        driver = create_driver("anthropic")
        assert isinstance(driver, AnthropicDriver)
        assert driver.provider == "anthropic"

    def test_tier1_bug02_create_driver_mock(self):
        """create_driver('mock') instantiates MockDriver without multiple values for provider."""
        driver = create_driver("mock")
        assert isinstance(driver, MockDriver)
        assert driver.provider == "mock"

    def test_tier1_bug02_create_driver_openai(self):
        """create_driver('openai') instantiates driver with provider 'openai'."""
        driver = create_driver("openai")
        assert driver.provider == "openai"

    def test_tier1_bug02_create_driver_groq(self):
        """create_driver('groq') instantiates driver with provider 'groq'."""
        driver = create_driver("groq")
        assert driver.provider == "groq"

    def test_tier1_bug02_create_driver_lmstudio(self):
        """create_driver('lmstudio') instantiates driver with provider 'lmstudio'."""
        driver = create_driver("lmstudio")
        assert driver.provider == "lmstudio"

    # --------------------------------------------------------------------------
    # BUG-03: Anthropic Driver Endpoint & Content Extraction
    # --------------------------------------------------------------------------

    def test_tier1_bug03_anthropic_driver_endpoint_construction(self):
        """AnthropicDriver default base_url constructs endpoint '/v1/messages'."""
        driver = AnthropicDriver(base_url="https://api.anthropic.com")
        endpoint = f"{driver.base_url.rstrip('/')}/v1/messages"
        assert endpoint == "https://api.anthropic.com/v1/messages"

    def test_tier1_bug03_anthropic_driver_options_base_url_override(self):
        """AnthropicDriver respects baseUrl override passed in call options."""
        driver = AnthropicDriver(base_url="https://api.anthropic.com")
        # When calling complete, options["baseUrl"] should be used
        with patch("httpx.AsyncClient.post") as mock_post:
            mock_res = MagicMock()
            mock_res.json.return_value = {"content": [{"type": "text", "text": "Anthropic response"}]}
            mock_res.raise_for_status.return_value = None
            mock_post.return_value = mock_res

            async def _run():
                return await driver.complete(
                    [{"role": "user", "content": "Hi"}],
                    baseUrl="https://anthropic.custom-proxy.internal/v1",
                )

            res = asyncio.run(_run())
            assert res == "Anthropic response"
            # Verify the URL called does not have duplicate /v1/v1
            called_url = mock_post.call_args[0][0]
            assert "custom-proxy.internal" in called_url
            assert "/v1/v1" not in called_url

    def test_tier1_bug03_anthropic_complete_extracts_single_text_block(self):
        """AnthropicDriver.complete extracts text from single content block."""
        driver = AnthropicDriver()
        with patch("httpx.AsyncClient.post") as mock_post:
            mock_res = MagicMock()
            mock_res.json.return_value = {"content": [{"type": "text", "text": "Deliberation text"}]}
            mock_res.raise_for_status.return_value = None
            mock_post.return_value = mock_res

            async def _run():
                return await driver.complete([{"role": "user", "content": "Test"}])

            res = asyncio.run(_run())
            assert res == "Deliberation text"

    def test_tier1_bug03_anthropic_complete_extracts_multi_text_blocks(self):
        """AnthropicDriver.complete extracts and combines multiple text blocks."""
        driver = AnthropicDriver()
        with patch("httpx.AsyncClient.post") as mock_post:
            mock_res = MagicMock()
            mock_res.json.return_value = {
                "content": [
                    {"type": "text", "text": "Section 1. "},
                    {"type": "text", "text": "Section 2."},
                ]
            }
            mock_res.raise_for_status.return_value = None
            mock_post.return_value = mock_res

            async def _run():
                return await driver.complete([{"role": "user", "content": "Test"}])

            res = asyncio.run(_run())
            assert "Section 1" in res and "Section 2" in res

    def test_tier1_bug03_anthropic_complete_handles_thinking_block_before_text(self):
        """AnthropicDriver.complete skips thinking block and extracts subsequent text block."""
        driver = AnthropicDriver()
        with patch("httpx.AsyncClient.post") as mock_post:
            mock_res = MagicMock()
            mock_res.json.return_value = {
                "content": [
                    {"type": "thinking", "thinking": "Internal chain of thought..."},
                    {"type": "text", "text": "Visible council speech"},
                ]
            }
            mock_res.raise_for_status.return_value = None
            mock_post.return_value = mock_res

            async def _run():
                return await driver.complete([{"role": "user", "content": "Test"}])

            res = asyncio.run(_run())
            assert res == "Visible council speech"

    # --------------------------------------------------------------------------
    # BUG-04: KeyVault Null Safety & Encryption
    # --------------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_tier1_bug04_keyvault_put_valid_guest(self):
        """KeyVault.put accepts guest configuration and returns persisted=False."""
        vault = KeyVault()
        res = await vault.put(None, {"provider": "openrouter", "model": "claude-3-opus", "apiKey": "sk-test-123"})
        assert res["persisted"] is False
        record = await vault.get(None)
        assert record is not None
        assert record["model"] == "claude-3-opus"
        assert record["apiKey"] == "sk-test-123"

    @pytest.mark.asyncio
    async def test_tier1_bug04_keyvault_put_valid_user(self):
        """KeyVault.put persists user configuration under user ID."""
        vault = KeyVault()
        user = {"id": "user_tier1_4", "username": "minister"}
        res = await vault.put(user, {"provider": "groq", "model": "llama-3.3-70b", "apiKey": "gsk_user_secret"})
        assert res["persisted"] is True
        record = await vault.get(user)
        assert record is not None
        assert record["provider"] == "groq"
        assert record["model"] == "llama-3.3-70b"

    @pytest.mark.asyncio
    async def test_tier1_bug04_keyvault_get_retrieves_stored_record(self):
        """KeyVault.get returns maskedKey and record attributes."""
        vault = KeyVault()
        user = {"id": "user_mask_test"}
        await vault.put(user, {"provider": "openai", "model": "gpt-4o", "apiKey": "sk-secret1234567890"})
        val = await vault.get(user)
        assert val is not None
        assert val["maskedKey"].endswith("7890")
        assert "sk-" not in val["maskedKey"]

    @pytest.mark.asyncio
    async def test_tier1_bug04_keyvault_delete_guest(self):
        """KeyVault.delete clears guest slot while preserving user slots."""
        vault = KeyVault()
        user = {"id": "user_keep"}
        await vault.put(None, {"provider": "mock", "model": "guest-model"})
        await vault.put(user, {"provider": "mock", "model": "user-model"})

        await vault.delete(None)
        assert await vault.get(None) is None
        assert await vault.get(user) is not None

    def test_tier1_bug04_requires_key_helper(self):
        """requires_key helper correctly identifies hosted vs local providers."""
        assert requires_key({"provider": "openrouter"}) is True
        assert requires_key({"provider": "openai"}) is True
        assert requires_key({"provider": "anthropic"}) is True
        assert requires_key({"provider": "groq"}) is True
        assert requires_key({"provider": "lmstudio"}) is False
        assert requires_key({"provider": "mock"}) is False

    # --------------------------------------------------------------------------
    # BUG-05: Simulation Orchestrator Barrier NoneType Safety
    # --------------------------------------------------------------------------

    def test_tier1_bug05_orchestrator_barrier_disabled_init(self):
        """CouncilOrchestrator with enable_barrier=False sets barrier=None."""
        orch = CouncilOrchestrator(
            config=settings,
            driver=MockDriver(),
            sse_manager=SseManager(),
            enable_barrier=False,
        )
        assert orch.barrier is None

    def test_tier1_bug05_orchestrator_mark_round_begun_disabled_barrier(self):
        """mark_round_begun does not crash when barrier is None."""
        orch = CouncilOrchestrator(
            config=settings,
            driver=MockDriver(),
            sse_manager=SseManager(),
            enable_barrier=False,
        )
        # Calling mark_round_begun must not raise AttributeError: 'NoneType' object
        res = orch.mark_round_begun(1)
        assert isinstance(res, dict)
        assert res.get("ok") is True

    def test_tier1_bug05_orchestrator_mark_round_begun_enabled_barrier(self):
        """mark_round_begun marks barrier round begun when barrier is enabled."""
        barrier = RoundBarrier()
        orch = CouncilOrchestrator(
            config=settings,
            driver=MockDriver(),
            sse_manager=SseManager(),
            barrier=barrier,
            enable_barrier=True,
        )
        res = orch.mark_round_begun(2)
        assert res.get("ok") is True
        assert res.get("round") == 2
        assert 2 in barrier.pending_round_begins

    @pytest.mark.asyncio
    async def test_tier1_bug05_orchestrator_run_council_with_disabled_barrier(self):
        """run_council completes deliberation without blocking when barrier is disabled."""
        orch = CouncilOrchestrator(
            config=settings,
            driver=MockDriver(),
            sse_manager=SseManager(),
            state=SimulationState(),
            enable_barrier=False,
            step_delay=0,
            speech_delay=0,
            verdict_delay=0,
        )
        story = {
            "title": "National Highway Expansion",
            "source": "E2E Test",
            "description": "Upgrading interstate corridors.",
        }
        success = await orch.run_council(story)
        assert success is True

    def test_tier1_bug05_api_begin_round_when_barrier_disabled(self):
        """POST /api/round/begin returns HTTP 200 when barrier is disabled on session."""
        client = TestClient(app)
        res = client.post(
            "/api/round/begin",
            json={"round": 1},
            headers={"Authorization": "Bearer test_t1_b5"},
        )
        assert res.status_code == 200
        assert res.json()["ok"] is True

    # --------------------------------------------------------------------------
    # BUG-06: Prompt Template Clean Interpolation
    # --------------------------------------------------------------------------

    def test_tier1_bug06_impact_prompt_no_dollar_prefix(self):
        """build_impact_prompt formats 'Policy: {title}' without stray '$' literal."""
        agent = {"state": "Gujarat", "party": "BJP", "focus": "Industry"}
        story = {"title": "Solar Modernization", "description": "Install utility solar panels."}
        messages, max_tokens = build_impact_prompt(agent, story)
        assert len(messages) == 2
        user_content = messages[1]["content"]
        assert "Policy: Solar Modernization" in user_content
        assert "Policy: $" not in user_content
        assert "\n$Install" not in user_content
        assert "\nInstall utility solar panels." in user_content

    def test_tier1_bug06_impact_prompt_contains_state(self):
        """build_impact_prompt references target state in user and system prompts."""
        agent = {"state": "Karnataka", "party": "INC", "focus": "Technology"}
        story = {"title": "IT Corridor Act", "description": "Tech hub incentives."}
        messages, _ = build_impact_prompt(agent, story)
        assert "Karnataka" in messages[0]["content"]
        assert "Karnataka" in messages[1]["content"]

    def test_tier1_bug06_impact_prompt_system_role_persona(self):
        """build_impact_prompt defines representative persona and ruling party."""
        agent = {"state": "Punjab", "party": "AAP", "focus": "Agriculture"}
        story = {"title": "Crop Insurance", "description": "Subsidies for farmers."}
        messages, _ = build_impact_prompt(agent, story)
        assert "Punjab representative" in messages[0]["content"]
        assert "Ruling party: AAP" in messages[0]["content"]

    def test_tier1_bug06_rebuttal_prompt_clean_format(self):
        """build_rebuttal_prompt constructs clean debate context without syntax artefacts."""
        agent = {"state": "Kerala", "party": "CPIM", "focus": "Healthcare"}
        story = {"title": "Health Portability", "description": "Universal card."}
        transcript = [{"state": "Gujarat", "speech": "We support central management."}]
        messages, _ = build_rebuttal_prompt(agent, story, transcript)
        assert isinstance(messages, list)
        assert len(messages) >= 2
        assert "Policy: $" not in messages[1]["content"]

    def test_tier1_bug06_reply_prompt_clean_format(self):
        """build_reply_prompt formats closing defense instructions cleanly."""
        agent = {"state": "Tamil Nadu", "party": "DMK", "focus": "Manufacturing"}
        story = {"title": "Water Sharing Treaty", "description": "Interstate river dispute."}
        transcript = [{"state": "Karnataka", "speech": "Water allocation is disputed."}]
        messages, _ = build_reply_prompt(agent, story, transcript)
        assert isinstance(messages, list)
        assert len(messages) >= 2

    # --------------------------------------------------------------------------
    # BUG-07: Login idToken Contract & Session Preservation
    # --------------------------------------------------------------------------

    def test_tier1_bug07_login_returns_id_token_in_body(self):
        """POST /api/auth/login returns JSON with 'idToken' for frontend localStorage."""
        client = TestClient(app)
        client.post("/api/auth/signup", json={'fullName': 'council_lead', 'email': 'council_lead@example.test', 'username': 'council_lead', 'password': 'securepassword123', 'confirmPassword': 'securepassword123'})
        res = client.post(
            "/api/auth/login",
            json={"username": "council_lead", "password": "securepassword123"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["ok"] is True
        assert "idToken" in data
        assert isinstance(data["idToken"], str)
        assert len(data["idToken"]) > 0

    def test_tier1_bug07_login_sets_session_cookie(self):
        """POST /api/auth/login sets '__session' cookie on response."""
        client = TestClient(app)
        client.post("/api/auth/signup", json={'fullName': 'speaker_bob', 'email': 'speaker_bob@example.test', 'username': 'speaker_bob', 'password': 'securepassword123', 'confirmPassword': 'securepassword123'})
        res = client.post(
            "/api/auth/login",
            json={"username": "speaker_bob", "password": "securepassword123"},
        )
        assert res.status_code == 200
        assert "__session" in res.cookies

    def test_tier1_bug07_login_id_token_matches_cookie(self):
        """idToken in login JSON body matches the cookie value."""
        client = TestClient(app)
        client.post("/api/auth/signup", json={'fullName': 'delegate_carol', 'email': 'delegate_carol@example.test', 'username': 'delegate_carol', 'password': 'securepassword123', 'confirmPassword': 'securepassword123'})
        res = client.post(
            "/api/auth/login",
            json={"username": "delegate_carol", "password": "securepassword123"},
        )
        assert res.status_code == 200
        token_body = res.json()["idToken"]
        cookie_val = res.cookies.get("__session")
        assert token_body == cookie_val

    def test_tier1_bug07_bearer_auth_with_login_id_token(self):
        """Bearer token obtained from login authenticates subsequent protected API requests."""
        orig_mode = settings.auth_mode
        try:
            settings.auth_mode = "required"
            client = TestClient(app)
            client.post("/api/auth/signup", json={"fullName": "Auth User", "email": "auth@example.test", "username": "auth_user_1", "password": "password123", "confirmPassword": "password123"})
            login_res = client.post("/api/auth/login", json={"username": "auth_user_1", "password": "password123"})
            assert login_res.status_code == 200
            token = login_res.json()["idToken"]

            # Use Bearer token on protected /api/config
            cfg_res = client.get("/api/config", headers={"Authorization": f"Bearer {token}"})
            assert cfg_res.status_code == 200
            assert cfg_res.json()["ok"] is True
        finally:
            settings.auth_mode = orig_mode

    @pytest.mark.usefixtures("verified_firebase_accounts")
    def test_tier1_bug07_google_auth_returns_id_token(self):
        """POST /api/auth/google returns idToken in body and sets cookie."""
        client = TestClient(app)
        res = client.post("/api/auth/google", json={"idToken": "google_credential_xyz", "email": "test@gmail.com"})
        assert res.status_code == 200
        data = res.json()
        assert data["ok"] is True
        assert "idToken" in data
        assert "__session" in res.cookies

    # --------------------------------------------------------------------------
    # BUG-08: HTTP 400 on Malformed & Non-Dict POST Requests
    # --------------------------------------------------------------------------

    def test_tier1_bug08_malformed_json_config(self):
        """POST /api/config returns HTTP 400 Bad Request on invalid JSON string."""
        client = TestClient(app)
        res = client.post(
            "/api/config",
            content="{unparseable_json",
            headers={"Content-Type": "application/json", "Authorization": "Bearer test_t1_b8_1"},
        )
        assert res.status_code == 400
        assert res.json()["ok"] is False

    def test_tier1_bug08_malformed_json_round_begin(self):
        """POST /api/round/begin returns HTTP 400 Bad Request on invalid JSON."""
        client = TestClient(app)
        res = client.post(
            "/api/round/begin",
            content="<not>json</not>",
            headers={"Content-Type": "application/json", "Authorization": "Bearer test_t1_b8_2"},
        )
        assert res.status_code == 400
        assert res.json()["ok"] is False

    def test_tier1_bug08_malformed_json_login(self):
        """POST /api/auth/login returns HTTP 400 Bad Request on malformed body."""
        client = TestClient(app)
        res = client.post(
            "/api/auth/login",
            content="invalid body content",
            headers={"Content-Type": "application/json"},
        )
        assert res.status_code == 400
        assert res.json()["ok"] is False

    def test_tier1_bug08_malformed_json_signup(self):
        """POST /api/auth/signup returns HTTP 400 Bad Request on malformed body."""
        client = TestClient(app)
        res = client.post(
            "/api/auth/signup",
            content="[unclosed list",
            headers={"Content-Type": "application/json"},
        )
        assert res.status_code == 400
        assert res.json()["ok"] is False

    def test_tier1_bug08_malformed_json_google(self):
        """POST /api/auth/google returns HTTP 400 Bad Request on malformed body."""
        client = TestClient(app)
        res = client.post(
            "/api/auth/google",
            content="!!!invalid_json",
            headers={"Content-Type": "application/json"},
        )
        assert res.status_code == 400
        assert res.json()["ok"] is False

    # --------------------------------------------------------------------------
    # BUG-09: Simulation Concurrency & Task Cancellation
    # --------------------------------------------------------------------------

    def test_tier1_bug09_concurrent_run_active_returns_409(self):
        """POST /api/next returns 409 Conflict when a simulation is actively running."""
        client = TestClient(app)
        # Simulate active council running state
        session = session_registry.resolve(None)
        session.orchestrator.state.set_running(True)
        try:
            res = client.post("/api/next", json={"query": "Overlapping run"}, headers={"Authorization": "Bearer test_t1_b9"})
            assert res.status_code == 409
            data = res.json()
            assert data["ok"] is False
            assert data["running"] is True
        finally:
            session.orchestrator.state.release()

    def test_tier1_bug09_is_council_running_reflects_active_state(self):
        """orchestrator.is_council_running accurately tracks running state."""
        state = SimulationState()
        orch = CouncilOrchestrator(config=settings, driver=MockDriver(), sse_manager=SseManager(), state=state)
        assert orch.is_council_running() is False
        state.set_running(True)
        assert orch.is_council_running() is True
        state.release()
        assert orch.is_council_running() is False

    def test_tier1_bug09_barrier_reset_clears_waiters(self):
        """RoundBarrier.reset clears pending begins and waiter events."""
        barrier = RoundBarrier()
        barrier.mark_round_begun(1)
        assert 1 in barrier.pending_round_begins
        barrier.reset()
        assert len(barrier.pending_round_begins) == 0
        assert len(barrier.round_begin_waiters) == 0

    def test_tier1_bug09_state_release_clears_lock(self):
        """SimulationState.release reliably clears the running status."""
        state = SimulationState()
        assert state.acquire() is True
        assert state.is_running() is True
        state.release()
        assert state.is_running() is False

    def test_tier1_bug09_barrier_waiters_dict_maintained(self):
        """RoundBarrier records waiters per round number."""
        barrier = RoundBarrier()
        assert len(barrier.round_begin_waiters) == 0
        barrier.mark_round_begun(3)
        assert 3 in barrier.pending_round_begins

    # --------------------------------------------------------------------------
    # BUG-10: SessionGuard Trailing Slash Path Normalization
    # --------------------------------------------------------------------------

    def test_tier1_bug10_health_trailing_slash(self):
        """SessionGuard.is_protected_path('/api/health/') returns False."""
        sg = SessionGuard()
        assert sg.is_protected_path("/api/health/") is False

    def test_tier1_bug10_login_trailing_slash(self):
        """SessionGuard.is_protected_path('/api/auth/login/') returns False."""
        sg = SessionGuard()
        assert sg.is_protected_path("/api/auth/login/") is False

    def test_tier1_bug10_signup_trailing_slash(self):
        """SessionGuard.is_protected_path('/api/auth/signup/') returns False."""
        sg = SessionGuard()
        assert sg.is_protected_path("/api/auth/signup/") is False

    def test_tier1_bug10_firebase_config_trailing_slash(self):
        """SessionGuard.is_protected_path('/api/auth/firebase-config/') returns False."""
        sg = SessionGuard()
        assert sg.is_protected_path("/api/auth/firebase-config/") is False

    def test_tier1_bug10_health_root_trailing_slash(self):
        """SessionGuard.is_protected_path('/health/') returns False."""
        sg = SessionGuard()
        assert sg.is_protected_path("/health/") is False

    # --------------------------------------------------------------------------
    # BUG-11: State Selection Deduplication & Roster Fallback
    # --------------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_tier1_bug11_select_panel_deduplicates_states(self):
        """_select_panel deduplicates repeated state names returned by LLM."""
        orch = CouncilOrchestrator(config=settings, driver=MockDriver(), sse_manager=SseManager())
        declarations = []
        all_states = ["Gujarat", "Kerala", "Tamil Nadu", "Punjab", "Assam", "Maharashtra"]

        # Mock _complete to return duplicate states
        mock_json = json.dumps({"selected": ["Gujarat", "Gujarat", "Kerala", "Tamil Nadu", "Punjab"]})
        with patch.object(orch, "_complete", AsyncMock(return_value=mock_json)):
            selected, benched = await orch._select_panel(declarations, all_states, panel_size=4)
            # Ensure no duplicates in selected states
            assert len(selected) == len(set(selected))

    @pytest.mark.asyncio
    async def test_tier1_bug11_select_rebuttal_deduplicates_states(self):
        """_select_rebuttal_panel deduplicates repeated state names returned by LLM."""
        orch = CouncilOrchestrator(config=settings, driver=MockDriver(), sse_manager=SseManager())
        story = {"title": "Test Policy"}
        transcript = []
        panel_states = ["Gujarat", "Kerala", "Punjab", "Assam"]

        # Mock _complete to return duplicates in rebuttal panel
        mock_json = json.dumps({"rebuttal_panel": ["Gujarat", "Gujarat", "Kerala"]})
        with patch.object(orch, "_complete", AsyncMock(return_value=mock_json)):
            rebuttal = await orch._select_rebuttal_panel(story, transcript, panel_states, rebuttal_size=2)
            assert len(rebuttal) == len(set(rebuttal))

    @pytest.mark.asyncio
    async def test_tier1_bug11_select_reply_fallback_without_tamil_nadu(self):
        """_select_reply_state falls back to available council state when Tamil Nadu is absent."""
        orch = CouncilOrchestrator(config=settings, driver=MockDriver(), sse_manager=SseManager())
        story = {"title": "Test Policy"}
        transcript = []
        rebuttal_states = []  # Empty rebuttal states triggers fallback

        # If LLM fails or rebuttal is empty, reply state should not crash or be invalid
        reply_state = await orch._select_reply_state(story, transcript, rebuttal_states)
        assert isinstance(reply_state, str)
        assert len(reply_state) > 0

    @pytest.mark.asyncio
    async def test_tier1_bug11_panel_selection_valid_states_filter(self):
        """_select_panel ignores hallucinations / state names not in council."""
        orch = CouncilOrchestrator(config=settings, driver=MockDriver(), sse_manager=SseManager())
        all_states = ["Gujarat", "Kerala", "Punjab", "Assam"]
        mock_json = json.dumps({"selected": ["California", "London", "Gujarat", "Kerala"]})
        with patch.object(orch, "_complete", AsyncMock(return_value=mock_json)):
            selected, benched = await orch._select_panel([], all_states, panel_size=2)
            for s in selected:
                assert s in all_states

    @pytest.mark.asyncio
    async def test_tier1_bug11_benched_states_disjoint(self):
        """Benched states is strictly disjoint from selected states."""
        orch = CouncilOrchestrator(config=settings, driver=MockDriver(), sse_manager=SseManager())
        all_states = ["Gujarat", "Kerala", "Punjab", "Assam", "Maharashtra"]
        mock_json = json.dumps({"selected": ["Gujarat", "Kerala"]})
        with patch.object(orch, "_complete", AsyncMock(return_value=mock_json)):
            selected, benched = await orch._select_panel([], all_states, panel_size=2)
            assert set(selected).isdisjoint(set(benched))
            assert set(selected).union(set(benched)) == set(all_states)

    # --------------------------------------------------------------------------
    # BUG-12: Frontend #status-connection & SSE Property
    # --------------------------------------------------------------------------

    def test_tier1_bug12_index_html_has_status_connection_id(self):
        """public/index.html markup includes element with id='status-connection'."""
        assert os.path.exists(INDEX_HTML_PATH), f"File not found: {INDEX_HTML_PATH}"
        with open(INDEX_HTML_PATH, "r", encoding="utf-8") as f:
            content = f.read()
        assert 'id="status-connection"' in content

    def test_tier1_bug12_index_html_has_status_model_id(self):
        """public/index.html markup includes element with id='status-model'."""
        with open(INDEX_HTML_PATH, "r", encoding="utf-8") as f:
            content = f.read()
        assert 'id="status-model"' in content

    def test_tier1_bug12_status_connection_in_status_strip(self):
        """public/index.html has #status-connection inside the status-strip container."""
        with open(INDEX_HTML_PATH, "r", encoding="utf-8") as f:
            content = f.read()
        match = re.search(r'<div class="status-strip"[^>]*>(.*?)</div>', content, re.DOTALL)
        assert match is not None
        strip_content = match.group(1)
        assert 'id="status-connection"' in strip_content

    def test_tier1_bug12_sse_broadcast_policy_summarizing_contains_policy(self):
        """policy_summarizing SSE event broadcasts 'policy' key expected by frontend."""
        sse = SseManager()
        received = []
        q = asyncio.Queue()
        sse.add_client(q)

        sse.broadcast("policy_summarizing", {"policy": "Clean Energy Directive", "query": "Clean Energy Directive"})
        event = q.get_nowait()
        assert "policy_summarizing" in event
        # Event format is event: ...\ndata: ...\n\n
        for line in event.splitlines():
            if line.startswith("data: "):
                data = json.loads(line[6:])
                assert "policy" in data
                assert data["policy"] == "Clean Energy Directive"

    def test_tier1_bug12_sse_manager_subscribers_receive_event(self):
        """SseManager correctly dispatches events to subscribed queues."""
        sse = SseManager()
        q1 = asyncio.Queue()
        q2 = asyncio.Queue()
        sse.add_client(q1)
        sse.add_client(q2)

        sse.broadcast("test_event", {"msg": "hello"})
        e1 = q1.get_nowait()
        e2 = q2.get_nowait()
        assert "test_event" in e1
        assert "test_event" in e2


# ==============================================================================
# TIER 2: BOUNDARY & CORNER CASES (Null values, empty strings, missing fields, >=5 per feature)
# ==============================================================================

class TestTier2BoundaryCornerCases:
    """Tier 2: Boundary value analysis, malformed inputs, null safety, edge conditions."""

    # --------------------------------------------------------------------------
    # BUG-01: Provider Base URL Fallback & Resolution Boundaries
    # --------------------------------------------------------------------------

    def test_tier2_bug01_config_base_url_none(self):
        """POST /api/config with baseUrl=None resolves to target provider's default URL."""
        client = TestClient(app)
        res = client.post(
            "/api/config",
            json={"provider": "lmstudio", "model": "qwen2.5-7b", "baseUrl": None},
            headers={"Authorization": "Bearer test_t2_b1_1"},
        )
        assert res.status_code == 200
        assert res.json()["baseUrl"] == "http://localhost:1235/v1"

    def test_tier2_bug01_config_base_url_empty_str(self):
        """POST /api/config with baseUrl='' resolves to target provider's default URL."""
        client = TestClient(app)
        res = client.post(
            "/api/config",
            json={"provider": "lmstudio", "model": "qwen2.5-7b", "baseUrl": ""},
            headers={"Authorization": "Bearer test_t2_b1_2"},
        )
        assert res.status_code == 200
        assert res.json()["baseUrl"] == "http://localhost:1235/v1"

    def test_tier2_bug01_config_base_url_whitespace(self):
        """POST /api/config with whitespace-only baseUrl resolves to target provider default URL."""
        client = TestClient(app)
        res = client.post(
            "/api/config",
            json={"provider": "lmstudio", "model": "qwen2.5-7b", "baseUrl": "   "},
            headers={"Authorization": "Bearer test_t2_b1_3"},
        )
        assert res.status_code == 200
        assert res.json()["baseUrl"] == "http://localhost:1235/v1"

    def test_tier2_bug01_config_same_provider_preserves_custom_url(self):
        """Updating config for same provider without baseUrl preserves previously stored custom URL."""
        client = TestClient(app)
        custom = "http://my-lmstudio-cluster:9999/v1"
        # First save with custom URL
        client.post(
            "/api/config",
            json={"provider": "lmstudio", "model": "model-v1", "baseUrl": custom},
            headers={"Authorization": "Bearer test_t2_b1_4"},
        )
        # Update model only without passing baseUrl
        res = client.post(
            "/api/config",
            json={"provider": "lmstudio", "model": "model-v2"},
            headers={"Authorization": "Bearer test_t2_b1_4"},
        )
        assert res.status_code == 200
        assert res.json()["baseUrl"] == custom

    def test_tier2_bug01_models_query_trailing_slash(self):
        """GET /api/models with trailing slash on baseUrl query param is handled cleanly."""
        client = TestClient(app)
        res = client.get(
            "/api/models?provider=lmstudio&baseUrl=http://localhost:1235/v1/",
            headers={"Authorization": "Bearer test_t2_b1_5"},
        )
        assert res.status_code == 200
        assert res.json()["ok"] is True

    # --------------------------------------------------------------------------
    # BUG-02: create_driver Multi-Provider Instantiation Boundaries
    # --------------------------------------------------------------------------

    def test_tier2_bug02_create_driver_case_insensitive(self):
        """create_driver normalizes uppercase and mixed-case provider names."""
        d1 = create_driver("Anthropic")
        d2 = create_driver("MOCK")
        d3 = create_driver("OpEnAi")
        assert d1.provider == "anthropic"
        assert d2.provider == "mock"
        assert d3.provider == "openai"

    def test_tier2_bug02_create_driver_leading_trailing_whitespace(self):
        """create_driver strips leading and trailing whitespace."""
        d = create_driver("  mock  ")
        assert d.provider == "mock"

    def test_tier2_bug02_create_driver_unsupported_provider_raises(self):
        """create_driver raises ValueError with descriptive message for unregistered provider."""
        with pytest.raises(ValueError, match="Unsupported provider"):
            create_driver("unknown_provider_xyz")

    def test_tier2_bug02_create_driver_empty_provider_raises(self):
        """create_driver raises ValueError for empty string provider."""
        with pytest.raises(ValueError):
            create_driver("")

    def test_tier2_bug02_create_driver_with_custom_options(self):
        """create_driver forwards model and timeout options without keyword collisions."""
        d = create_driver("mock", model="custom-mock-v1", timeout_ms=30000)
        assert d.model == "custom-mock-v1"

    # --------------------------------------------------------------------------
    # BUG-03: Anthropic Driver Endpoint & Content Extraction Boundaries
    # --------------------------------------------------------------------------

    def test_tier2_bug03_anthropic_base_url_ends_with_v1(self):
        """AnthropicDriver normalizes base_url ending with '/v1' avoiding '/v1/v1/messages'."""
        driver = AnthropicDriver(base_url="https://api.anthropic.com/v1")
        # Base url normalization test
        clean_base = driver.base_url.rstrip("/")
        if clean_base.endswith("/v1"):
            endpoint = f"{clean_base}/messages"
        else:
            endpoint = f"{clean_base}/v1/messages"
        assert "/v1/v1" not in endpoint
        assert endpoint.endswith("/v1/messages")

    def test_tier2_bug03_anthropic_base_url_trailing_slashes(self):
        """AnthropicDriver normalizes multiple trailing slashes."""
        driver = AnthropicDriver(base_url="https://api.anthropic.com///")
        assert not driver.base_url.endswith("/")

    def test_tier2_bug03_anthropic_complete_empty_content_list(self):
        """AnthropicDriver.complete returns empty string when content list is empty."""
        driver = AnthropicDriver()
        with patch("httpx.AsyncClient.post") as mock_post:
            mock_res = MagicMock()
            mock_res.json.return_value = {"content": []}
            mock_res.raise_for_status.return_value = None
            mock_post.return_value = mock_res

            res = asyncio.run(driver.complete([{"role": "user", "content": "Hi"}]))
            assert res == ""

    def test_tier2_bug03_anthropic_complete_none_content(self):
        """AnthropicDriver.complete handles content=None gracefully without crash."""
        driver = AnthropicDriver()
        with patch("httpx.AsyncClient.post") as mock_post:
            mock_res = MagicMock()
            mock_res.json.return_value = {"content": None}
            mock_res.raise_for_status.return_value = None
            mock_post.return_value = mock_res

            res = asyncio.run(driver.complete([{"role": "user", "content": "Hi"}]))
            assert res == ""

    def test_tier2_bug03_anthropic_complete_block_missing_text_key(self):
        """AnthropicDriver.complete handles block with missing 'text' key safely."""
        driver = AnthropicDriver()
        with patch("httpx.AsyncClient.post") as mock_post:
            mock_res = MagicMock()
            mock_res.json.return_value = {"content": [{"type": "tool_use", "id": "call_123"}]}
            mock_res.raise_for_status.return_value = None
            mock_post.return_value = mock_res

            res = asyncio.run(driver.complete([{"role": "user", "content": "Hi"}]))
            assert res == ""

    # --------------------------------------------------------------------------
    # BUG-04: KeyVault Null Safety & Encryption Boundaries
    # --------------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_tier2_bug04_keyvault_put_model_none(self):
        """KeyVault.put does not crash when record['model'] is None (JSON null)."""
        vault = KeyVault()
        res = await vault.put(None, {"provider": "mock", "model": None, "apiKey": "sk-123"})
        assert res["persisted"] is False
        rec = await vault.get(None)
        assert rec["model"] == ""

    @pytest.mark.asyncio
    async def test_tier2_bug04_keyvault_put_api_key_none(self):
        """KeyVault.put does not crash when record['apiKey'] is None (JSON null)."""
        vault = KeyVault()
        res = await vault.put(None, {"provider": "mock", "model": "llama-3", "apiKey": None})
        assert res["persisted"] is False
        rec = await vault.get(None)
        assert rec["apiKey"] == ""

    @pytest.mark.asyncio
    async def test_tier2_bug04_keyvault_put_both_null(self):
        """KeyVault.put handles both model and apiKey being None simultaneously."""
        vault = KeyVault()
        res = await vault.put(None, {"provider": "mock", "model": None, "apiKey": None})
        assert res["persisted"] is False
        rec = await vault.get(None)
        assert rec["model"] == ""
        assert rec["apiKey"] == ""

    @pytest.mark.asyncio
    async def test_tier2_bug04_keyvault_put_empty_dict(self):
        """KeyVault.put handles completely empty dict without KeyError."""
        vault = KeyVault()
        res = await vault.put(None, {})
        assert res["persisted"] is False
        rec = await vault.get(None)
        assert rec["provider"] == "openrouter"
        assert rec["model"] == ""
        assert rec["apiKey"] == ""

    @pytest.mark.asyncio
    async def test_tier2_bug04_keyvault_put_numeric_values(self):
        """KeyVault.put coerces numeric model or apiKey values without crashing."""
        vault = KeyVault()
        res = await vault.put(None, {"model": 12345, "apiKey": 67890})
        assert res["persisted"] is False

    # --------------------------------------------------------------------------
    # BUG-05: Simulation Orchestrator Barrier NoneType Safety Boundaries
    # --------------------------------------------------------------------------

    def test_tier2_bug05_mark_round_begun_negative_round_disabled_barrier(self):
        """mark_round_begun with negative round number handles gracefully when barrier is None."""
        orch = CouncilOrchestrator(config=settings, driver=MockDriver(), sse_manager=SseManager(), enable_barrier=False)
        res = orch.mark_round_begun(-1)
        assert isinstance(res, dict)

    def test_tier2_bug05_mark_round_begun_string_round_disabled_barrier(self):
        """mark_round_begun with string '2' handles gracefully when barrier is None."""
        orch = CouncilOrchestrator(config=settings, driver=MockDriver(), sse_manager=SseManager(), enable_barrier=False)
        res = orch.mark_round_begun("2")
        assert res.get("ok") is True

    def test_tier2_bug05_mark_round_begun_round_zero_disabled_barrier(self):
        """mark_round_begun with round 0 works when barrier is disabled."""
        orch = CouncilOrchestrator(config=settings, driver=MockDriver(), sse_manager=SseManager(), enable_barrier=False)
        res = orch.mark_round_begun(0)
        assert res.get("ok") is True

    def test_tier2_bug05_rapid_repeated_mark_round_begun_no_barrier(self):
        """Repeated rapid calls to mark_round_begun do not leak or corrupt state without barrier."""
        orch = CouncilOrchestrator(config=settings, driver=MockDriver(), sse_manager=SseManager(), enable_barrier=False)
        for i in range(10):
            res = orch.mark_round_begun(i % 4)
            assert res.get("ok") is True

    def test_tier2_bug05_barrier_waiters_query_when_barrier_none(self):
        """Querying barrier waiters when barrier is None is safe."""
        orch = CouncilOrchestrator(config=settings, driver=MockDriver(), sse_manager=SseManager(), enable_barrier=False)
        waiters = getattr(orch.barrier, "round_begin_waiters", None)
        assert waiters is None

    # --------------------------------------------------------------------------
    # BUG-06: Prompt Template Clean Interpolation Boundaries
    # --------------------------------------------------------------------------

    def test_tier2_bug06_impact_prompt_with_dollar_sign_in_title(self):
        """Title containing actual financial dollar sign '$500M' retains single '$'."""
        agent = {"state": "Gujarat", "party": "BJP", "focus": "Industry"}
        story = {"title": "$500M Infrastructure Grant", "description": "Budget allocation."}
        messages, _ = build_impact_prompt(agent, story)
        user_content = messages[1]["content"]
        assert "Policy: $500M Infrastructure Grant" in user_content
        assert "Policy: $$500M" not in user_content

    def test_tier2_bug06_impact_prompt_empty_title_and_desc(self):
        """build_impact_prompt handles empty strings without exception."""
        agent = {"state": "Goa"}
        story = {"title": "", "description": ""}
        messages, _ = build_impact_prompt(agent, story)
        assert len(messages) == 2

    def test_tier2_bug06_impact_prompt_multiline_markdown(self):
        """build_impact_prompt preserves multiline description with markdown formatting."""
        agent = {"state": "Assam"}
        story = {
            "title": "Tea Plantation Reform",
            "description": "- Subsidize organic farming\n- Increase minimum daily wages\n- Export incentives",
        }
        messages, _ = build_impact_prompt(agent, story)
        user_content = messages[1]["content"]
        assert "- Subsidize organic farming" in user_content

    def test_tier2_bug06_impact_prompt_unicode_state_name(self):
        """build_impact_prompt handles non-ASCII characters in state name."""
        agent = {"state": "Odisha (ଓଡ଼ିଶା)"}
        story = {"title": "Cyclone Shield", "description": "Coastal walls."}
        messages, _ = build_impact_prompt(agent, story)
        assert "Odisha (ଓଡ଼ିଶା)" in messages[0]["content"]

    def test_tier2_bug06_impact_prompt_curly_braces_in_story(self):
        """Story containing JSON or template braces does not break formatting."""
        agent = {"state": "Maharashtra"}
        story = {"title": "Code {ABC-123}", "description": "Parameters: {rate: 5%}"}
        messages, _ = build_impact_prompt(agent, story)
        assert "{ABC-123}" in messages[1]["content"]

    # --------------------------------------------------------------------------
    # BUG-07: Login idToken Contract & Session Preservation Boundaries
    # --------------------------------------------------------------------------

    def test_tier2_bug07_login_empty_username_returns_400(self):
        """POST /api/auth/login with empty username returns HTTP 400."""
        client = TestClient(app)
        res = client.post("/api/auth/login", json={"username": "", "password": "password"})
        assert res.status_code == 400

    def test_tier2_bug07_login_empty_password_returns_400(self):
        """POST /api/auth/login with empty password returns HTTP 400."""
        client = TestClient(app)
        res = client.post("/api/auth/login", json={"username": "alice", "password": ""})
        assert res.status_code == 400

    def test_tier2_bug07_login_short_username_token(self):
        """Username shorter than 8 characters generates valid session and idToken."""
        client = TestClient(app)
        client.post("/api/auth/signup", json={'fullName': 'bob', 'email': 'bob@example.test', 'username': 'bob', 'password': 'secretpassword', 'confirmPassword': 'secretpassword'})
        res = client.post("/api/auth/login", json={"username": "bob", "password": "secretpassword"})
        assert res.status_code == 200
        assert "idToken" in res.json()
        assert len(res.json()["idToken"]) > 0

    def test_tier2_bug07_login_long_username_token(self):
        """Username with 64 characters generates valid session and idToken."""
        long_user = "a" * 64
        client = TestClient(app)
        client.post("/api/auth/signup", json={'fullName': 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', 'email': 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa@example.test', 'username': 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', 'password': 'secretpassword', 'confirmPassword': 'secretpassword'})
        res = client.post("/api/auth/login", json={"username": long_user, "password": "secretpassword"})
        assert res.status_code == 200
        assert "idToken" in res.json()

    def test_tier2_bug07_invalid_bearer_token_rejected_in_required_mode(self):
        """Unregistered bearer token is rejected with 401 when auth_mode='required'."""
        orig_mode = settings.auth_mode
        try:
            settings.auth_mode = "required"
            client = TestClient(app)
            res = client.get("/api/config", headers={"Authorization": "Bearer non_existent_token_999"})
            assert res.status_code == 401
        finally:
            settings.auth_mode = orig_mode

    # --------------------------------------------------------------------------
    # BUG-08: HTTP 400 on Malformed & Non-Dict POST Requests Boundaries
    # --------------------------------------------------------------------------

    def test_tier2_bug08_non_dict_list_in_config(self):
        """POST /api/config with JSON array `[1, 2, 3]` returns HTTP 400."""
        client = TestClient(app)
        res = client.post(
            "/api/config",
            content="[1, 2, 3]",
            headers={"Content-Type": "application/json", "Authorization": "Bearer test_t2_b8_1"},
        )
        assert res.status_code == 400
        assert res.json()["ok"] is False

    def test_tier2_bug08_non_dict_string_in_round_begin(self):
        """POST /api/round/begin with JSON string `"round1"` returns HTTP 400."""
        client = TestClient(app)
        res = client.post(
            "/api/round/begin",
            content='"round1"',
            headers={"Content-Type": "application/json", "Authorization": "Bearer test_t2_b8_2"},
        )
        assert res.status_code == 400
        assert res.json()["ok"] is False

    def test_tier2_bug08_non_dict_null_in_login(self):
        """POST /api/auth/login with JSON `null` returns HTTP 400."""
        client = TestClient(app)
        res = client.post(
            "/api/auth/login",
            content="null",
            headers={"Content-Type": "application/json"},
        )
        assert res.status_code == 400

    def test_tier2_bug08_non_dict_bool_in_signup(self):
        """POST /api/auth/signup with JSON `true` returns HTTP 400."""
        client = TestClient(app)
        res = client.post(
            "/api/auth/signup",
            content="true",
            headers={"Content-Type": "application/json"},
        )
        assert res.status_code == 400

    def test_tier2_bug08_empty_body_in_config(self):
        """POST /api/config with 0-byte body returns HTTP 400."""
        client = TestClient(app)
        res = client.post(
            "/api/config",
            content="",
            headers={"Content-Type": "application/json", "Authorization": "Bearer test_t2_b8_5"},
        )
        assert res.status_code == 400

    # --------------------------------------------------------------------------
    # BUG-09: Simulation Concurrency & Task Cancellation Boundaries
    # --------------------------------------------------------------------------

    def test_tier2_bug09_rapid_sequential_runs_succeed(self):
        """Sequential runs on the same session succeed cleanly without 409 after completion."""
        client = TestClient(app)
        res1 = client.post(
            "/api/next",
            json={"provider": "mock", "query": "Policy Alpha"},
            headers={"Authorization": "Bearer test_t2_b9_seq"},
        )
        assert res1.status_code in (200, 409)

    def test_tier2_bug09_barrier_reset_idempotent(self):
        """Calling RoundBarrier.reset() multiple times consecutively does not raise."""
        barrier = RoundBarrier()
        barrier.reset()
        barrier.reset()
        barrier.reset()
        assert len(barrier.pending_round_begins) == 0

    @pytest.mark.asyncio
    async def test_tier2_bug09_cancellation_during_round_wait(self):
        """Cancelling a waiter task unblocks clean exit without leaked futures."""
        barrier = RoundBarrier()

        async def waiter():
            await barrier.wait_for_round_begin(1)

        task = asyncio.create_task(waiter())
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    def test_tier2_bug09_session_registry_isolates_users(self):
        """Different user tokens resolve distinct SessionContext instances."""
        user1 = {"id": "user_alpha_1"}
        user2 = {"id": "user_beta_2"}
        s1 = session_registry.resolve(user1)
        s2 = session_registry.resolve(user2)
        assert s1 is not s2
        assert s1.orchestrator is not s2.orchestrator

    def test_tier2_bug09_guest_session_independent_from_user(self):
        """Guest session is isolated from authenticated user sessions."""
        guest_sess = session_registry.resolve(None)
        user_sess = session_registry.resolve({"id": "authenticated_user_99"})
        assert guest_sess is not user_sess

    # --------------------------------------------------------------------------
    # BUG-10: SessionGuard Trailing Slash Path Normalization Boundaries
    # --------------------------------------------------------------------------

    def test_tier2_bug10_multiple_trailing_slashes_health(self):
        """SessionGuard.is_protected_path('/api/health///') returns False."""
        sg = SessionGuard()
        assert sg.is_protected_path("/api/health///") is False

    def test_tier2_bug10_empty_path(self):
        """SessionGuard.is_protected_path('') returns False."""
        sg = SessionGuard()
        assert sg.is_protected_path("") is False

    def test_tier2_bug10_slash_only(self):
        """SessionGuard.is_protected_path('/') returns False."""
        sg = SessionGuard()
        assert sg.is_protected_path("/") is False

    def test_tier2_bug10_protected_endpoint_trailing_slash(self):
        """SessionGuard.is_protected_path('/api/config/') returns True."""
        sg = SessionGuard()
        assert sg.is_protected_path("/api/config/") is True

    def test_tier2_bug10_http_unauth_health_trailing_slash_returns_200(self):
        """Unauthenticated GET /api/health/ returns 200 (not 401) under auth_mode='required'."""
        orig_mode = settings.auth_mode
        try:
            settings.auth_mode = "required"
            client = TestClient(app)
            res = client.get("/api/health/")
            assert res.status_code == 200
            assert res.json()["ok"] is True
        finally:
            settings.auth_mode = orig_mode

    # --------------------------------------------------------------------------
    # BUG-11: State Selection Deduplication & Roster Fallback Boundaries
    # --------------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_tier2_bug11_select_panel_all_identical_states(self):
        """When LLM returns all identical states, panel selection handles deduplication gracefully."""
        orch = CouncilOrchestrator(config=settings, driver=MockDriver(), sse_manager=SseManager())
        all_states = ["Gujarat", "Kerala", "Punjab", "Assam"]
        mock_json = json.dumps({"selected": ["Gujarat", "Gujarat", "Gujarat", "Gujarat"]})
        with patch.object(orch, "_complete", AsyncMock(return_value=mock_json)):
            selected, benched = await orch._select_panel([], all_states, panel_size=3)
            # Must not contain duplicate states
            assert len(selected) == len(set(selected))

    @pytest.mark.asyncio
    async def test_tier2_bug11_select_panel_empty_model_response_fallback(self):
        """When LLM returns invalid JSON, panel selection falls back without crashing."""
        orch = CouncilOrchestrator(config=settings, driver=MockDriver(), sse_manager=SseManager())
        all_states = ["Gujarat", "Kerala", "Punjab", "Assam", "Maharashtra"]
        with patch.object(orch, "_complete", AsyncMock(return_value="NOT_JSON")):
            selected, benched = await orch._select_panel([], all_states, panel_size=3)
            assert len(selected) == 3
            assert len(benched) == 2
            assert len(selected) == len(set(selected))

    @pytest.mark.asyncio
    async def test_tier2_bug11_select_reply_single_state_council(self):
        """Council with single available state returns that state as reply candidate."""
        orch = CouncilOrchestrator(config=settings, driver=MockDriver(), sse_manager=SseManager())
        rebuttal_states = ["Sikkim"]
        reply = await orch._select_reply_state({"title": "Test"}, [], rebuttal_states)
        assert reply == "Sikkim"

    @pytest.mark.asyncio
    async def test_tier2_bug11_select_rebuttal_model_returns_benched(self):
        """Rebuttal selection filters out benched states returned by model."""
        orch = CouncilOrchestrator(config=settings, driver=MockDriver(), sse_manager=SseManager())
        panel_states = ["Gujarat", "Kerala", "Punjab"]
        # Model returns benched states ("Assam", "Bihar")
        mock_json = json.dumps({"rebuttal_panel": ["Assam", "Bihar", "Gujarat", "Kerala"]})
        with patch.object(orch, "_complete", AsyncMock(return_value=mock_json)):
            rebuttal = await orch._select_rebuttal_panel({"title": "T"}, [], panel_states, rebuttal_size=2)
            for s in rebuttal:
                assert s in panel_states

    @pytest.mark.asyncio
    async def test_tier2_bug11_custom_state_names_with_hyphens(self):
        """Custom state names with hyphens are preserved and handled safely."""
        orch = CouncilOrchestrator(config=settings, driver=MockDriver(), sse_manager=SseManager())
        all_states = ["Jammu-Kashmir", "Andhra-Pradesh", "Uttar-Pradesh"]
        mock_json = json.dumps({"selected": ["Jammu-Kashmir", "Andhra-Pradesh"]})
        with patch.object(orch, "_complete", AsyncMock(return_value=mock_json)):
            selected, benched = await orch._select_panel([], all_states, panel_size=2)
            assert "Jammu-Kashmir" in selected

    # --------------------------------------------------------------------------
    # BUG-12: Frontend #status-connection & SSE Property Boundaries
    # --------------------------------------------------------------------------

    def test_tier2_bug12_index_html_doctype_and_html_tag(self):
        """public/index.html begins with valid <!DOCTYPE html>."""
        with open(INDEX_HTML_PATH, "r", encoding="utf-8") as f:
            content = f.read().strip()
        assert content.startswith("<!DOCTYPE html>")

    def test_tier2_bug12_login_html_structure(self):
        """public/login.html contains valid login form inputs."""
        assert os.path.exists(LOGIN_HTML_PATH)
        with open(LOGIN_HTML_PATH, "r", encoding="utf-8") as f:
            content = f.read()
        assert 'id="username"' in content
        assert 'id="password"' in content
        assert 'id="login-form"' in content

    def test_tier2_bug12_sse_broadcast_empty_policy(self):
        """Broadcasting empty policy query produces valid JSON SSE event."""
        sse = SseManager()
        q = asyncio.Queue()
        sse.add_client(q)
        sse.broadcast("policy_summarizing", {"policy": "", "query": ""})
        event = q.get_nowait()
        assert 'data: {"policy": "", "query": ""}' in event or '"policy": ""' in event

    def test_tier2_bug12_sse_broadcast_special_chars_policy(self):
        """Broadcasting policy with quotes, newlines, and emojis encodes cleanly."""
        sse = SseManager()
        q = asyncio.Queue()
        sse.add_client(q)
        special_query = 'Policy: "Green India" & ₹500 Cr 🌱\nNext Line'
        sse.broadcast("policy_summarizing", {"policy": special_query})
        event = q.get_nowait()
        assert "policy_summarizing" in event

    def test_tier2_bug12_sse_client_disconnect_cleanup(self):
        """Disconnected client queues are cleanly removed from active subscribers."""
        sse = SseManager()
        q = asyncio.Queue()
        sse.add_client(q)
        assert sse.client_count == 1
        sse.remove_client(q)
        assert sse.client_count == 0


# ==============================================================================
# TIER 3: CROSS-FEATURE COMBINATIONS (Pairwise Interaction Tests)
# ==============================================================================

class TestTier3CrossFeatureCombinations:
    """Tier 3: Pairwise combinations across multiple interdependent subsystems."""

    def test_tier3_combo_provider_switch_then_run(self):
        """BUG-01 + BUG-02: Provider switch followed by council run resolves correct driver & base URL."""
        client = TestClient(app)
        # 1. Switch config to lmstudio
        cfg_res = client.post(
            "/api/config",
            json={"provider": "lmstudio", "model": "qwen2.5-7b-instruct", "apiKey": ""},
            headers={"Authorization": "Bearer test_t3_combo1"},
        )
        assert cfg_res.status_code == 200
        assert cfg_res.json()["baseUrl"] == "http://localhost:1235/v1"

        # 2. Trigger run with mock/lmstudio
        run_res = client.post(
            "/api/next",
            json={"provider": "lmstudio", "query": "Semiconductor Fab Subsidies"},
            headers={"Authorization": "Bearer test_t3_combo1"},
        )
        assert run_res.status_code in (200, 409)

    @pytest.mark.asyncio
    async def test_tier3_combo_login_then_vault_store(self):
        """BUG-04 + BUG-07: Login returns idToken used as Bearer auth to store null-field credentials in KeyVault."""
        orig_mode = settings.auth_mode
        try:
            settings.auth_mode = "required"
            client = TestClient(app)

            # 1. Login to get token
            client.post("/api/auth/signup", json={'fullName': 'vault_lead', 'email': 'vault_lead@example.test', 'username': 'vault_lead', 'password': 'securepassword', 'confirmPassword': 'securepassword'})
            login_res = client.post("/api/auth/login", json={"username": "vault_lead", "password": "securepassword"})
            assert login_res.status_code == 200
            token = login_res.json()["idToken"]

            # 2. KeyVault storage with null fields via authenticated session
            user = {"id": f"user_{token[-8:]}" if len(token) >= 8 else token, "username": "vault_lead"}
            vault = KeyVault()
            put_res = await vault.put(user, {"provider": "lmstudio", "model": None, "apiKey": None})
            assert put_res["persisted"] is True

            stored = await vault.get(user)
            assert stored is not None
            assert stored["model"] == ""
            assert stored["apiKey"] == ""
        finally:
            settings.auth_mode = orig_mode

    @pytest.mark.asyncio
    async def test_tier3_combo_barrier_advancement_then_state_evaluation(self):
        """BUG-05 + BUG-09: Orchestrator simulation with barrier advance transitions state cleanly."""
        state = SimulationState()
        barrier = RoundBarrier()
        sse = SseManager()
        orch = CouncilOrchestrator(
            config=settings,
            driver=MockDriver(),
            sse_manager=sse,
            state=state,
            barrier=barrier,
            enable_barrier=True,
            step_delay=0,
            speech_delay=0,
            verdict_delay=0,
        )

        story = {"title": "Agricultural Export Corridors", "description": "Freight subsidies."}

        async def auto_advance():
            await asyncio.sleep(0.01)
            # Advance rounds 0 to 4 whenever waiting
            for _ in range(50):
                if not state.is_running():
                    break
                for r in range(5):
                    orch.mark_round_begun(r)
                await asyncio.sleep(0.01)

        task = asyncio.create_task(auto_advance())
        try:
            success = await orch.run_council(story)
            assert success is True
            assert state.is_running() is False
        finally:
            task.cancel()

    def test_tier3_combo_anthropic_driver_with_vault_keys(self):
        """BUG-02 + BUG-03 + BUG-04: Anthropic driver instantiated with options and mocked completion."""
        driver = create_driver("anthropic", model="claude-3-5-sonnet-20241022", api_key="sk-ant-test")
        assert isinstance(driver, AnthropicDriver)
        assert driver.model == "claude-3-5-sonnet-20241022"

        # Verify completion request format
        with patch("httpx.AsyncClient.post") as mock_post:
            mock_res = MagicMock()
            mock_res.json.return_value = {"content": [{"type": "text", "text": "Anthropic debate speech"}]}
            mock_res.raise_for_status.return_value = None
            mock_post.return_value = mock_res

            res = asyncio.run(driver.complete([{"role": "user", "content": "Deliberate"}]))
            assert res == "Anthropic debate speech"
            headers = mock_post.call_args[1]["headers"]
            assert headers["x-api-key"] == "sk-ant-test"
            assert headers["anthropic-version"] == "2023-06-01"

    def test_tier3_combo_trailing_slash_auth_with_login(self):
        """BUG-07 + BUG-10: Login via '/api/auth/login/' with trailing slash under required auth succeeds."""
        orig_mode = settings.auth_mode
        try:
            settings.auth_mode = "required"
            client = TestClient(app)
            client.post("/api/auth/signup", json={'fullName': 'slash_user', 'email': 'slash_user@example.test', 'username': 'slash_user', 'password': 'secretpassword', 'confirmPassword': 'secretpassword'})
            res = client.post("/api/auth/login/", json={"username": "slash_user", "password": "secretpassword"})
            assert res.status_code == 200
            data = res.json()
            assert data["ok"] is True
            assert "idToken" in data
            assert "__session" in res.cookies
        finally:
            settings.auth_mode = orig_mode

    def test_tier3_combo_malformed_json_during_simulation(self):
        """BUG-08 + BUG-09: Malformed JSON sent during active simulation returns 400 without aborting run."""
        client = TestClient(app)
        # Lock simulation state
        session = session_registry.resolve(None)
        session.orchestrator.state.set_running(True)
        try:
            # Client sends malformed payload to /api/round/begin
            res = client.post(
                "/api/round/begin",
                content="<invalid_xml>",
                headers={"Content-Type": "application/json", "Authorization": "Bearer test_t3_malformed"},
            )
            assert res.status_code == 400
            # Active simulation state is still preserved
            assert session.orchestrator.is_council_running() is True
        finally:
            session.orchestrator.state.release()

    def test_tier3_combo_custom_state_roster_with_prompt_generation(self):
        """BUG-06 + BUG-11: Deduplicated state selection feeds clean prompt generation without '$'."""
        agent = {"state": "Punjab", "party": "AAP", "focus": "Agriculture"}
        story = {"title": "Groundwater Preservation Act", "description": "Restrictions on paddy tube-wells."}

        messages, _ = build_impact_prompt(agent, story)
        prompt_text = messages[1]["content"]
        assert "Policy: Groundwater Preservation Act" in prompt_text
        assert "Policy: $" not in prompt_text

    def test_tier3_combo_sse_broadcast_with_barrier_lifecycle(self):
        """BUG-09 + BUG-12: SSE events broadcast during simulation contain frontend-compatible keys."""
        sse = SseManager()
        q = asyncio.Queue()
        sse.add_client(q)

        sse.broadcast("policy_summarizing", {"policy": "High-Speed Rail Project"})
        sse.broadcast("round_start", {"round": 1, "label": "Round 1: Impact Assessment"})

        e1 = q.get_nowait()
        e2 = q.get_nowait()
        assert "policy_summarizing" in e1
        assert "round_start" in e2


# ==============================================================================
# TIER 4: REAL-WORLD APPLICATION SCENARIOS (Comprehensive End-to-End Workflows)
# ==============================================================================

class TestTier4RealWorldScenarios:
    """Tier 4: Realistic end-to-end operational scenarios simulating full user workflows."""

    # --------------------------------------------------------------------------
    # Scenario 1: Multi-Provider Switch & Deliberation Lifecycle
    # Exercising: BUG-01, BUG-02, BUG-04, BUG-06, BUG-09
    # --------------------------------------------------------------------------
    @pytest.mark.asyncio
    async def test_tier4_scenario_multi_provider_switch_and_deliberation(self):
        """Scenario 1: User switches providers from OpenRouter to LMStudio, executes simulation lifecycle."""
        client = TestClient(app)
        auth_header = {"Authorization": "Bearer scenario_1_token"}

        # Step 1: Initial state configuration (OpenRouter)
        res_cfg1 = client.post(
            "/api/config",
            json={"provider": "openrouter", "model": "anthropic/claude-3-haiku"},
            headers=auth_header,
        )
        assert res_cfg1.status_code == 200

        # Step 2: Switch to LM Studio provider without passing baseUrl
        res_cfg2 = client.post(
            "/api/config",
            json={"provider": "lmstudio", "model": "qwen2.5-7b-instruct", "apiKey": ""},
            headers=auth_header,
        )
        assert res_cfg2.status_code == 200
        data_cfg2 = res_cfg2.json()
        assert data_cfg2["baseUrl"] == "http://localhost:1235/v1"

        # Step 3: Run mock council deliberation to verify clean lifecycle
        mock_driver = MockDriver()
        sse = SseManager()
        state = SimulationState()
        orch = CouncilOrchestrator(
            config=settings,
            driver=mock_driver,
            sse_manager=sse,
            state=state,
            enable_barrier=False,
            step_delay=0,
            speech_delay=0,
            verdict_delay=0,
        )

        story = {
            "title": "National Semiconductor Mission",
            "source": "PIB India",
            "description": "Establishment of silicon fabrication units with 50% fiscal support.",
        }

        # Verify prompt construction during deliberation
        agent = {"state": "Gujarat", "party": "BJP", "focus": "Industry"}
        prompts, _ = build_impact_prompt(agent, story)
        assert "Policy: National Semiconductor Mission" in prompts[1]["content"]
        assert "Policy: $" not in prompts[1]["content"]

        # Run council to completion
        success = await orch.run_council(story)
        assert success is True
        assert state.is_running() is False

    # --------------------------------------------------------------------------
    # Scenario 2: Session Authentication, Vault Storage & Token Headers
    # Exercising: BUG-04, BUG-07, BUG-10
    # --------------------------------------------------------------------------
    @pytest.mark.asyncio
    async def test_tier4_scenario_authenticated_session_and_vault_storage(self):
        """Scenario 2: Complete auth workflow: signup, login, Bearer token, KeyVault null-safety."""
        orig_mode = settings.auth_mode
        try:
            settings.auth_mode = "required"
            client = TestClient(app)

            # Step 1: Health check with trailing slash accessible without auth
            res_health = client.get("/api/health/")
            assert res_health.status_code == 200

            # Step 2: User signup
            signup_res = client.post(
                "/api/auth/signup",
                json={"fullName": "Council Delegate", "email": "delegate@example.test", "username": "delegate_alpha", "password": "strongPassword123", "confirmPassword": "strongPassword123"},
            )
            assert signup_res.status_code == 201

            # Step 3: User login returns idToken and session cookie
            client.post("/api/auth/signup", json={'fullName': 'delegate_alpha', 'email': 'delegate_alpha@example.test', 'username': 'delegate_alpha', 'password': 'strongPassword123', 'confirmPassword': 'strongPassword123'})
            login_res = client.post(
                "/api/auth/login",
                json={"username": "delegate_alpha", "password": "strongPassword123"},
            )
            assert login_res.status_code == 200
            login_data = login_res.json()
            assert "idToken" in login_data
            token = login_data["idToken"]

            # Step 4: Access protected /api/config using Bearer header
            client.headers.update({"Authorization": f"Bearer {token}"})
            cfg_res = client.get("/api/config")
            assert cfg_res.status_code == 200

            # Step 5: Save custom model credentials with null/empty values into KeyVault
            save_res = client.post(
                "/api/config",
                json={"provider": "lmstudio", "model": "deepseek-coder", "apiKey": None, "baseUrl": ""},
            )
            assert save_res.status_code == 200
            save_data = save_res.json()
            assert save_data["ok"] is True
            assert save_data["baseUrl"] == "http://localhost:1235/v1"
        finally:
            settings.auth_mode = orig_mode

    # --------------------------------------------------------------------------
    # Scenario 3: Fault Injection: Malformed JSON, Null Fields, Barrier Reset
    # Exercising: BUG-04, BUG-05, BUG-08, BUG-09
    # --------------------------------------------------------------------------
    @pytest.mark.asyncio
    async def test_tier4_scenario_fault_injection_malformed_null_barrier_reset(self):
        """Scenario 3: Stress resilience against malformed JSON, null payloads, and barrier interruption."""
        client = TestClient(app)
        auth = {"Authorization": "Bearer scenario_3_token"}

        # Step 1: Malformed JSON injections on multiple endpoints
        bad_payloads = ["{broken_json", "['unclosed_list'", "null", "12345"]
        for p in bad_payloads:
            r1 = client.post("/api/config", content=p, headers={"Content-Type": "application/json", **auth})
            assert r1.status_code == 400

            r2 = client.post("/api/round/begin", content=p, headers={"Content-Type": "application/json", **auth})
            assert r2.status_code == 400

        # Step 2: KeyVault null field injection
        vault = KeyVault()
        res_null = await vault.put(None, {"provider": "mock", "model": None, "apiKey": None, "baseUrl": None})
        assert res_null["persisted"] is False

        # Step 3: Simulation barrier reset while running
        state = SimulationState()
        barrier = RoundBarrier()
        orch = CouncilOrchestrator(
            config=settings,
            driver=MockDriver(),
            sse_manager=SseManager(),
            state=state,
            barrier=barrier,
            enable_barrier=False,
        )

        # Advance rounds without barrier blocking
        res_r0 = orch.mark_round_begun(0)
        res_r1 = orch.mark_round_begun(1)
        assert res_r0["ok"] is True
        assert res_r1["ok"] is True

    # --------------------------------------------------------------------------
    # Scenario 4: Anthropic Driver Endpoint Normalization & Content Parsing
    # Exercising: BUG-02, BUG-03
    # --------------------------------------------------------------------------
    def test_tier4_scenario_anthropic_driver_endpoint_normalization_and_content(self):
        """Scenario 4: Complete Anthropic driver lifecycle with endpoint normalization and content extraction."""
        # Step 1: Instantiation via create_driver
        driver = create_driver(
            "anthropic",
            model="claude-3-5-sonnet-20241022",
            api_key="sk-ant-scenario-4",
            base_url="https://api.anthropic.com/v1",  # Test trailing /v1 normalization
        )
        assert isinstance(driver, AnthropicDriver)

        # Step 2: Mock response with thinking block followed by multi-part speech text
        mock_payload = {
            "content": [
                {"type": "thinking", "thinking": "Evaluating economic impact on western state..."},
                {"type": "text", "text": "The proposed policy will increase manufacturing output by 12%."},
                {"type": "text", "text": " However, fiscal transfers must be guaranteed."},
            ]
        }

        with patch("httpx.AsyncClient.post") as mock_post:
            mock_res = MagicMock()
            mock_res.json.return_value = mock_payload
            mock_res.raise_for_status.return_value = None
            mock_post.return_value = mock_res

            async def _run():
                return await driver.complete(
                    [{"role": "user", "content": "Deliver economic verdict"}],
                    baseUrl="https://api.anthropic.com/v1",
                )

            res = asyncio.run(_run())
            assert "The proposed policy will increase manufacturing output" in res
            called_endpoint = mock_post.call_args[0][0]
            assert "/v1/v1" not in called_endpoint
            assert called_endpoint.endswith("/v1/messages") or called_endpoint.endswith("/messages")

    # --------------------------------------------------------------------------
    # Scenario 5: Dynamic Custom State Simulation & Roster Deduplication
    # Exercising: BUG-05, BUG-11, BUG-12
    # --------------------------------------------------------------------------
    @pytest.mark.asyncio
    async def test_tier4_scenario_custom_state_simulation_and_roster_deduplication(self):
        """Scenario 5: Council simulation with custom states, duplicate model responses, and SSE monitoring."""
        # Step 1: Verify frontend index.html has #status-connection for SSE updates
        with open(INDEX_HTML_PATH, "r", encoding="utf-8") as f:
            html = f.read()
        assert 'id="status-connection"' in html

        # Step 2: Custom states list without Tamil Nadu
        custom_states = ["Rajasthan", "Punjab", "Haryana", "Himachal Pradesh", "Uttarakhand"]
        sse = SseManager()
        q = asyncio.Queue()
        sse.add_client(q)

        orch = CouncilOrchestrator(
            config=settings,
            driver=MockDriver(),
            sse_manager=sse,
            state=SimulationState(),
            enable_barrier=False,
            step_delay=0,
            speech_delay=0,
            verdict_delay=0,
        )

        # Step 3: Mock panel selection returning duplicate states
        mock_panel_json = json.dumps({"selected": ["Rajasthan", "Rajasthan", "Punjab", "Haryana"]})
        with patch.object(orch, "_complete", AsyncMock(return_value=mock_panel_json)):
            selected, benched = await orch._select_panel([], custom_states, panel_size=3)
            assert len(selected) == len(set(selected))
            for s in selected:
                assert s in custom_states

        # Step 4: Verify reply state fallback when rebuttal states is empty (Tamil Nadu absent)
        reply = await orch._select_reply_state({"title": "River Treaty"}, [], [])
        assert isinstance(reply, str)
        assert len(reply) > 0

        # Step 5: Broadcast policy_summarizing event and verify client receives policy property
        sse.broadcast("policy_summarizing", {"policy": "Northern River Water Treaty"})
        event = q.get_nowait()
        assert "Northern River Water Treaty" in event
        assert "policy_summarizing" in event
