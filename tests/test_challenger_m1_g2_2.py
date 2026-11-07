import asyncio
import json
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from fastapi.testclient import TestClient

from app.main import app, session_registry, key_vault, guard
from app.config import settings
from app.providers import create_driver, PROVIDER_REGISTRY
from app.auth.key_vault import KeyVault, requires_key
from app.auth.crypto import encrypt_string, decrypt_string, mask_secret, derive_key
from app.simulation.orchestrator import CouncilOrchestrator
from app.simulation.round_barrier import RoundBarrier, normalize_round_number
from app.simulation.state import SimulationState
from app.http.sse_manager import SseManager


# =============================================================================
# Area 1: Malformed and Boundary Payloads (POST Endpoints)
# =============================================================================

class TestArea1MalformedAndBoundaryPayloads:
    """
    Adversarially test all POST endpoints with:
    - non-JSON raw strings
    - non-dict JSON (numbers, booleans, null, lists)
    - corrupted JSON
    - oversized payloads (100KB)
    - empty payloads
    - null fields
    Must return HTTP 400 Bad Request, never HTTP 500.
    """

    POST_ENDPOINTS = [
        "/api/round/begin",
        "/api/config",
        "/api/auth/signup",
        "/api/auth/login",
        "/api/auth/google",
        "/api/run",
    ]

    MALFORMED_NON_JSON_BODIES = [
        ("raw_syntax_error", "not a valid json {{{[[["),
        ("unquoted_keys", "{key: 123, invalid: true}"),
        ("trailing_comma", '{"round": 1,,}'),
        ("incomplete_object", '{"query": "UBI"'),
        ("binary_garbage", "\x00\x01\x02\xff\xfe\xfd"),
        ("oversized_garbage", "Z" * 100000),
        ("empty_string", ""),
        ("whitespace_only", "   \t\r\n   "),
    ]

    NON_DICT_JSON_BODIES = [
        ("number_int", "123456"),
        ("number_float", "3.14159"),
        ("number_negative", "-42"),
        ("boolean_true", "true"),
        ("boolean_false", "false"),
        ("json_null", "null"),
        ("json_list_empty", "[]"),
        ("json_list_populated", '["apple", 42, true, null]'),
        ("json_string", '"just a plain string"'),
    ]

    @pytest.mark.parametrize("label,body", MALFORMED_NON_JSON_BODIES, ids=[b[0] for b in MALFORMED_NON_JSON_BODIES])
    def test_post_endpoints_malformed_non_json_bodies(self, label, body):
        client = TestClient(app)
        headers = {"Authorization": "Bearer test_challenger_token", "Content-Type": "application/json"}
        for ep in self.POST_ENDPOINTS:
            response = client.post(ep, content=body, headers=headers)
            assert response.status_code == 400, (
                f"Expected 400 on {ep} with {label}, got {response.status_code}. Content: {response.text}"
            )
            data = response.json()
            assert data.get("ok") is False
            assert "error" in data

    @pytest.mark.parametrize("label,body", NON_DICT_JSON_BODIES, ids=[b[0] for b in NON_DICT_JSON_BODIES])
    def test_post_endpoints_non_dict_json_bodies(self, label, body):
        client = TestClient(app)
        headers = {"Authorization": "Bearer test_challenger_token", "Content-Type": "application/json"}
        for ep in self.POST_ENDPOINTS:
            response = client.post(ep, content=body, headers=headers)
            assert response.status_code == 400, (
                f"Expected 400 on {ep} with non-dict JSON {label}, got {response.status_code}. Content: {response.text}"
            )
            data = response.json()
            assert data.get("ok") is False
            assert "error" in data

    def test_post_endpoints_empty_objects(self):
        client = TestClient(app)
        headers = {"Authorization": "Bearer test_challenger_token", "Content-Type": "application/json"}

        # All empty dicts must return 400 for required fields
        for ep in ["/api/round/begin", "/api/auth/signup", "/api/auth/login", "/api/auth/google", "/api/run"]:
            res = client.post(ep, json={}, headers=headers)
            assert res.status_code == 400, f"Expected 400 for empty dict on {ep}, got {res.status_code}"
            assert res.json()["ok"] is False

    def test_oversized_json_payloads(self):
        client = TestClient(app)
        headers = {"Authorization": "Bearer test_challenger_token", "Content-Type": "application/json"}
        huge_str = "A" * 200000

        # Oversized query on /api/run with mock provider
        res = client.post("/api/run", json={"query": huge_str, "provider": "mock", "model": "mock-model"}, headers=headers)
        # Should succeed or return 400/409, but NEVER 500
        assert res.status_code in (200, 400, 409)

        # Oversized config payload
        res = client.post("/api/config", json={"provider": "mock", "model": huge_str[:1000], "apiKey": huge_str[:1000]}, headers=headers)
        assert res.status_code == 200
        assert res.json()["ok"] is True

    def test_post_endpoints_explicit_null_field_validation(self):
        """
        Verify that explicit null values in required JSON fields return HTTP 400 Bad Request.
        Flags auth bypass if null username/password is coerced to string 'None' and returns 200.
        """
        client = TestClient(app)
        headers = {"Authorization": "Bearer test_challenger_token", "Content-Type": "application/json"}

        # /api/round/begin with null round -> 400
        res_round = client.post("/api/round/begin", json={"round": None}, headers=headers)
        assert res_round.status_code == 400
        assert res_round.json()["ok"] is False

        # /api/run with null query -> 400
        res_run = client.post("/api/run", json={"query": None}, headers=headers)
        assert res_run.status_code == 400
        assert res_run.json()["ok"] is False

        # /api/auth/google with null idToken -> 400
        res_google = client.post("/api/auth/google", json={"idToken": None}, headers=headers)
        assert res_google.status_code == 400
        assert res_google.json()["ok"] is False

        # /api/auth/login with null username/password -> MUST return 400 Bad Request, NOT 200 OK
        res_login = client.post("/api/auth/login", json={"username": None, "password": None}, headers=headers)
        assert res_login.status_code == 400, (
            f"VULNERABILITY: /api/auth/login returned {res_login.status_code} for null username/password, "
            f"logging in user {res_login.json().get('user', {}).get('username')!r} with idToken {res_login.json().get('idToken')!r}"
        )
        assert res_login.json()["ok"] is False

        # /api/auth/signup with null required fields -> MUST return 400 Bad Request, NOT 201 Created
        res_signup = client.post(
            "/api/auth/signup",
            json={"fullName": None, "email": None, "username": None, "password": "password123", "confirmPassword": "password123"},
            headers=headers,
        )
        assert res_signup.status_code == 400, (
            f"VULNERABILITY: /api/auth/signup returned {res_signup.status_code} for null fullName/email/username"
        )
        assert res_signup.json()["ok"] is False


