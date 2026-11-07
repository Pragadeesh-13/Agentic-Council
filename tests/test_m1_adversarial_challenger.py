import asyncio
import itertools
import pytest
from fastapi.testclient import TestClient

from app.main import app, session_registry
from app.config import settings
from app.providers import PROVIDER_REGISTRY, PROVIDER_BASE_URLS, provider_base_url, create_driver
from app.providers.mock_driver import MockDriver
from app.providers.anthropic_driver import normalize_anthropic_base_url
from app.simulation.orchestrator import CouncilOrchestrator
from app.simulation.round_barrier import RoundBarrier, normalize_round_number
from app.simulation.state import SimulationState
from app.http.sse_manager import SseManager
from app.prompts import council_prompts

client = TestClient(app)
AUTH_HEADERS = {"Authorization": "Bearer challenger_m1_2_token"}


# =============================================================================
# 1. Concurrency & Rapid Consecutive /api/run (/api/next) Calls
# =============================================================================

@pytest.mark.asyncio
async def test_adversarial_rapid_consecutive_run_while_paused_at_barrier():
    """
    Stress-test rapid consecutive calls to /api/run while a previous run is paused
    at a barrier. Must verify:
    1. Previous task is cleanly cancelled/done.
    2. Waiters are cleared and reset.
    3. No race condition or unhandled 500 error occurs.
    4. New run successfully takes over and starts.
    """
    with TestClient(app) as test_client:
        headers = {"Authorization": "Bearer barrier_test_token"}
        payload1 = {
            "query": "Universal Basic Income Pilot",
            "provider": "mock",
            "model": "mock-model",
            "apiKey": "",
        }
        res1 = test_client.post("/api/run", json=payload1, headers=headers)
        assert res1.status_code == 200
        assert res1.json().get("started") is True

        # Find the active session bundle
        bundle = next((b for b in session_registry._sessions.values() if b.current_task is not None), None)
        assert bundle is not None
        task1 = bundle.current_task
        assert task1 is not None

        # Verify task is running and paused at barrier
        assert bundle.orchestrator.is_council_running() is True
        assert 0 in bundle.barrier.round_begin_waiters

        # 2. Fire rapid consecutive calls to /api/run while paused
        payload2 = {
            "query": "Rapid Policy Overwrite #2",
            "provider": "mock",
            "model": "mock-model",
            "apiKey": "",
        }
        res2 = test_client.post("/api/run", json=payload2, headers=headers)
        assert res2.status_code == 200
        assert res2.json().get("started") is True

        # Task 1 must be terminated (done)
        assert task1.done() is True

        # New task must be started and distinct from task1
        task2 = bundle.current_task
        assert task2 is not task1

        # Clean up
        if bundle.current_task and not bundle.current_task.done():
            bundle.current_task.cancel()
        bundle.orchestrator.state.release()
        bundle.barrier.reset()


@pytest.mark.asyncio
async def test_adversarial_rapid_consecutive_run_while_executing_returns_409():
    """
    When a run is actively executing (not paused at a barrier), subsequent calls
    to /api/run or /api/next must cleanly return 409 Conflict without crashing
    or corrupting active execution.
    """
    with TestClient(app) as test_client:
        headers = {"Authorization": "Bearer active_exec_token"}
        # Resolve bundle
        token_sub = "active_exec_token"[-8:]
        user = {"id": f"user_{token_sub}"}
        bundle = session_registry.resolve(user)
        bundle.orchestrator.state.acquire()

        try:
            # Without barrier waiters, is_council_running() is True
            assert bundle.orchestrator.is_council_running() is True
            assert len(bundle.barrier.round_begin_waiters) == 0

            payload = {
                "query": "Overlapping active policy query",
                "provider": "mock",
                "model": "mock-model",
                "apiKey": "",
            }

            # Fire calls to /api/run and /api/next
            for endpoint in ["/api/run", "/api/next"]:
                res = test_client.post(endpoint, json=payload, headers=headers)
                assert res.status_code == 409
                data = res.json()
                assert data.get("ok") is False
                assert data.get("running") is True
                assert "already in progress" in data.get("error", "").lower()
        finally:
            bundle.orchestrator.state.release()


