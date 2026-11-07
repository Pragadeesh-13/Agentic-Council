import asyncio
import json
import threading
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from app.config import settings
from app.simulation.state import SimulationState
from app.simulation.round_barrier import RoundBarrier, normalize_round_number
from app.simulation.session_registry import SessionRegistry, SessionBundle, DEFAULT_SESSION_ID
from app.simulation.keyword_analyzer import analyze_keywords, classify_impact_by_keywords
from app.simulation.orchestrator import CouncilOrchestrator
from app.http.sse_manager import SseManager

from app.personas.state_profiles import (
    STATE_PROFILES,
    DEFAULT_COUNCIL_STATES,
    DEFAULT_NEUTRAL_PROFILE,
    get_profile,
)
from app.personas.roster_builder import build_agent_roster
from app.personas.alliance_resolver import (
    resolve_allies,
    resolve_dynamic_alliances,
    format_alliance_directive,
)

import app.prompts as prompts
from app.prompts.council_prompts import (
    format_transcript_entries,
    build_impact_prompt,
    build_opening_prompt,
    build_rebuttal_prompt,
    build_reply_prompt,
)
from app.prompts.verdict_prompts import (
    build_round_summary_prompt,
    build_council_summary_prompt,
    build_impact_assessment_prompt,
    build_verdict_prompt,
)
from app.prompts.selection_prompts import (
    build_selection_prompt,
    build_rebuttal_selection_prompt,
    build_reply_selection_prompt,
)
from app.prompts.policy_prompts import (
    build_title_prompt,
    build_summary_prompt,
)

from app.providers import (
    create_driver,
    provider_base_url,
    PROVIDER_REGISTRY,
    PROVIDER_BASE_URLS,
)
from app.providers.base_driver import BaseLlmDriver
from app.providers.openai_driver import (
    OpenAiDriver,
    normalize_base_url,
    is_thinking_unsupported_error,
    resolve_think_setting,
    CURATED_MODELS,
)
from app.providers.anthropic_driver import (
    AnthropicDriver,
    normalize_anthropic_base_url,
    format_anthropic_payload,
    ANTHROPIC_MODELS,
)
from app.providers.mock_driver import MockDriver


# ==============================================================================
# Tier 5 — Section 1: Simulation State & Concurrency Stress Testing
# ==============================================================================

class TestSimulationStateAdversarial:
    """Adversarial stress-testing of thread safety, lock acquisition, and state transitions."""

    def test_simulation_state_concurrency_stress(self):
        state = SimulationState()
        success_count = [0]
        failure_count = [0]
        threads = []

        def worker():
            for _ in range(50):
                if state.acquire():
                    success_count[0] += 1
                    assert state.is_running() is True
                    state.release()
                else:
                    failure_count[0] += 1

        for _ in range(16):
            t = threading.Thread(target=worker)
            threads.append(t)
            t.start()

        for t in threads:
            t.join()

        assert state.is_running() is False
        assert success_count[0] > 0
        assert failure_count[0] >= 0

    def test_simulation_state_property_and_method_parity(self):
        state = SimulationState()
        assert state.is_running() is False
        assert state.council_running is False

        # Truthy / Falsy coercion
        state.set_running(True)
        assert state.is_running() is True
        assert state.council_running is True

        state.council_running = False
        assert state.is_running() is False
        assert state.council_running is False

        state.set_running(1)
        assert state.council_running is True

        state.set_running(0)
        assert state.council_running is False

    def test_simulation_state_history_and_story_edge_cases(self):
        state = SimulationState()
        assert state.get_latest_story() is None
        assert state.get_story() is None

        # None story does not append to history
        state.set_latest_story(None)
        assert state.get_latest_story() is None
        assert len(state._history) == 0

        # Valid story updates latest story and appends
        story1 = {"title": "Story Alpha", "summary": "Summary Alpha"}
        state.set_story(story1)
        assert state.get_story() == story1
        assert len(state._history) == 1

        story2 = {"title": "Story Beta", "summary": "Summary Beta"}
        state.set_latest_story(story2)
        assert state.get_latest_story() == story2
        assert len(state._history) == 2

        # Reset clears running flag, latest story, and history
        state.set_running(True)
        state.reset()
        assert state.is_running() is False
        assert state.get_latest_story() is None
        assert len(state._history) == 0


# ==============================================================================
# Tier 5 — Section 2: Round Barrier Boundary & Race Condition Hardening
# ==============================================================================