# =============================================================================
# Area 2: KeyVault Boundary Inputs & Crypto Robustness
# =============================================================================

class TestArea2KeyVaultBoundaryInputs:
    """
    Stress-test KeyVault.put, KeyVault.get, KeyVault.delete with:
    - null model, null apiKey, null baseUrl, null provider
    - empty strings, whitespace-only strings
    - non-string types, missing keys
    - unicode keys, multi-byte characters, emojis
    - extremely long strings (50KB)
    - session_user variations (None, empty dict, missing fields, object variants)
    - crypto encryption/decryption roundtrip and tampering
    """

    @pytest.mark.asyncio
    async def test_key_vault_null_and_missing_fields(self):
        vault = KeyVault()
        user = {"id": "user_null_test"}

        # Put with completely empty record
        res = await vault.put(user, {})
        assert res["persisted"] is True
        stored = await vault.get(user)
        assert stored["model"] == ""
        assert stored["apiKey"] == ""
        assert stored["baseUrl"] == ""
        assert stored["provider"] == "openrouter"

        # Put with explicit None values
        record_with_nones = {
            "provider": None,
            "model": None,
            "apiKey": None,
            "baseUrl": None,
        }
        res2 = await vault.put(user, record_with_nones)
        assert res2["persisted"] is True
        stored2 = await vault.get(user)
        assert stored2["model"] == ""
        assert stored2["apiKey"] == ""
        assert stored2["baseUrl"] == ""
        assert stored2["provider"] == "openrouter"

    @pytest.mark.asyncio
    async def test_key_vault_whitespace_stripping(self):
        vault = KeyVault()
        user = {"id": "user_ws_test"}
        res = await vault.put(user, {
            "provider": "  OpenAI \n\t ",
            "model": " \t gpt-4o \n ",
            "apiKey": "   sk-proj-12345   ",
            "baseUrl": "  https://api.openai.com/v1  \n",
        })
        assert res["persisted"] is True
        stored = await vault.get(user)
        assert stored["provider"] == "openai"
        assert stored["model"] == "gpt-4o"
        assert stored["apiKey"] == "sk-proj-12345"
        assert stored["baseUrl"] == "https://api.openai.com/v1"

    @pytest.mark.asyncio
    async def test_key_vault_unicode_and_emojis(self):
        vault = KeyVault()
        user = {"id": "user_unicode_🚀"}
        unicode_record = {
            "provider": "openrouter",
            "model": "deepseek-r1:தமிழ்:🌟",
            "apiKey": "sk-🔑-test-🚀-1234",
            "baseUrl": "https://api.example.com/v1/தமிழ்",
        }
        await vault.put(user, unicode_record)
        stored = await vault.get(user)
        assert stored["model"] == "deepseek-r1:தமிழ்:🌟"
        assert stored["apiKey"] == "sk-🔑-test-🚀-1234"
        assert stored["baseUrl"] == "https://api.example.com/v1/தமிழ்"
        assert "1234" in stored["maskedKey"]

    @pytest.mark.asyncio
    async def test_key_vault_extremely_long_strings(self):
        vault = KeyVault()
        user = {"id": "user_long_strings"}
        long_str = "x" * 50000
        await vault.put(user, {
            "provider": "mock",
            "model": long_str,
            "apiKey": long_str,
            "baseUrl": "https://" + long_str[:1000],
        })
        stored = await vault.get(user)
        assert len(stored["model"]) == 50000
        assert len(stored["apiKey"]) == 50000
        assert stored["maskedKey"].endswith("xxxx")

    @pytest.mark.asyncio
    async def test_key_vault_guest_slot_and_user_resolution(self):
        vault = KeyVault()

        # None session_user maps to __guest__
        await vault.put(None, {"apiKey": "guest_key_1"})
        g1 = await vault.get(None)
        assert g1["apiKey"] == "guest_key_1"
        assert g1["persisted"] is False

        # Empty dict session_user maps to __guest__
        g2 = await vault.get({})
        assert g2["apiKey"] == "guest_key_1"

        # User with uid instead of id
        u_uid = {"uid": "google_user_999"}
        await vault.put(u_uid, {"apiKey": "uid_key_2"})
        s_uid = await vault.get(u_uid)
        assert s_uid["apiKey"] == "uid_key_2"
        assert s_uid["persisted"] is True

        # User with username only
        u_uname = {"username": "charlie"}
        await vault.put(u_uname, {"apiKey": "uname_key_3"})
        s_uname = await vault.get(u_uname)
        assert s_uname["apiKey"] == "uname_key_3"
        assert s_uname["persisted"] is True

        # Delete guest slot
        assert await vault.delete(None) is True
        assert await vault.get(None) is None

        # Delete user slot
        assert await vault.delete(u_uid) is True
        assert await vault.get(u_uid) is None

    def test_crypto_aesgcm_tamper_resistance(self):
        secret = "super_secret_aes_key_1234567890"
        plaintext = "sensitive_llm_api_key_xyz_🚀"
        encrypted = encrypt_string(plaintext, secret)

        # Normal decrypt succeeds
        decrypted = decrypt_string(encrypted, secret)
        assert decrypted == plaintext

        # Tampered ciphertext raises Exception
        tampered_payload = dict(encrypted)
        import base64
        tampered_payload["ciphertext"] = base64.b64encode(b"tampered_garbage").decode("ascii")

        with pytest.raises(Exception):
            decrypt_string(tampered_payload, secret)

        # Tampered auth tag raises Exception
        tampered_tag = dict(encrypted)
        tampered_tag["authTag"] = base64.b64encode(b"0123456789abcdef").decode("ascii")
        with pytest.raises(Exception):
            decrypt_string(tampered_tag, secret)

        # Wrong secret raises Exception
        with pytest.raises(Exception):
            decrypt_string(encrypted, "wrong_secret_key_0987654321")