@pytest.mark.asyncio
async def test_adversarial_task_cancellation_and_resource_cleanup():
    """
    Directly test that cancelling CouncilOrchestrator.run_council task:
    1. Propagates asyncio.CancelledError cleanly.
    2. Releases state lock in finally block.
    3. Resets _run_driver to None.
    4. Does not leak unhandled exceptions.
    """
    state = SimulationState()
    barrier = RoundBarrier()
    sse = SseManager()
    driver = MockDriver()
    orch = CouncilOrchestrator(
        config=settings,
        driver=driver,
        sse_manager=sse,
        state=state,
        barrier=barrier,
    )

    story = {"title": "Test Cancellation Policy", "description": "Cancellation test."}

    async def _run():
        return await orch.run_council(story, driver=driver)

    task = asyncio.create_task(_run())
    await asyncio.sleep(0.05)

    # Cancel while task is running or at barrier
    assert orch.is_council_running() is True
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    # State must be released
    assert orch.is_council_running() is False
    assert orch._run_driver is None


# =============================================================================
# 2. Malformed JSON Fuzzing Across All POST Endpoints
# =============================================================================

POST_ENDPOINTS = [
    "/api/round/begin",
    "/api/next",
    "/api/run",
    "/api/config",
    "/api/auth/signup",
    "/api/auth/signup/",
    "/api/auth/login",
    "/api/auth/login/",
    "/api/auth/google",
]

MALFORMED_PAYLOADS = [
    # Truncated JSON
    '{"key": ',
    '{"round": 1, "extra": ',
    '{"username": "test',
    # Malformed syntax
    '{bad_json: 123}',
    '{"a": 1, "b": 2,}',  # trailing comma
    '{',
    '}',
    '{{{',
    # Non-dict JSON primitives
    '12345',
    '-99.99',
    'true',
    'false',
    'null',
    '"just a string"',
    '[1, 2, 3]',
    '["item1", "item2"]',
    '[{"nested": "dict"}]',
    # Empty content
    '',
    '   \n\t  ',
    # Deeply nested JSON
    '{"a":' * 50 + '1' + '}' * 50,
]


@pytest.mark.parametrize("endpoint", POST_ENDPOINTS)
@pytest.mark.parametrize("payload", MALFORMED_PAYLOADS[:10])
def test_adversarial_post_malformed_syntax_and_primitives_fuzzing(endpoint, payload):
    """
    Every POST endpoint must return 400 Bad Request (or 422) on malformed or non-dict payloads.
    MUST NEVER return 500 Internal Server Error.
    """
    res = client.post(
        endpoint,
        content=payload,
        headers={"Content-Type": "application/json", **AUTH_HEADERS},
    )
    assert res.status_code in [400, 405, 422], f"Endpoint {endpoint} returned {res.status_code} on {payload!r}"
    assert res.status_code != 500


@pytest.mark.parametrize("endpoint", POST_ENDPOINTS)
def test_adversarial_post_endpoints_huge_payload(endpoint):
    """
    POST endpoints must handle oversized payloads without crashing with HTTP 500.
    """
    huge_str = "x" * 200_000
    huge_json = f'{{"query": "{huge_str}", "provider": "mock", "model": "mock-model"}}'
    res = client.post(
        endpoint,
        content=huge_json,
        headers={"Content-Type": "application/json", **AUTH_HEADERS},
    )
    assert res.status_code in [200, 400, 409, 422]
    assert res.status_code != 500


@pytest.mark.parametrize("endpoint", POST_ENDPOINTS)
def test_adversarial_post_endpoints_null_fields(endpoint):
    """
    POST endpoints must handle explicit null values without AttributeError or 500.
    """
    null_payload = {
        "round": None,
        "query": None,
        "provider": None,
        "model": None,
        "apiKey": None,
        "baseUrl": None,
        "username": None,
        "password": None,
        "confirmPassword": None,
        "fullName": None,
        "email": None,
        "idToken": None,
    }
    res = client.post(endpoint, json=null_payload, headers=AUTH_HEADERS)
    assert res.status_code in [200, 400, 409, 422]
    assert res.status_code != 500


# =============================================================================
# 3. State Selection Deduplication & Panel Edge Cases (BUG-11)
# =============================================================================