class TestRoundBarrierAdversarial:
    """Stress-testing round barrier input fuzzing, multi-waiter races, and callback safety."""

    def test_normalize_round_number_edge_cases(self):
        # Booleans must return None (bool is int subclass in Python)
        assert normalize_round_number(True) is None
        assert normalize_round_number(False) is None

        # Floats: NaN, Inf, -Inf
        assert normalize_round_number(float("nan")) is None
        assert normalize_round_number(float("inf")) is None
        assert normalize_round_number(float("-inf")) is None

        # String representations
        assert normalize_round_number("0") == 0
        assert normalize_round_number(" 42 ") == 42
        assert normalize_round_number("3.99") == 3
        assert normalize_round_number("-0.0") == 0
        assert normalize_round_number("-1") is None
        assert normalize_round_number("1e3") == 1000
        assert normalize_round_number("") is None
        assert normalize_round_number("   ") is None
        assert normalize_round_number("NaN") is None
        assert normalize_round_number("Infinity") is None
        assert normalize_round_number("foo_bar") is None

        # Non-primitive and container types
        assert normalize_round_number([]) is None
        assert normalize_round_number({}) is None
        assert normalize_round_number((1, 2)) is None
        assert normalize_round_number(set()) is None
        assert normalize_round_number(object()) is None
        assert normalize_round_number(None) is None

    @pytest.mark.asyncio
    async def test_round_barrier_multiple_concurrent_waiters(self):
        barrier = RoundBarrier()
        completed = []

        async def waiter(idx: int):
            await barrier.wait_for_round_begin(2)
            completed.append(idx)

        tasks = [asyncio.create_task(waiter(i)) for i in range(5)]
        await asyncio.sleep(0.01)
        assert len(completed) == 0
        assert 2 in barrier.round_begin_waiters
        assert len(barrier.round_begin_waiters[2]) == 5

        # Signal round 2
        res = barrier.mark_round_begun(2)
        assert res == {"ok": True, "round": 2}

        await asyncio.gather(*tasks)
        assert len(completed) == 5

    @pytest.mark.asyncio
    async def test_round_barrier_on_waiting_callback_exception_safety(self):
        barrier = RoundBarrier()

        def broken_callback(r: int):
            raise RuntimeError("Callback explosion!")

        waiter_task = asyncio.create_task(barrier.wait_for_round_begin(1, on_waiting=broken_callback))
        await asyncio.sleep(0.01)
        assert not waiter_task.done()

        # Should unblock cleanly
        barrier.mark_round_begun(1)
        await waiter_task
        assert waiter_task.done()

    @pytest.mark.asyncio
    async def test_round_barrier_reset_unblocks_all_pending_waiters(self):
        barrier = RoundBarrier()
        unblocked = []

        async def waiter(r: int):
            await barrier.wait_for_round_begin(r)
            unblocked.append(r)

        tasks = [
            asyncio.create_task(waiter(1)),
            asyncio.create_task(waiter(2)),
            asyncio.create_task(waiter(3)),
        ]
        await asyncio.sleep(0.01)
        assert len(unblocked) == 0

        # Reset should set all waiter events and clear tracking
        barrier.reset()
        await asyncio.gather(*tasks)
        assert len(unblocked) == 3
        assert len(barrier.round_begin_waiters) == 0
        assert len(barrier.pending_round_begins) == 0

    def test_round_barrier_mark_invalid_round_numbers(self):
        barrier = RoundBarrier()
        for invalid in [None, -1, "bad", True, False, float("nan"), []]:
            res = barrier.mark_round_begun(invalid)
            assert res == {"ok": False, "round": None}
        assert len(barrier.pending_round_begins) == 0

    @pytest.mark.asyncio
    async def test_round_barrier_pre_signal_consumption(self):
        barrier = RoundBarrier()
        # Mark round 4 before any waiter exists
        res = barrier.mark_round_begun("4")
        assert res == {"ok": True, "round": 4}
        assert 4 in barrier.pending_round_begins

        # Waiter consumes the pre-signalled round immediately
        on_waiting_called = []
        await barrier.wait_for_round_begin(4, on_waiting=lambda r: on_waiting_called.append(r))
        assert len(on_waiting_called) == 0
        assert 4 not in barrier.pending_round_begins

        # Second waiter on round 4 must block because the pre-signal was consumed
        task = asyncio.create_task(barrier.wait_for_round_begin(4, on_waiting=lambda r: on_waiting_called.append(r)))
        await asyncio.sleep(0.01)
        assert not task.done()
        assert on_waiting_called == [4]

        barrier.mark_round_begun(4)
        await task
        assert task.done()


# ==============================================================================
# Tier 5 — Section 3: Session Registry Lifecycle & LRU Eviction Hardening
# ==============================================================================