# =============================================================================
# Area 3: Simulation Barrier & Orchestrator Stress
# =============================================================================

class TestArea3SimulationBarrierAndOrchestratorStress:
    """
    Stress-test:
    - enable_barrier=False vs True across repeated rounds
    - barrier timeouts, pre-signalling, and reset behavior
    - panel selection state deduplication with corrupt / duplicate LLM replies
    - dynamic fallback when custom state rosters omit 'Tamil Nadu'
    """

    def test_round_barrier_normalizer_edge_cases(self):
        assert normalize_round_number(0) == 0
        assert normalize_round_number("0") == 0
        assert normalize_round_number(1) == 1
        assert normalize_round_number(" 2 ") == 2
        assert normalize_round_number(3.0) == 3
        assert normalize_round_number(None) is None
        assert normalize_round_number(False) is None
        assert normalize_round_number(True) is None
        assert normalize_round_number([]) is None
        assert normalize_round_number({}) is None
        assert normalize_round_number("invalid") is None
        assert normalize_round_number(-1) is None
        assert normalize_round_number(float("nan")) is None
        assert normalize_round_number(float("inf")) is None

    @pytest.mark.asyncio
    async def test_round_barrier_repeated_signals_and_presignalling(self):
        barrier = RoundBarrier()

        # Pre-signal round 0
        res0 = barrier.mark_round_begun(0)
        assert res0["ok"] is True
        assert res0["round"] == 0
        assert 0 in barrier.pending_round_begins

        # wait_for_round_begin should return immediately without blocking
        await asyncio.wait_for(barrier.wait_for_round_begin(0), timeout=0.5)
        assert 0 not in barrier.pending_round_begins

        # Signaling multiple times for the same round
        barrier.mark_round_begun(1)
        barrier.mark_round_begun(1)
        assert 1 in barrier.pending_round_begins
        await asyncio.wait_for(barrier.wait_for_round_begin(1), timeout=0.5)

    @pytest.mark.asyncio
    async def test_round_barrier_multiple_concurrent_waiters_and_reset(self):
        barrier = RoundBarrier()
        waiter1_done = False
        waiter2_done = False

        async def w1():
            nonlocal waiter1_done
            await barrier.wait_for_round_begin(2)
            waiter1_done = True

        async def w2():
            nonlocal waiter2_done
            await barrier.wait_for_round_begin(2)
            waiter2_done = True

        t1 = asyncio.create_task(w1())
        t2 = asyncio.create_task(w2())
        await asyncio.sleep(0.05)

        assert 2 in barrier.round_begin_waiters
        assert len(barrier.round_begin_waiters[2]) == 2

        # Reset should unblock all waiters immediately
        barrier.reset()
        await asyncio.gather(t1, t2)
        assert waiter1_done is True
        assert waiter2_done is True
        assert len(barrier.round_begin_waiters) == 0

    def test_orchestrator_mark_round_begun_disabled_barrier(self):
        state = SimulationState()
        sse = SseManager()
        # Orchestrator with barrier=None (enable_barrier=False)
        orch = CouncilOrchestrator(
            config=settings,
            driver=create_driver("mock"),
            sse_manager=sse,
            state=state,
            barrier=None,
        )

        # Must safely return ok: True with round number, no AttributeError
        res = orch.mark_round_begun(0)
        assert res["ok"] is True
        assert res["round"] == 0

        res1 = orch.mark_round_begun("1")
        assert res1["ok"] is True
        assert res1["round"] == 1

        # Invalid round must return ok: False
        res_bad = orch.mark_round_begun("invalid")
        assert res_bad["ok"] is False
        assert res_bad["round"] is None

        res_none = orch.mark_round_begun(None)
        assert res_none["ok"] is False

    @pytest.mark.asyncio
    async def test_select_panel_deduplication_and_roster_replenishment(self):
        state = SimulationState()
        sse = SseManager()
        orch = CouncilOrchestrator(
            config=settings,
            driver=create_driver("mock"),
            sse_manager=sse,
            state=state,
            barrier=RoundBarrier(),
        )

        all_states = ["Maharashtra", "Tamil Nadu", "Uttar Pradesh", "Gujarat", "Karnataka", "West Bengal", "Punjab"]
        declarations = [{"state": s, "message": f"{s} statement"} for s in all_states]

        # Scenario A: LLM returns duplicates and foreign states
        duplicate_response = json.dumps({
            "selected": ["Karnataka", "Karnataka", "Narnia", "Karnataka", "Gujarat", "Gujarat"]
        })
        with patch.object(orch, "_complete", new=AsyncMock(return_value=duplicate_response)):
            selected, benched = await orch._select_panel(declarations, all_states, panel_size=5)
            # Deduplicated: Karnataka, Gujarat. Then filled up to 5 from all_states without duplicates.
            assert len(selected) == 5
            assert len(set(selected)) == 5
            assert "Karnataka" in selected
            assert "Gujarat" in selected
            assert "Narnia" not in selected
            assert len(benched) == len(all_states) - 5
            for s in selected:
                assert s in all_states
                assert s not in benched

        # Scenario B: LLM returns unparseable garbage -> falls back to random without crash
        with patch.object(orch, "_complete", new=AsyncMock(return_value="GARBAGE NOT JSON")):
            selected, benched = await orch._select_panel(declarations, all_states, panel_size=5)
            assert len(selected) == 5
            assert len(set(selected)) == 5
            assert len(benched) == 2

    @pytest.mark.asyncio
    async def test_select_reply_state_dynamic_fallback_no_tamil_nadu(self):
        state = SimulationState()
        sse = SseManager()
        custom_cfg = MagicMock()
        custom_cfg.council_states = ["Texas", "California", "Florida", "Washington"]
        orch = CouncilOrchestrator(
            config=custom_cfg,
            driver=create_driver("mock"),
            sse_manager=sse,
            state=state,
            barrier=RoundBarrier(),
        )

        # If LLM fails and rebuttal_states is empty and fallback_states is provided
        with patch.object(orch, "_complete", new=AsyncMock(side_effect=Exception("LLM network failure"))):
            chosen = await orch._select_reply_state(
                story={"title": "Test Policy"},
                transcript=[],
                rebuttal_states=[],
                fallback_states=["California", "Texas"],
            )
            assert chosen == "California"

            # If fallback_states is also empty, falls back to custom_cfg.council_states[0]
            chosen2 = await orch._select_reply_state(
                story={"title": "Test Policy"},
                transcript=[],
                rebuttal_states=[],
                fallback_states=[],
            )
            assert chosen2 == "Texas"