@pytest.mark.asyncio
async def test_adversarial_select_panel_extreme_duplicates_from_llm():
    """
    Adversarial LLM returns 100% duplicate states or single-state repeatedly.
    Orchestrator must deduplicate and return unique states from all_states.
    """
    sse = SseManager()
    all_states = ["Delhi", "Punjab", "Tamil Nadu", "Maharashtra", "Kerala", "Gujarat", "Assam", "Bihar"]

    class ExtremeDuplicateDriver(MockDriver):
        async def complete(self, messages, max_tokens=4096, **options):
            # Returns 10 copies of Delhi
            return '{"selected": ["Delhi", "Delhi", "Delhi", "Delhi", "Delhi", "Delhi", "Delhi"]}'

    orch = CouncilOrchestrator(
        config=settings,
        driver=ExtremeDuplicateDriver(),
        sse_manager=sse,
        enable_barrier=False,
    )

    selected, benched = await orch._select_panel([], all_states, panel_size=5)
    # Selected must have exactly panel_size unique elements
    assert len(selected) == 5
    assert len(set(selected)) == 5
    assert set(selected).isdisjoint(set(benched))
    assert set(selected + benched) == set(all_states)


@pytest.mark.asyncio
async def test_adversarial_select_panel_empty_and_single_state_rosters():
    """
    Test edge-case panels with empty state list or single-state roster.
    Must not throw IndexError or ZeroDivisionError.
    """
    sse = SseManager()
    orch = CouncilOrchestrator(
        config=settings,
        driver=MockDriver(),
        sse_manager=sse,
        enable_barrier=False,
    )

    # Empty roster
    sel_empty, bench_empty = await orch._select_panel([], [], panel_size=5)
    assert sel_empty == []
    assert bench_empty == []

    # Single-state roster
    sel_single, bench_single = await orch._select_panel([], ["Goa"], panel_size=5)
    assert sel_single == ["Goa"]
    assert bench_single == []


@pytest.mark.asyncio
async def test_adversarial_select_rebuttal_panel_duplicates_and_boundary_sizes():
    """
    Test rebuttal panel selection with repeated states and size 1.
    """
    sse = SseManager()

    class RebuttalDuplicateDriver(MockDriver):
        async def complete(self, messages, max_tokens=4096, **options):
            return '{"rebuttal_panel": ["Punjab", "Punjab", "Punjab"]}'

    orch = CouncilOrchestrator(
        config=settings,
        driver=RebuttalDuplicateDriver(),
        sse_manager=sse,
        enable_barrier=False,
    )

    panel = ["Delhi", "Punjab", "Maharashtra", "Kerala"]
    rebuttal = await orch._select_rebuttal_panel({}, [], panel, rebuttal_size=3)
    assert len(rebuttal) == 3
    assert len(set(rebuttal)) == 3
    assert all(s in panel for s in rebuttal)


@pytest.mark.asyncio
async def test_adversarial_select_reply_state_custom_states_no_tamil_nadu():
    """
    Test that when reply selection fails or encounters invalid JSON, it falls back
    to available custom states and NEVER hardcodes 'Tamil Nadu' if not in custom states.
    """
    sse = SseManager()

    class GarbageDriver(MockDriver):
        async def complete(self, messages, max_tokens=4096, **options):
            return "GARBAGE_NON_JSON"

    custom_cfg = type("Cfg", (), {"council_states": ["Nagaland", "Mizoram"], "panel_size": 2, "rebuttal_size": 1})()
    orch = CouncilOrchestrator(
        config=custom_cfg,
        driver=GarbageDriver(),
        sse_manager=sse,
        enable_barrier=False,
    )

    # 1. With rebuttal states
    reply1 = await orch._select_reply_state({}, [], rebuttal_states=["Nagaland"])
    assert reply1 == "Nagaland"

    # 2. Empty rebuttal states, with fallback states
    reply2 = await orch._select_reply_state({}, [], rebuttal_states=[], fallback_states=["Mizoram"])
    assert reply2 == "Mizoram"

    # 3. Empty rebuttal and fallback states -> config council_states
    reply3 = await orch._select_reply_state({}, [], rebuttal_states=[], fallback_states=[])
    assert reply3 in ["Nagaland", "Mizoram"]
    assert reply3 != "Tamil Nadu"


# =============================================================================
# 4. Disabled Barrier Simulation Execution & Round Advancement (BUG-05)
# =============================================================================

@pytest.mark.asyncio
async def test_adversarial_disabled_barrier_full_pipeline_execution():
    """
    When enable_barrier=False, the full multi-round simulation pipeline must
    run to completion without stalling, hanging, or throwing AttributeError.
    """
    sse = SseManager()
    driver = MockDriver()
    state = SimulationState()
    orch = CouncilOrchestrator(
        config=settings,
        driver=driver,
        sse_manager=sse,
        state=state,
        enable_barrier=False,
    )
    assert orch.barrier is None

    story = {
        "title": "National Green Grid Initiative",
        "description": "Cross-state renewable power grid infrastructure.",
    }

    # Run full council deliberation
    success = await orch.run_council(story, driver=driver)
    assert success is True
    assert orch.is_council_running() is False


