import asyncio
import contextvars
import datetime
import logging
import random
import re
from typing import List, Dict, Any, Optional

_current_run_token_var: contextvars.ContextVar[Optional[int]] = contextvars.ContextVar("_current_run_token", default=None)

from app.utils.sanitizer import sanitize_model_output, format_debate_summary
from app.utils.json_extractor import parse_json
from app.utils.thought_buffer import ThoughtBuffer
from app.personas.roster_builder import build_agent_roster
from app.personas.state_profiles import DEFAULT_COUNCIL_STATES
from app.simulation.keyword_analyzer import classify_impact_by_keywords
from app.simulation.state import SimulationState
from app.simulation.round_barrier import RoundBarrier, normalize_round_number
from app.http.sse_manager import SseManager
from app.providers.base_driver import BaseLlmDriver
import app.prompts as prompts

logger = logging.getLogger("simulation:council")


class CouncilOrchestrator:
    def __init__(
        self,
        config: Any,
        driver: BaseLlmDriver,
        sse_manager: SseManager,
        state: Optional[SimulationState] = None,
        barrier: Optional[RoundBarrier] = None,
        step_delay: float = 0.3,
        speech_delay: float = 0.4,
        verdict_delay: float = 2.0,
        enable_barrier: bool = True,
    ):
        self.config = config
        self.driver = driver
        self.sse = sse_manager
        self.state = state if state is not None else SimulationState()
        self.barrier = (barrier or RoundBarrier()) if enable_barrier else None

        # Legacy constructor options are accepted but never control execution.
        self.last_graph_state = None
        self.pending_round = None
        self._round_start_event = None
        self._run_driver: Optional[BaseLlmDriver] = None
        self._cancelled = False
        self._active_run_token = 0
        self._cancelled_up_to_token = 0

    def cancel(self):
        self._cancelled = True
        self._cancelled_up_to_token = max(self._cancelled_up_to_token, self._active_run_token)
        if self._round_start_event:
            self._round_start_event.set()

    def reset_cancel(self):
        self._cancelled = False

    @property
    def is_cancelled(self) -> bool:
        if self._cancelled:
            return True
        tok = _current_run_token_var.get()
        if tok is not None and (tok <= self._cancelled_up_to_token or tok != self._active_run_token):
            return True
        return False

    def _raise_if_cancelled(self):
        if self.is_cancelled:
            raise asyncio.CancelledError()

    def is_council_running(self) -> bool:
        return self.state.is_running()

    def set_running(self, val: bool = True):
        self.state.set_running(val)

    def get_latest_story(self) -> Optional[Dict[str, Any]]:
        return self.state.get_story()

    def set_story(self, story: Optional[Dict[str, Any]]):
        self.state.set_story(story)

    async def wait_for_user_round(self, round_num: int, label: str, councils=None):
        """Pause a model-selected phase until this session's user starts it."""
        if round_num == 0 or not self.barrier or not getattr(self.config, "user_round_control", True):
            return
        self._raise_if_cancelled()
        event = asyncio.Event()
        self._round_start_event = event
        self.pending_round = {"round": round_num, "label": label, "councils": councils or []}
        self.sse.broadcast("round_ready", self.pending_round)
        try:
            await event.wait()
            self._raise_if_cancelled()
        finally:
            if self._round_start_event is event:
                self.pending_round = None
                self._round_start_event = None

    def mark_round_begun(self, round_num: Any) -> Dict[str, Any]:
        if self.is_council_running():
            round_id = normalize_round_number(round_num)
            if (self.is_cancelled or not self.pending_round or
                    round_id != self.pending_round["round"] or not self._round_start_event):
                return {"ok": False, "round": round_id}
            self._round_start_event.set()
            return {"ok": True, "round": round_id}
        if not self.barrier:
            round_id = normalize_round_number(round_num)
            if round_id is None:
                return {"ok": False, "round": None}
            self.sse.notify_status(f"Round {round_id} started.")
            return {"ok": True, "round": round_id}
        res = self.barrier.mark_round_begun(round_num)
        if res.get("ok"):
            self.sse.notify_status(f"Round {res.get('round')} started.")
        return res

    def _active_driver(self) -> BaseLlmDriver:
        return self._run_driver or self.driver

    async def _complete(self, messages: List[Dict[str, str]], max_tokens: int, driver: Optional[BaseLlmDriver] = None) -> str:
        self._raise_if_cancelled()
        d = driver or self._active_driver()
        res = await d.complete(messages, min(max_tokens, 1024))
        self._raise_if_cancelled()
        return res

    async def summarise_policy(self, query: str, driver: Optional[BaseLlmDriver] = None) -> Optional[Dict[str, Any]]:
        text = (query or "").strip()
        if not text:
            return None
        self._raise_if_cancelled()

        active = driver or self._active_driver()
        short_title = await self._summarize_policy_title(text, active)
        self._raise_if_cancelled()
        self.sse.broadcast("topic", {"title": short_title or "Policy"})

        summary = await self._summarize_policy_text(text, active)
        self._raise_if_cancelled()

        story = {
            "title": short_title or summary or "Policy summary",
            "source": "Agent summary",
            "url": "",
            "publishedAt": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "description": text,
            "summary": summary,
        }
        self.set_story(story)
        self.sse.broadcast("feed", story)
        return story

    async def run_council(self, story: Dict[str, Any], driver: Optional[BaseLlmDriver] = None) -> bool:
        if not self.state.acquire():
            logger.warning("Council run requested while another is in progress; ignoring")
            return False

        self._active_run_token += 1
        my_token = self._active_run_token
        ctx_tok = _current_run_token_var.set(my_token)
        if story:
            self.set_story(story)
        if self.barrier:
            self.barrier.reset()
        self._run_driver = driver
        self.last_graph_state = None
        self._cancelled = False

        try:
            await self._run_pipeline(story)
            return True
        except asyncio.CancelledError:
            logger.info("Council deliberation task was cancelled.")
            raise
        except Exception as e:
            # LangGraph can wrap a node's CancelledError; preserve run ownership
            # and suppress stale-run errors after a stop or replacement.
            self._raise_if_cancelled()
            logger.error(f"Council deliberation encountered an error: {e}", exc_info=True)
            self.sse.broadcast("council_error", {
                "message": getattr(e, "public_message", "Council orchestration failed. Verify model tool-call support and provider settings."),
                "code": getattr(e, "code", "provider_or_execution_error"),
            })
            return False
        finally:
            _current_run_token_var.reset(ctx_tok)
            if self._active_run_token == my_token:
                self._run_driver = None
                self.pending_round = None
                self._round_start_event = None
                self.state.release()

    async def _run_pipeline(self, story: Dict[str, Any]):
        from app.simulation.moderator_graph import ModeratorGraph
        self.last_graph_state = await ModeratorGraph(self).run(story)

    async def _agent_speak(self, agent: Dict[str, Any], messages: List[Dict[str, str]], max_tokens: int, round_num: int, label: str) -> str:
        self._raise_if_cancelled()
        payload_base = {"agent": agent["name"], "state": agent["state"], "round": round_num, "label": label}
        use_stream = getattr(self.config, "llm_stream", True) is not False
        show_reasoning = getattr(self.config, "show_reasoning", False)

        self.sse.broadcast("agent_start", {**payload_base, "show_reasoning": show_reasoning})
        d = self._active_driver()

        if use_stream:
            tb = ThoughtBuffer(
                on_delta=lambda full, chunk: (
                    None if self.is_cancelled else self.sse.broadcast("agent_delta", {**payload_base, "delta": chunk})
                ),
                on_reasoning_delta=lambda full, chunk: (
                    self.sse.broadcast("agent_reasoning_delta", {**payload_base, "delta": chunk})
                    if (show_reasoning and not self.is_cancelled) else None
                ),
            )

            def on_delta(delta: str):
                self._raise_if_cancelled()
                tb.feed(delta)

            def on_reasoning_delta(r_delta: str):
                self._raise_if_cancelled()
                tb.feed_reasoning(r_delta)

            try:
                await d.stream(messages, max_tokens, on_delta=on_delta, on_reasoning_delta=on_reasoning_delta)
                self._raise_if_cancelled()
                tb.flush()
                cleaned = sanitize_model_output(tb.public_buffer)
                full_reasoning = tb.reasoning_buffer.strip()
                if not cleaned:
                    # Fallback to non-streaming completion if stream yielded empty content
                    res = await d.complete(messages, max_tokens)
                    self._raise_if_cancelled()
                    cleaned = sanitize_model_output(res)
                if not cleaned:
                    raise ValueError("Delegate returned no public evidence")
                self.sse.broadcast("agent", {
                    **payload_base,
                    "message": cleaned,
                    "reasoning": full_reasoning if show_reasoning else "",
                })
                return cleaned
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self._raise_if_cancelled()
                logger.error(f"Agent streaming failed for {agent['state']}: {e}")
                self.sse.broadcast("agent_error", {**payload_base, "message": "Council delegate failed."})
                raise RuntimeError(f"Council delegate failed: {agent['state']}") from e
        else:
            try:
                res = await d.complete(messages, max_tokens)
                self._raise_if_cancelled()
                cleaned = sanitize_model_output(res)
                if not cleaned:
                    raise ValueError("Delegate returned no public evidence")
                thought_match = re.search(r"<(?:thought|think)\b[^>]*>([\s\S]*?)<\/(?:thought|think)>", res, re.IGNORECASE)
                extracted_reasoning = thought_match.group(1).strip() if thought_match else ""
                self.sse.broadcast("agent", {
                    **payload_base,
                    "message": cleaned,
                    "reasoning": extracted_reasoning if show_reasoning else "",
                })
                return cleaned
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self._raise_if_cancelled()
                logger.error(f"Agent completion failed for {agent['state']}: {e}")
                self.sse.broadcast("agent_error", {**payload_base, "message": "Council delegate failed."})
                raise RuntimeError(f"Council delegate failed: {agent['state']}") from e

    async def _select_panel(self, declarations: List[Dict[str, Any]], all_states: List[str], panel_size: int) -> tuple[List[str], List[str]]:
        messages, max_tokens = prompts.build_selection_prompt(declarations, all_states, panel_size)
        try:
            res = await self._complete(messages, max_tokens)
            parsed = parse_json(res)
            if parsed and isinstance(parsed.get("selected"), list):
                # Deduplicate while preserving order and validating against all_states
                valid = list(dict.fromkeys(s for s in parsed["selected"] if s in all_states))
                if len(valid) >= 2:
                    for s in all_states:
                        if len(valid) >= panel_size:
                            break
                        if s not in valid:
                            valid.append(s)
                    selected = valid[:panel_size]
                    benched = [s for s in all_states if s not in selected]
                    return selected, benched
            raise ValueError("Malformed selection JSON")
        except Exception as e:
            logger.warning(f"Panel selection LLM failed; falling back to random: {e}")
            shuffled = list(all_states)
            random.shuffle(shuffled)
            selected = shuffled[:panel_size]
            benched = [s for s in all_states if s not in selected]
            return selected, benched

    async def _select_rebuttal_panel(self, story: Dict[str, Any], transcript: List[Dict[str, Any]], panel_states: List[str], rebuttal_size: int) -> List[str]:
        messages, max_tokens = prompts.build_rebuttal_selection_prompt(story, transcript, panel_states, rebuttal_size)
        try:
            res = await self._complete(messages, max_tokens)
            parsed = parse_json(res)
            if parsed and isinstance(parsed.get("rebuttal_panel"), list):
                # Deduplicate while preserving order and validating against panel_states
                valid = list(dict.fromkeys(s for s in parsed["rebuttal_panel"] if s in panel_states))
                if len(valid) >= 2:
                    for s in panel_states:
                        if len(valid) >= rebuttal_size:
                            break
                        if s not in valid:
                            valid.append(s)
                    return valid[:rebuttal_size]
            raise ValueError("Malformed rebuttal panel JSON")
        except Exception as e:
            logger.warning(f"Rebuttal selection LLM failed; falling back to shuffle: {e}")
            shuffled = list(panel_states)
            random.shuffle(shuffled)
            return shuffled[:rebuttal_size]

    async def _select_reply_state(
        self,
        story: Dict[str, Any],
        transcript: List[Dict[str, Any]],
        rebuttal_states: List[str],
        fallback_states: Optional[List[str]] = None,
    ) -> str:
        messages, max_tokens = prompts.build_reply_selection_prompt(story, transcript, rebuttal_states)
        try:
            res = await self._complete(messages, max_tokens)
            parsed = parse_json(res)
            if parsed and parsed.get("reply_state") in rebuttal_states:
                return parsed["reply_state"]
            raise ValueError("Malformed reply state JSON")
        except Exception as e:
            logger.warning(f"Reply selection LLM failed; falling back to first available state: {e}")
            if rebuttal_states:
                return rebuttal_states[0]
            if fallback_states:
                return fallback_states[0]
            council_states = getattr(self.config, "council_states", None) or DEFAULT_COUNCIL_STATES
            return council_states[0] if council_states else "Tamil Nadu"

    async def _emit_round_summary(self, story: Dict[str, Any], round_num: int, round_label: str, round_transcript: List[Dict[str, Any]]):
        self._raise_if_cancelled()
        if not round_transcript:
            return
        messages, max_tokens = prompts.build_round_summary_prompt(story, round_label, round_transcript)
        try:
            res = await self._complete(messages, max_tokens)
            summary = format_debate_summary(res)
            if summary and not self.is_cancelled:
                self.sse.broadcast(
                    "round_summary",
                    {
                        "round": round_num,
                        "label": round_label,
                        "agent": "Round Summary Agent",
                        "message": summary,
                    },
                )
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self._raise_if_cancelled()
            logger.error(f"Round summary failed for {round_label}: {e}")

    async def _get_council_summary(self, story: Dict[str, Any], transcript: List[Dict[str, Any]]) -> str:
        messages, max_tokens = prompts.build_council_summary_prompt(story, transcript)
        try:
            res = await self._complete(messages, max_tokens)
            summary = format_debate_summary(res)
            return summary or "Council reached consensus on regional economic coordination."
        except Exception as e:
            logger.error(f"Council summary failed: {e}")
            return "Council reached no clear consensus."

    async def _get_impact_assessment(self, story: Dict[str, Any], transcript: List[Dict[str, Any]], all_states: List[str]) -> Dict[str, List[str]]:
        messages, max_tokens = prompts.build_impact_assessment_prompt(story, transcript, all_states)
        try:
            res = await self._complete(messages, max_tokens)
            parsed = parse_json(res)
            if parsed and isinstance(parsed.get("positive"), list) and isinstance(parsed.get("negative"), list):
                pos = list(dict.fromkeys(s for s in parsed["positive"] if s in all_states))
                neg = list(dict.fromkeys(s for s in parsed["negative"] if s in all_states and s not in pos))
                return {"positive": pos, "negative": neg}
            raise ValueError("Malformed impact JSON")
        except Exception as e:
            logger.warning(f"Impact assessment LLM failed; falling back to keyword heuristics: {e}")
            return classify_impact_by_keywords(transcript, all_states)

    async def _summarize_policy_title(self, text: str, driver: BaseLlmDriver) -> str:
        messages, max_tokens = prompts.build_title_prompt(text)
        try:
            res = await driver.complete(messages, max_tokens)
            self._raise_if_cancelled()
            cleaned = sanitize_model_output(res)
            words = [w for w in re.sub(r"[^\w\s]", " ", cleaned).strip().split() if w]
            if words:
                candidate = " ".join(words[:3])
                if not re.match(r"^policy$", candidate, re.IGNORECASE):
                    return candidate
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self._raise_if_cancelled()
            logger.error(f"Policy title extraction failed: {e}")
        return self._title_fallback(text)

    def _title_fallback(self, text: str) -> str:
        cleaned = re.sub(r"[#*_>`~\[\]\(\)\{\}\"'\-]", " ", text or "")
        stop_words = {"the", "a", "an", "and", "or", "of", "to", "in", "for", "on", "with", "by", "as", "is", "are", "be"}
        words = [w.capitalize() for w in cleaned.split() if w.lower() not in stop_words]
        return " ".join(words[:3]) if words else "Policy Proposal"

    async def _summarize_policy_text(self, text: str, driver: BaseLlmDriver) -> str:
        messages, max_tokens = prompts.build_summary_prompt(text)
        try:
            res = await driver.complete(messages, max_tokens)
            self._raise_if_cancelled()
            cleaned = sanitize_model_output(res)
            if cleaned and cleaned != "Policy summary unavailable.":
                sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if s.strip()]
                if len(sentences) >= 2:
                    return f"{sentences[0]} {sentences[1]}"
                if sentences:
                    return sentences[0]
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self._raise_if_cancelled()
            logger.error(f"Policy text summary failed: {e}")

        plain = re.sub(r"[#*_>`~\[\]]+", "", text or "")
        plain = re.sub(r"\s+", " ", plain).strip()
        if len(plain) > 160:
            plain = plain[:157].rsplit(" ", 1)[0] + "..."
        return f"The policy is about {plain}." if plain else "Policy summary unavailable."