class TestSessionRegistryAdversarial:
    """Stress-testing user identification, LRU eviction, and task lifecycle management."""

    def test_session_registry_resolve_varied_user_payloads(self):
        mock_driver = MockDriver()
        registry = SessionRegistry(config=settings, driver=mock_driver)

        # 1. None and empty dictionary resolve to default session
        assert registry.resolve(None) is registry.default_session
        assert registry.resolve({}) is registry.default_session
        assert registry.resolve({"id": None, "uid": None, "username": None}) is registry.default_session
        assert registry.resolve({"id": "__default__"}) is registry.default_session

        # 2. Integer ID stringified
        sess_int = registry.resolve({"id": 1042})
        assert sess_int is not registry.default_session
        assert registry.resolve({"id": 1042}) is sess_int

        # 3. UID resolution
        sess_uid = registry.resolve({"uid": "auth0_abc123"})
        assert sess_uid is not registry.default_session
        assert registry.resolve({"uid": "auth0_abc123"}) is sess_uid

        # 4. Username resolution
        sess_user = registry.resolve({"username": "charlie"})
        assert sess_user is not registry.default_session
        assert registry.resolve({"username": "charlie"}) is sess_user

    @pytest.mark.asyncio
    async def test_session_registry_lru_eviction(self):
        mock_driver = MockDriver()
        # Max sessions = 3 (includes DEFAULT_SESSION_ID + 2 user sessions)
        registry = SessionRegistry(config=settings, driver=mock_driver, max_sessions=3)

        user1 = {"username": "user1"}
        user2 = {"username": "user2"}
        user3 = {"username": "user3"}

        sess1 = registry.resolve(user1)
        await asyncio.sleep(0.02)
        sess2 = registry.resolve(user2)
        await asyncio.sleep(0.02)

        # Attach a dummy active task to sess1 to verify cancellation on eviction
        async def dummy_loop():
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                pass

        sess1_task = asyncio.create_task(dummy_loop())
        sess1.current_task = sess1_task

        # Touch sess2 so sess1 is strictly older
        sess2.last_used_at = sess2.last_used_at + 10.0

        # Adding user3 must evict sess1
        sess3 = registry.resolve(user3)
        assert sess3 is not None
        assert "user1" not in registry._sessions
        assert "user2" in registry._sessions
        assert "user3" in registry._sessions
        assert DEFAULT_SESSION_ID in registry._sessions
        await asyncio.sleep(0.01)
        assert sess1_task.cancelled() or sess1_task.done()

    @pytest.mark.asyncio
    async def test_session_bundle_task_cancellation_safety(self):
        sse = SseManager()
        state = SimulationState()
        barrier = RoundBarrier()
        orch = CouncilOrchestrator(settings, MockDriver(), sse, state, barrier)
        bundle = SessionBundle(sse, state, barrier, orch)

        # Cancel on None task
        bundle.cancel_task()
        assert bundle.current_task is None

        # Cancel on running task
        async def slow_work():
            try:
                await asyncio.sleep(5)
            except asyncio.CancelledError:
                pass

        t = asyncio.create_task(slow_work())
        bundle.current_task = t
        bundle.cancel_task()
        await asyncio.sleep(0.01)
        assert t.cancelled() or t.done()
        assert bundle.current_task is None

    def test_session_registry_close_all(self):
        mock_driver = MockDriver()
        registry = SessionRegistry(config=settings, driver=mock_driver)
        registry.resolve({"username": "u1"})
        registry.resolve({"username": "u2"})
        assert len(registry._sessions) == 3

        registry.close_all()
        assert len(registry._sessions) == 1
        assert DEFAULT_SESSION_ID in registry._sessions
        assert registry.default_session is not None


# ==============================================================================
# Tier 5 — Section 4: Keyword Analyzer Adversarial Fuzzing
# ==============================================================================

class TestKeywordAnalyzerAdversarial:
    """Stress-testing keyword sentiment extraction, malformed entries, and regex safety."""

    def test_keyword_analyzer_fuzz_and_null_transcripts(self):
        for invalid_trans in [None, "", "   ", [], {}, 12345, True, False]:
            res = analyze_keywords(invalid_trans, ["Tamil Nadu", "Punjab"])
            assert isinstance(res, dict)
            assert res["positive"] == []
            assert res["negative"] == []
            assert res["scores"]["Tamil Nadu"] == 0
            assert res["scores"]["Punjab"] == 0

    def test_keyword_analyzer_dirty_transcript_entries(self):
        transcript = [
            None,
            "",
            123,
            {},
            {"state": None, "message": None},
            {"agent": "Agent Tamil Nadu", "message": "Exceptional boost and economic growth advantage!"},
            {"agent": "Agent Punjab", "message": "Devastating threat, severe damage and decline for farmers."},
        ]
        res = analyze_keywords(transcript, ["Tamil Nadu", "Punjab"])
        assert "Tamil Nadu" in res["positive"]
        assert "Punjab" in res["negative"]
        assert res["winner"] == "Tamil Nadu"
        assert res["loser"] == "Punjab"

    def test_keyword_analyzer_string_regex_special_states(self):
        states = ["Goa", "Gujarat"]
        raw_text = (
            "The policy provides strong advantage and growth for Goa. "
            "However, Gujarat faces serious decline, harm and threat."
        )
        res = analyze_keywords(raw_text, states)
        assert res["scores"]["Goa"] >= 1
        assert res["scores"]["Gujarat"] <= -1
        assert res["winner"] == "Goa"
        assert res["loser"] == "Gujarat"

    def test_keyword_analyzer_all_negative_and_all_positive_extremes(self):
        states = ["State A", "State B"]
        # Both negative
        trans_neg = [
            {"state": "State A", "message": "Severe risk and decline."},
            {"state": "State B", "message": "Critical harm, damage, loss and threat."},
        ]
        res_neg = analyze_keywords(trans_neg, states)
        assert res_neg["positive"] == []
        assert "State A" in res_neg["negative"]
        assert "State B" in res_neg["negative"]
        # State A (-2) is less negative than State B (-4) -> winner is State A, loser is State B
        assert res_neg["winner"] == "State A"
        assert res_neg["loser"] == "State B"

        # Both positive
        trans_pos = [
            {"state": "State A", "message": "Huge benefit, advantage, boost and win."},
            {"state": "State B", "message": "Slight improve and gain."},
        ]
        res_pos = analyze_keywords(trans_pos, states)
        assert "State A" in res_pos["positive"]
        assert "State B" in res_pos["positive"]
        assert res_pos["winner"] == "State A"
        assert res_pos["loser"] == "State B"

    def test_classify_impact_by_keywords_wrapper(self):
        transcript = [
            {"state": "Gujarat", "message": "Great win and opportunity."},
            {"state": "Assam", "message": "Vulnerable and harm."},
        ]
        res = classify_impact_by_keywords(transcript, ["Gujarat", "Assam"])
        assert res == {"positive": ["Gujarat"], "negative": ["Assam"]}