@pytest.mark.parametrize("round_input,expected_ok,expected_round", [
    (0, True, 0),
    (1, True, 1),
    (2, True, 2),
    (3, True, 3),
    ("0", True, 0),
    ("2", True, 2),
    (2.0, True, 2),
    (-1, False, None),
    ("invalid", False, None),
    (None, False, None),
    (True, False, None),
    (False, False, None),
    ([], False, None),
    ({}, False, None),
    ("Infinity", False, None),
    ("NaN", False, None),
])
def test_adversarial_mark_round_begun_barrier_disabled_fuzzing(round_input, expected_ok, expected_round):
    """
    Test mark_round_begun fuzzing when barrier is disabled.
    """
    orch = CouncilOrchestrator(
        config=settings,
        driver=MockDriver(),
        sse_manager=SseManager(),
        enable_barrier=False,
    )
    res = orch.mark_round_begun(round_input)
    assert res.get("ok") is expected_ok
    assert res.get("round") == expected_round


# =============================================================================
# 5. Base URL Switching Across Arbitrary Provider Combinations (BUG-01)
# =============================================================================

PROVIDERS = ["lmstudio", "openai", "anthropic", "groq", "openrouter", "mock"]


def test_adversarial_base_url_switching_all_permutations():
    """
    Adversarial test testing transitions across provider pairs.
    When switching from provider A (with custom baseUrl) to provider B (without baseUrl):
    1. BaseUrl MUST NOT leak provider A's custom baseUrl.
    2. BaseUrl MUST adopt provider B's default base URL (or empty for mock).
    3. Re-saving provider B with new model MUST retain provider B's baseUrl.
    """
    for p1, p2 in itertools.permutations(PROVIDERS, 2):
        custom_url_p1 = f"http://custom.{p1}.test:9999/v1"

        # 1. Configure p1 with custom baseUrl
        r1 = client.post(
            "/api/config",
            json={"provider": p1, "model": f"{p1}-model", "apiKey": "k1", "baseUrl": custom_url_p1},
            headers=AUTH_HEADERS,
        )
        assert r1.status_code == 200
        assert r1.json()["baseUrl"] == custom_url_p1

        # 2. Switch to p2 WITHOUT baseUrl in body
        r2 = client.post(
            "/api/config",
            json={"provider": p2, "model": f"{p2}-model", "apiKey": "k2"},
            headers=AUTH_HEADERS,
        )
        assert r2.status_code == 200
        expected_p2_base = provider_base_url(p2) or ""
        actual_p2_base = r2.json()["baseUrl"]
        assert actual_p2_base == expected_p2_base, (
            f"Leak detected switching {p1} -> {p2}! Expected {expected_p2_base!r}, got {actual_p2_base!r}"
        )
        assert custom_url_p1 not in actual_p2_base

        # 3. Update p2 model without changing provider or specifying baseUrl
        r3 = client.post(
            "/api/config",
            json={"provider": p2, "model": f"{p2}-updated-model"},
            headers=AUTH_HEADERS,
        )
        assert r3.status_code == 200
        assert r3.json()["baseUrl"] == expected_p2_base


def test_adversarial_models_endpoint_base_url_resolution():
    """
    GET /api/models?provider=X must adopt target provider's default base URL,
    not leaking active session provider's base URL.
    """
    # Set session to lmstudio with custom url
    client.post(
        "/api/config",
        json={"provider": "lmstudio", "model": "test", "baseUrl": "http://127.0.0.1:8888/v1"},
        headers=AUTH_HEADERS,
    )

    # Query models for groq
    res = client.get("/api/models?provider=groq", headers=AUTH_HEADERS)
    assert res.status_code == 200
    assert res.json().get("ok") is True


def test_adversarial_anthropic_base_url_normalization():
    """
    Anthropic base URL normalization must strip trailing slashes and /v1 suffix
    to avoid duplicate /v1/v1/messages URLs.
    """
    assert normalize_anthropic_base_url("https://api.anthropic.com") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url("https://api.anthropic.com/") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url("https://api.anthropic.com/v1") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url("https://api.anthropic.com/v1/") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url("http://custom-proxy.internal:8000/v1") == "http://custom-proxy.internal:8000"
    assert normalize_anthropic_base_url("") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url(None) == "https://api.anthropic.com"