# =============================================================================
# Area 4: Concurrency Collision (Overlapping POST /api/run)
# =============================================================================

class TestArea4ConcurrencyCollision:
    """
    Stress-test overlapping calls while council simulation is active:
    - Active simulation in progress -> overlapping POST /api/run returns HTTP 409 Conflict
    - Overlapping POST /api/config during active run returns HTTP 409 Conflict
    - Overlapping GET /api/trigger during active run returns HTTP 409 Conflict
    - Session state and locks remain uncorrupted
    """

    def test_concurrency_collision_active_run_returns_409(self):
        client = TestClient(app)
        user = {"id": "user_concurrency_409"}
        guard.register_session("token_concurrency_409", user)
        user_sess = session_registry.resolve(user)
        headers = {"Authorization": "Bearer token_concurrency_409"}

        # Simulate active council running on user session
        user_sess.orchestrator.state.set_running(True)
        # Ensure round_begin_waiters is empty so it's actively executing
        user_sess.orchestrator.barrier.round_begin_waiters.clear()

        try:
            # Overlapping POST /api/run on active session returns 409 Conflict
            res_run = client.post("/api/run", json={"query": "Overlapping Policy", "provider": "mock"}, headers=headers)
            assert res_run.status_code == 409, f"Expected 409 Conflict on /api/run, got {res_run.status_code}"
            data_run = res_run.json()
            assert data_run.get("ok") is False
            assert data_run.get("running") is True
            assert "already in progress" in data_run.get("error", "")

            # Overlapping POST /api/config on active session returns 409 Conflict
            res_cfg = client.post("/api/config", json={"provider": "mock", "model": "m"}, headers=headers)
            assert res_cfg.status_code == 409, f"Expected 409 Conflict on /api/config, got {res_cfg.status_code}"
            assert res_cfg.json().get("ok") is False

            # Overlapping GET /api/trigger on active session returns 409 Conflict
            res_trig = client.get("/api/trigger", headers=headers)
            assert res_trig.status_code == 409, f"Expected 409 Conflict on /api/trigger, got {res_trig.status_code}"
            assert res_trig.json().get("ok") is False

            # State was not corrupted by rejected calls
            assert user_sess.orchestrator.is_council_running() is True
        finally:
            user_sess.orchestrator.state.set_running(False)
            user_sess.orchestrator.barrier.reset()

    @pytest.mark.asyncio
    async def test_concurrency_barrier_pause_replacement_without_deadlock(self):
        client = TestClient(app)
        headers = {"Authorization": "Bearer test_barrier_replace_token"}

        # Start a real mock run
        res = client.post("/api/run", json={"query": "Initial Policy", "provider": "mock", "model": "mock-model"}, headers=headers)
        assert res.status_code == 200
        assert res.json().get("started") is True

        bundle = next((b for b in session_registry._sessions.values() if b.current_task is not None), None)
        if not bundle:
            bundle = session_registry.default_session

        # Give task a brief moment to reach barrier wait
        for _ in range(20):
            if bundle.orchestrator.is_council_running() and bundle.orchestrator.barrier and bundle.orchestrator.barrier.round_begin_waiters:
                break
            await asyncio.sleep(0.05)

        # While waiting at barrier, a new /api/run cancels old and takes over
        res_replace = client.post("/api/run", json={"query": "Replacement Policy", "provider": "mock", "model": "mock-model"}, headers=headers)
        assert res_replace.status_code == 200
        assert res_replace.json().get("started") is True

        # Clean up
        if hasattr(bundle, "current_task") and bundle.current_task and not bundle.current_task.done():
            bundle.current_task.cancel()
        bundle.orchestrator.barrier.reset()
        bundle.orchestrator.state.release()