# ==============================================================================
# Tier 5 — Section 5: Personas, State Profiles & Alliance Directives
# ==============================================================================

class TestPersonasAndAlliancesAdversarial:
    """Stress-testing state profiles, alliance graph resolution, and directive generation."""

    def test_get_profile_fuzzing(self):
        for invalid in [None, 999, "", "   ", "Atlantis", "State X", True]:
            prof = get_profile(invalid)
            assert prof == DEFAULT_NEUTRAL_PROFILE
            # Ensure return is a copy and does not mutate global default
            prof["party"] = "Mutated"
            assert get_profile(invalid)["party"] == "Independent"

    def test_build_agent_roster_custom_options_and_unknown_states(self):
        custom_states = ["Unknown Alpha", "Tamil Nadu", "Unknown Beta"]
        custom_profiles = {
            "Unknown Alpha": {"party": "Alpha Party", "focus": "Space Exploration"}
        }
        roster = build_agent_roster(
            states=custom_states,
            profiles=custom_profiles,
            options={"nameSuffix": "Delegation"},
        )
        assert len(roster) == 3
        assert roster[0]["name"] == "Unknown Alpha Delegation"
        assert roster[0]["party"] == "Alpha Party"
        assert roster[0]["focus"] == "Space Exploration"
        assert roster[1]["name"] == "Tamil Nadu Delegation"
        assert roster[1]["party"] == "DMK"
        assert roster[2]["name"] == "Unknown Beta Delegation"
        assert roster[2]["party"] == "Independent"

    def test_resolve_allies_and_dynamic_alliances_edge_cases(self):
        # Empty / None state returns empty list
        assert resolve_allies("") == []
        assert resolve_allies(None) == []

        # State with unique party in default profiles has no allies
        assert resolve_allies("West Bengal") == []
        assert resolve_allies("Tamil Nadu") == []

        # Resolving allies from list of agent dicts
        agent_list = [
            {"state": "State 1", "party": "Alliance X"},
            {"state": "State 2", "party": "Alliance X"},
            {"state": "State 3", "party": "Alliance Y"},
        ]
        allies_s1 = resolve_allies("State 1", profiles=agent_list)
        assert allies_s1 == ["State 2"]

        # Dynamic alliances resolution for list
        dyn = resolve_dynamic_alliances(agent_list)
        assert dyn["State 1"] == ["State 2"]
        assert dyn["State 2"] == ["State 1"]
        assert dyn["State 3"] == []

    def test_format_alliance_directive_contexts(self):
        allies = ["Punjab"]
        # Coordinate contexts
        assert "Allied States: Punjab. Coordinate with them." == format_alliance_directive(allies, "coordinate")
        assert "No direct party allies. Stand independently." == format_alliance_directive([], "coordinate")

        # Defend contexts
        for ctx in ("defend", 2, "2", "rebuttal"):
            assert "Allied States: Punjab. Defend them if attacked." == format_alliance_directive(allies, ctx)
            assert "No allies. You're on your own." == format_alliance_directive([], ctx)


# ==============================================================================
# Tier 5 — Section 6: Prompts Polymorphism & Template Formatting Hardening
# ==============================================================================