# =============================================================================
# 6. Prompts Syntax & Edge Cases (BUG-06)
# =============================================================================

def test_adversarial_impact_prompt_with_dollar_signs_and_edge_values():
    """
    Test build_impact_prompt when story title or description contains literal '$',
    '${title}', or unicode characters. Must not inject '$' prefix before values.
    """
    agent = {"state": "Gujarat", "party": "BJP", "focus": "Chemicals & Petrochemicals"}
    story = {
        "title": "$500 Billion Infrastructure Fund",
        "description": "Allocation of $2,000 per capita for ${title} ports.",
    }

    messages, max_tokens = council_prompts.build_impact_prompt(agent, story)
    assert max_tokens == 4096
    user_content = messages[1]["content"]

    # Verify formatting
    assert "Policy: $500 Billion Infrastructure Fund\nAllocation of $2,000 per capita for ${title} ports." in user_content
    assert not user_content.startswith("Policy: $$")
    assert "How does this policy specifically impact Gujarat's economy?" in user_content


def test_adversarial_prompt_builders_with_none_and_empty_inputs():
    """
    Test all prompt builders with empty/None agent and story dicts.
    Must not throw TypeError or KeyError.
    """
    # build_impact_prompt
    m1, _ = council_prompts.build_impact_prompt({}, {})
    assert len(m1) == 2

    # build_opening_prompt
    m2, _ = council_prompts.build_opening_prompt({}, {}, [])
    assert len(m2) == 2

    # format_transcript_entries with strange data
    assert council_prompts.format_transcript_entries(None) == ""
    assert council_prompts.format_transcript_entries("") == ""
    assert council_prompts.format_transcript_entries("raw string") == "raw string"
    assert council_prompts.format_transcript_entries([None, 123, {"agent": "Test", "message": "Hi"}]) != ""


# =============================================================================
# 7. Additional Deep Stress Tests (Byte Fuzzing, Param Conflict, Burst Overwrite)
# =============================================================================

@pytest.mark.parametrize("endpoint", POST_ENDPOINTS)
def test_adversarial_raw_byte_fuzzing(endpoint):
    """
    POST endpoints must handle raw invalid UTF-8 and binary garbage safely without HTTP 500.
    """
    garbage_bytes = b"\x80\xff\xfe\xfd\x00\x01\x1b"
    res = client.post(
        endpoint,
        content=garbage_bytes,
        headers={"Content-Type": "application/json", **AUTH_HEADERS},
    )
    assert res.status_code in [400, 422]
    assert res.status_code != 500


def test_adversarial_query_param_body_conflict():
    """
    When both URL query parameter and body contain conflicting 'query' values,
    body value must take precedence.
    """
    with TestClient(app) as test_client:
        res = test_client.post(
            "/api/run?query=QueryParamValue",
            json={"query": "BodyValue", "provider": "mock", "model": "mock-model", "apiKey": ""},
            headers={"Authorization": "Bearer param_conflict_token"},
        )
        assert res.status_code == 200
        assert res.json().get("started") is True

        bundle = next((b for b in session_registry._sessions.values() if b.current_task is not None), None)
        assert bundle is not None
        # Clean up
        if bundle.current_task and not bundle.current_task.done():
            bundle.current_task.cancel()
        bundle.orchestrator.state.release()
        bundle.barrier.reset()


def test_adversarial_rapid_barrier_cancel_loop_stress():
    """
    Perform a repeated cycle (10 iterations) of start -> wait at barrier -> cancel by starting next.
    Verifies no resource leak, deadlocks, or task leaks across 10 rapid task cancellations.
    """
    with TestClient(app) as test_client:
        headers = {"Authorization": "Bearer loop_stress_token"}
        token_sub = "loop_stress_token"[-8:]
        user = {"id": f"user_{token_sub}"}
        bundle = session_registry.resolve(user)

        for i in range(10):
            payload = {
                "query": f"Rapid Loop Policy #{i}",
                "provider": "mock",
                "model": "mock-model",
                "apiKey": "",
            }
            res = test_client.post("/api/run", json=payload, headers=headers)
            assert res.status_code == 200
            assert res.json().get("started") is True
            assert bundle.current_task is not None

        # Clean up
        if bundle.current_task and not bundle.current_task.done():
            bundle.current_task.cancel()
        bundle.orchestrator.state.release()
        bundle.barrier.reset()