class TestPromptsPolymorphismAndFormattingAdversarial:
    """Stress-testing prompt generators across all polymorphic arities and boundary inputs."""

    def test_format_transcript_entries_all_types(self):
        assert format_transcript_entries(None) == ""
        assert format_transcript_entries("") == ""
        assert format_transcript_entries("Raw string transcript") == "Raw string transcript"
        assert format_transcript_entries(12345) == "12345"

        entries = [
            {"agent": "Agent A", "message": "Speech A"},
            {"name": "Agent B", "content": "Speech B"},
            {"state": "State C", "speech": "Speech C"},
            "Raw unformatted speech",
        ]
        formatted = format_transcript_entries(entries)
        assert '- Agent A: "Speech A"' in formatted
        assert '- Agent B: "Speech B"' in formatted
        assert '- State C: "Speech C"' in formatted
        assert "- Raw unformatted speech" in formatted

    def test_build_rebuttal_selection_prompt_all_polymorphic_arities(self):
        trans = [{"state": "Delhi", "message": "Speech"}]
        panel = ["Delhi", "Punjab", "Tamil Nadu"]
        story = {"title": "Fiscal Reform"}

        # Arity 1
        m1, t1 = build_rebuttal_selection_prompt(trans)
        assert t1 == 4096 and len(m1) == 2

        # Arity 2
        m2, t2 = build_rebuttal_selection_prompt(trans, panel)
        assert t2 == 4096 and "Delhi, Punjab, Tamil Nadu" in m2[1]["content"]

        # Arity 3 (transcript, panel, rebuttal_size)
        m3, t3 = build_rebuttal_selection_prompt(trans, panel, 2)
        assert t3 == 4096 and "select exactly 2 states" in m3[0]["content"]

        # Arity 3 with story dict (story, transcript, panel)
        m3_story, _ = build_rebuttal_selection_prompt(story, trans, panel)
        assert "Active panel: Delhi, Punjab, Tamil Nadu" in m3_story[1]["content"]

        # Arity 4 (story, transcript, panel, rebuttal_size)
        m4, t4 = build_rebuttal_selection_prompt(story, trans, panel, 3)
        assert t4 == 4096 and "select exactly 3 states" in m4[0]["content"]

        # Keyword arguments
        m_kw, _ = build_rebuttal_selection_prompt(transcript=trans, panel_states=panel, rebuttal_size=2)
        assert "select exactly 2 states" in m_kw[0]["content"]

    def test_build_reply_selection_prompt_all_polymorphic_arities(self):
        trans = [{"state": "Punjab", "message": "Attacked speech"}]
        rebuttals = ["Punjab", "Tamil Nadu"]
        story = {"title": "National Infrastructure"}

        # Arity 1
        m1, _ = build_reply_selection_prompt(trans)
        assert len(m1) == 2

        # Arity 2 (transcript, rebuttal_states)
        m2, _ = build_reply_selection_prompt(trans, rebuttals)
        assert "Punjab, Tamil Nadu" in m2[1]["content"]

        # Arity 2 with story (story, transcript)
        m2_story, _ = build_reply_selection_prompt(story, trans)
        assert "Debate transcript:" in m2_story[1]["content"]

        # Arity 3 (story, transcript, rebuttal_states)
        m3, _ = build_reply_selection_prompt(story, trans, rebuttals)
        assert "Rebuttal participants: Punjab, Tamil Nadu" in m3[1]["content"]

        # Keyword arguments
        m_kw, _ = build_reply_selection_prompt(transcript=trans, rebuttal_states=rebuttals)
        assert "Rebuttal participants: Punjab, Tamil Nadu" in m_kw[1]["content"]

    def test_build_council_prompts_adversarial_structures(self):
        agent = {"state": "Delhi", "party": "AAP", "focus": "Urban Services"}
        story = {"title": "Smart Cities Initiative", "summary": "Funding for municipal modernization."}

        # Impact prompt
        m_imp, limit_imp = build_impact_prompt(agent, story)
        assert limit_imp == 4096
        assert "Policy: Smart Cities Initiative" in m_imp[1]["content"]

        # Opening prompt with custom allianceContext
        m_open, limit_open = build_opening_prompt(
            agent, story, [], options={"allianceContext": "Custom Alliance Directive"}
        )
        assert limit_open == 4096
        assert "Custom Alliance Directive" in m_open[0]["content"]

        # Rebuttal prompt with opponent specified
        m_reb, limit_reb = build_rebuttal_prompt(
            agent, story, [], options={"opponent": "Gujarat"}
        )
        assert limit_reb == 4096
        assert "Rebut the arguments made by Gujarat." in m_reb[0]["content"]

        # Reply prompt
        m_rep, limit_rep = build_reply_prompt(agent, story, [])
        assert limit_rep == 4096
        assert "You have the RIGHT OF REPLY." in m_rep[0]["content"]

    def test_verdict_and_policy_prompts_adversarial(self):
        # Round summary prompt with string story
        m_rs, _ = build_round_summary_prompt("Maritime Act", "Opening Statements", [])
        assert "Story: Maritime Act" in m_rs[1]["content"]

        # Council summary prompt with dict story
        m_cs, _ = build_council_summary_prompt({"title": "Energy Grid Act"}, [])
        assert "Story: Energy Grid Act" in m_cs[1]["content"]

        # Impact assessment prompt with custom states
        m_ia, _ = build_impact_assessment_prompt({}, [], states=["Goa", "Sikkim"])
        assert "States: Goa, Sikkim" in m_ia[1]["content"]

        # Verdict prompt
        m_v, _ = build_verdict_prompt({}, [], states=["Assam", "Kerala"])
        assert "States: Assam, Kerala" in m_v[1]["content"]

        # Policy title & summary prompts
        m_title, _ = build_title_prompt("Clean Energy Investment Bill")
        assert "Policy details:\nClean Energy Investment Bill" in m_title[1]["content"]

        m_sum, _ = build_summary_prompt("Tax Incentive Scheme")
        assert "Policy:\nTax Incentive Scheme" in m_sum[1]["content"]


# ==============================================================================
# Tier 5 — Section 7: Council Orchestrator Robustness & Fault Tolerance
# ==============================================================================

class TestCouncilOrchestratorAdversarial:
    """Stress-testing orchestrator fallbacks, JSON parsing robustness, and error containment."""

    def test_orchestrator_disabled_barrier_behavior(self):
        sse = SseManager()
        orch = CouncilOrchestrator(settings, MockDriver(), sse, enable_barrier=False)
        assert orch.barrier is None

        # mark_round_begun when barrier is disabled
        res_ok = orch.mark_round_begun(2)
        assert res_ok == {"ok": True, "round": 2}

        res_invalid = orch.mark_round_begun("bad_round")
        assert res_invalid == {"ok": False, "round": None}

    @pytest.mark.asyncio
    async def test_orchestrator_summarise_policy_edge_cases(self):
        sse = SseManager()
        mock_driver = MockDriver()
        orch = CouncilOrchestrator(settings, mock_driver, sse)

        # Empty / whitespace policy query returns None
        assert await orch.summarise_policy("") is None
        assert await orch.summarise_policy("   ") is None

        # Title extraction fallback when LLM emits only "Policy"
        with patch.object(mock_driver, "complete", return_value="Policy"):
            title = await orch._summarize_policy_title("AI Infrastructure Grants Act", mock_driver)
            assert title != "Policy"
            assert "Ai Infrastructure Grants" in title or "AI Infrastructure Grants" in title

    @pytest.mark.asyncio
    async def test_orchestrator_panel_selection_robustness(self):
        orch = CouncilOrchestrator(settings, MockDriver(), SseManager())
        all_states = ["Delhi", "Punjab", "Tamil Nadu", "Gujarat", "Kerala", "Assam"]

        # 1. LLM returns duplicate states in JSON
        fake_llm_res = json.dumps({"selected": ["Delhi", "Delhi", "Punjab", "Tamil Nadu"]})
        with patch.object(orch, "_complete", return_value=fake_llm_res):
            sel, bench = await orch._select_panel([], all_states, panel_size=4)
            assert len(sel) == 4
            assert len(set(sel)) == 4
            assert set(sel + bench) == set(all_states)

        # 2. LLM returns malformed JSON -> graceful fallback to shuffled selection
        with patch.object(orch, "_complete", side_effect=ValueError("LLM JSON corrupted")):
            sel_fb, bench_fb = await orch._select_panel([], all_states, panel_size=4)
            assert len(sel_fb) == 4
            assert len(bench_fb) == 2
            assert set(sel_fb + bench_fb) == set(all_states)

    @pytest.mark.asyncio
    async def test_orchestrator_rebuttal_selection_robustness(self):
        orch = CouncilOrchestrator(settings, MockDriver(), SseManager())
        panel = ["Tamil Nadu", "Delhi", "Maharashtra", "Gujarat"]

        # LLM returns duplicate entries
        fake_json = json.dumps({"rebuttal_panel": ["Delhi", "Delhi", "Tamil Nadu"]})
        with patch.object(orch, "_complete", return_value=fake_json):
            rebuttal = await orch._select_rebuttal_panel({}, [], panel, rebuttal_size=3)
            assert len(rebuttal) == 3
            assert len(set(rebuttal)) == 3
            assert all(s in panel for s in rebuttal)

        # LLM fails -> fallback shuffle
        with patch.object(orch, "_complete", side_effect=RuntimeError("Provider timed out")):
            rebuttal_fb = await orch._select_rebuttal_panel({}, [], panel, rebuttal_size=2)
            assert len(rebuttal_fb) == 2
            assert all(s in panel for s in rebuttal_fb)

    @pytest.mark.asyncio
    async def test_orchestrator_reply_selection_fallback_hierarchy(self):
        orch = CouncilOrchestrator(settings, MockDriver(), SseManager())
        rebuttal_states = ["Delhi", "Punjab"]

        # 1. Valid LLM return
        with patch.object(orch, "_complete", return_value=json.dumps({"reply_state": "Punjab"})):
            chosen = await orch._select_reply_state({}, [], rebuttal_states)
            assert chosen == "Punjab"

        # 2. LLM returns state not in rebuttal_states -> falls back to rebuttal_states[0]
        with patch.object(orch, "_complete", return_value=json.dumps({"reply_state": "InvalidState"})):
            fallback_chosen = await orch._select_reply_state({}, [], rebuttal_states)
            assert fallback_chosen == "Delhi"

        # 3. Empty rebuttal_states -> falls back to fallback_states[0]
        with patch.object(orch, "_complete", side_effect=Exception("Crash")):
            res_fb = await orch._select_reply_state({}, [], [], fallback_states=["Karnataka"])
            assert res_fb == "Karnataka"

    @pytest.mark.asyncio
    async def test_orchestrator_impact_assessment_malformed_json_fallback(self):
        orch = CouncilOrchestrator(settings, MockDriver(), SseManager())
        all_states = ["Tamil Nadu", "Punjab"]
        transcript = [
            {"state": "Tamil Nadu", "message": "Massive benefit and win."},
            {"state": "Punjab", "message": "Severe loss, harm and damage."},
        ]

        # LLM fails with non-JSON text -> keyword heuristics fallback
        with patch.object(orch, "_complete", return_value="Non-JSON text response"):
            impacts = await orch._get_impact_assessment({}, transcript, all_states)
            assert "Tamil Nadu" in impacts["positive"]
            assert "Punjab" in impacts["negative"]

    @pytest.mark.asyncio
    async def test_orchestrator_agent_speak_streaming_failure_fallback(self):
        sse = SseManager()
        orch = CouncilOrchestrator(settings, MockDriver(), sse)
        agent = {"name": "Delhi Council", "state": "Delhi"}

        # Inject exception into active driver's stream method
        with patch.object(orch._active_driver(), "stream", side_effect=RuntimeError("Stream dropped")):
            speech = await orch._agent_speak(agent, [], 4096, 0, "Declaration")
            assert speech == "Signal lost. Unable to reach model provider."

    @pytest.mark.asyncio
    async def test_orchestrator_agent_speak_non_streaming_reasoning_extraction(self):
        sse = SseManager()
        broadcasts = []
        sse.broadcast = lambda event, data: broadcasts.append((event, data))

        orch = CouncilOrchestrator(settings, MockDriver(), sse)
        orch.config = MagicMock()
        orch.config.llm_stream = False
        orch.config.show_reasoning = True

        raw_llm_output = "<thought>We need federal allocation.</thought>Our state supports the amendment."
        agent = {"name": "Assam Council", "state": "Assam"}

        with patch.object(orch._active_driver(), "complete", return_value=raw_llm_output):
            res = await orch._agent_speak(agent, [], 4096, 1, "Opening")
            assert "Our state supports the amendment." in res
            assert "<thought>" not in res

            agent_event = next(d for e, d in broadcasts if e == "agent")
            assert agent_event["reasoning"] == "We need federal allocation."

    @pytest.mark.asyncio
    async def test_orchestrator_run_council_concurrency_lock_and_cancellation(self):
        sse = SseManager()
        orch = CouncilOrchestrator(settings, MockDriver(), sse, step_delay=0, speech_delay=0, verdict_delay=0, enable_barrier=False)

        # 1. Calling run_council while state lock is held returns False
        orch.state.set_running(True)
        assert await orch.run_council({"title": "Test"}) is False
        orch.state.set_running(False)

        # 2. Task cancellation releases state lock in finally block
        async def cancel_target():
            with patch.object(orch, "_run_pipeline", side_effect=asyncio.CancelledError):
                await orch.run_council({"title": "Cancelled Task"})

        t = asyncio.create_task(cancel_target())
        with pytest.raises(asyncio.CancelledError):
            await t
        assert orch.is_council_running() is False


# ==============================================================================
# Tier 5 — Section 8: LLM Providers Robustness & Error Recovery
# ==============================================================================

class TestProvidersAdversarial:
    """Stress-testing driver constructors, request normalization, and retry mechanisms."""

    def test_create_driver_validation_and_casing(self):
        # Unsupported provider raises ValueError
        with pytest.raises(ValueError, match="Unsupported provider 'cohere'"):
            create_driver("cohere")

        # Case and whitespace insensitivity
        d_groq = create_driver("  GROQ  ")
        assert d_groq.provider == "groq"

        # Kwarg 'provider' does not collide with BaseLlmDriver constructor
        d_mock = create_driver("mock", provider="mock", custom_opt="hello")
        assert d_mock.provider == "mock"
        assert d_mock.options.get("custom_opt") == "hello"

    def test_openai_driver_normalize_base_url_adversarial(self):
        assert normalize_base_url("https://api.openai.com/v1///") == "https://api.openai.com"
        assert normalize_base_url("  http://localhost:1235/v1/  ") == "http://localhost:1235"
        assert normalize_base_url("https://openrouter.ai/api/v1") == "https://openrouter.ai/api"
        assert normalize_base_url("") == ""
        assert normalize_base_url(None) == ""

    def test_openai_driver_resolve_think_setting_adversarial(self):
        assert resolve_think_setting(think=False) is False
        assert resolve_think_setting(think="false") is False
        assert resolve_think_setting(think=True) is True
        assert resolve_think_setting(think="true") is True
        assert resolve_think_setting(think="low") == "low"
        assert resolve_think_setting(think="medium") == "medium"
        assert resolve_think_setting(think="high") == "high"

        # Model name heuristics
        assert resolve_think_setting(model="deepseek-ai/DeepSeek-R1") is True
        assert resolve_think_setting(model="qwen3-72b") is True
        assert resolve_think_setting(model="openai/gpt-oss-12b") == "low"
        assert resolve_think_setting(model="gpt-4o") is None

    def test_openai_driver_request_body_formatting(self):
        # LM Studio provider omits think parameter
        driver_lms = OpenAiDriver(provider="lmstudio", think=True)
        body_lms = driver_lms._build_request_body([{"role": "user", "content": "Hi"}], 2000, {})
        assert "think" not in body_lms
        assert body_lms["max_tokens"] == 4096  # Clamped to at least 4096

        # useMaxCompletionTokens option
        driver_o1 = OpenAiDriver(provider="openai")
        body_o1 = driver_o1._build_request_body([], 4096, {"useMaxCompletionTokens": True})
        assert "max_completion_tokens" in body_o1
        assert "max_tokens" not in body_o1

    @pytest.mark.asyncio
    async def test_openai_driver_complete_retry_on_thinking_unsupported(self):
        driver = OpenAiDriver(provider="openrouter", think=True)

        class MockResp400:
            status_code = 400
            text = "provider does not support thinking parameter"

        class MockResp200:
            status_code = 200
            def raise_for_status(self): pass
            def json(self):
                return {"choices": [{"message": {"content": "Answer without thinking"}}]}

        call_count = [0]

        async def fake_post(endpoint, headers=None, json=None):
            call_count[0] += 1
            if call_count[0] == 1:
                assert "think" in json
                return MockResp400()
            # Second call should omit think
            assert "think" not in json
            return MockResp200()

        with patch("httpx.AsyncClient.post", side_effect=fake_post):
            result = await driver.complete([{"role": "user", "content": "Query"}])
            assert result == "Answer without thinking"
            assert call_count[0] == 2

    @pytest.mark.asyncio
    async def test_openai_driver_reasoning_fallback_when_content_empty(self):
        driver = OpenAiDriver(provider="openai")

        fake_resp_data = {
            "choices": [
                {
                    "message": {
                        "content": "",
                        "reasoning_content": "Detailed analysis of economic consequences.\n\nFinal: This is the verified conclusion.",
                    }
                }
            ]
        }

        class MockResp:
            status_code = 200
            def raise_for_status(self): pass
            def json(self): return fake_resp_data

        with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as m_post:
            m_post.return_value = MockResp()
            res = await driver.complete([{"role": "user", "content": "Explain"}])
            assert res == "This is the verified conclusion."

    @pytest.mark.asyncio
    async def test_openai_driver_fetch_models_fallback(self):
        driver = OpenAiDriver(provider="groq")
        with patch("httpx.AsyncClient.get", side_effect=Exception("Network down")):
            res = await driver.fetch_models()
            assert res["ok"] is True
            assert res["models"] == CURATED_MODELS["groq"]

    def test_anthropic_driver_payload_formatting(self):
        messages = [
            {"role": "system", "content": "System directive 1."},
            {"role": "system", "content": "System directive 2."},
            {"role": "user", "content": "Hello Claude"},
        ]
        payload = format_anthropic_payload(messages, max_tokens=1000)
        assert payload["system"] == "System directive 1.\n\nSystem directive 2."
        assert payload["max_tokens"] == 4096
        assert len(payload["messages"]) == 1
        assert payload["messages"][0]["content"] == "Hello Claude"

        # Empty messages defaults to "Continue"
        empty_payload = format_anthropic_payload([])
        assert empty_payload["messages"][0] == {"role": "user", "content": "Continue"}

    @pytest.mark.asyncio
    async def test_anthropic_driver_stream_reasoning_and_text_deltas(self):
        driver = AnthropicDriver(api_key="sk-ant-test")

        sse_lines = [
            'data: {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "Let me consider..."}}',
            'data: {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Public speech."}}',
            'data: {"type": "message_stop"}',
        ]

        class MockStreamContext:
            def raise_for_status(self): pass
            async def aiter_lines(self):
                for ln in sse_lines:
                    yield ln

        class MockClient:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            def stream(self, *args, **kwargs):
                from contextlib import asynccontextmanager
                @asynccontextmanager
                async def cm():
                    yield MockStreamContext()
                return cm()

        with patch("httpx.AsyncClient", return_value=MockClient()):
            deltas = []
            reasoning = []
            res = await driver.stream(
                [{"role": "user", "content": "Deliberate"}],
                on_delta=lambda d: deltas.append(d),
                on_reasoning_delta=lambda r: reasoning.append(r),
            )
            assert res == "Public speech."
            assert deltas == ["Public speech."]
            assert reasoning == ["Let me consider..."]

    def test_mock_driver_full_branch_coverage(self):
        driver = MockDriver()

        # Test prompt branches
        assert "Clean Energy Mandate" == driver._determine_response([{"content": "Output only a 2-3 word title"}])
        assert "The policy is about" in driver._determine_response([{"content": "Summarize the policy in 1-2 clear sentences"}])
        assert "Energy sector will benefit" in driver._determine_response([{"content": "Give an impact declaration"}])
        assert "selected" in driver._determine_response([{"content": "Select the top states most strongly affected"}])
        assert "rebuttal_panel" in driver._determine_response([{"content": "rebuttal round rebuttal_panel"}])
        assert "reply_state" in driver._determine_response([{"content": "right of reply reply_state"}])
        assert "positive" in driver._determine_response([{"content": "Impact assessment agent positive"}])
        assert "winner" in driver._determine_response([{"content": 'Council moderator {"winner":'}])
        assert "The council examined regional energy priorities" in driver._determine_response([{"content": "round summary agent"}])
        assert "The council focused on national grid decarbonization" in driver._determine_response([{"content": "strategic systems analyst"}])
        assert "<thought>" in driver._determine_response([{"content": "Unknown prompt speech"}])
